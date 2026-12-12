"""Minimal Facebook Graph API client for the actions the agent may take.

Tokens are sent in the POST body or the Authorization header, never in a URL,
so they do not end up in proxy or server access logs, and they are never logged.

FB_PAGE_ACCESS_TOKEN may hold either a Page token or a User token from Graph
API Explorer. With a User token, the Page token is looked up at first use and
kept in memory only.
"""
import datetime
import json
import logging
import threading

import httpx

from config import settings

log = logging.getLogger("fb_agent.graph")

_BASE = f"https://graph.facebook.com/{settings.graph_version}"
_client = httpx.Client(timeout=15.0)

_page_token: str | None = None
_lock = threading.Lock()


def _get(path: str, token: str, params: dict | None = None) -> dict:
    resp = _client.get(f"{_BASE}/{path}", params=params or {}, headers={"Authorization": f"Bearer {token}"})
    data = resp.json()
    if "error" in data:
        err = data["error"]
        raise RuntimeError(f"Graph API {path.split('/')[0]} failed: {err.get('code')} {err.get('message', '')[:200]}")
    return data


def inspect_token(token: str) -> dict:
    """Type, page, scopes and expiry of a token (uses the app token; prints nothing secret)."""
    app_token = f"{settings.app_id}|{settings.app_secret}"
    return _get("debug_token", app_token, {"input_token": token})["data"]


def page_token() -> str:
    """The Page access token for FB_PAGE_ID, resolved once and cached in memory."""
    global _page_token
    with _lock:
        if _page_token:
            return _page_token
        configured = settings.page_access_token
        info = inspect_token(configured)
        if not info.get("is_valid"):
            raise RuntimeError("FB_PAGE_ACCESS_TOKEN is not valid (expired or revoked)")
        if info.get("type") == "PAGE":
            if info.get("profile_id") != settings.page_id:
                raise RuntimeError("FB_PAGE_ACCESS_TOKEN belongs to a different Page than FB_PAGE_ID")
            _page_token = configured
        elif info.get("type") in ("USER", "SYSTEM_USER"):
            data = _get(settings.page_id, configured, {"fields": "access_token,name"})
            if "access_token" not in data:
                raise RuntimeError("This user cannot manage FB_PAGE_ID, or pages_show_list is missing")
            _page_token = data["access_token"]
            exp = info.get("expires_at")
            if info.get("type") == "USER":
                log.warning(
                    "Using a User token: Page token for '%s' derived in memory. It stops working when the "
                    "User token expires (%s). Store a long-lived Page token for production.",
                    data.get("name"),
                    datetime.datetime.fromtimestamp(exp) if exp else "never",
                )
        else:
            raise RuntimeError(f"Unsupported token type: {info.get('type')}")
        return _page_token


def _post(path: str, data: dict) -> dict:
    data = {**data, "access_token": page_token()}
    resp = _client.post(f"{_BASE}/{path}", data=data)
    if resp.is_error:
        # Graph errors carry a JSON body with message/type/code; no token in it.
        log.error("Graph API %s failed: %s %s", path, resp.status_code, resp.text[:500])
        resp.raise_for_status()
    return resp.json()


class GraphError(RuntimeError):
    """A Graph API error with Meta's own message (never contains the token)."""

    def __init__(self, code, message: str):
        super().__init__(message)
        self.code = code


def page_call(method: str, path: str, params: dict | None = None) -> dict:
    """One Graph request with the Page token: GET params in the query, POST/DELETE in the body."""
    headers = {"Authorization": f"Bearer {page_token()}"}
    url = f"{_BASE}/{path}"
    if method == "GET":
        resp = _client.get(url, params=params or {}, headers=headers)
    elif method == "POST":
        resp = _client.post(url, data=params or {}, headers=headers)
    elif method == "DELETE":
        resp = _client.request("DELETE", url, params=params or {}, headers=headers)
    else:
        raise ValueError(method)
    try:
        data = resp.json()
    except ValueError:
        resp.raise_for_status()
        raise GraphError(None, "Unexpected answer from Facebook") from None
    if isinstance(data, dict) and "error" in data:
        err = data["error"]
        log.warning("Graph API %s %s failed: %s", method, path.split("/")[0], err.get("code"))
        raise GraphError(err.get("code"), (err.get("error_user_msg") or err.get("message") or "Facebook error")[:300])
    return data


def subscribe_page(fields: list[str]) -> dict:
    """Subscribe this app to the Page's webhook fields (e.g. messages, feed)."""
    return _post(f"{settings.page_id}/subscribed_apps", {"subscribed_fields": ",".join(fields)})


def _app_token() -> str:
    return f"{settings.app_id}|{settings.app_secret}"


def app_subscription_fields() -> tuple[str, list[str]]:
    """(callback_url, fields) of the app's 'page' webhook subscription."""
    data = _get(f"{settings.app_id}/subscriptions", _app_token())
    for sub in data.get("data", []):
        if sub.get("object") == "page":
            return sub.get("callback_url", ""), [f["name"] for f in sub.get("fields", [])]
    return "", []


def set_app_subscription(callback_url: str, fields: list[str]) -> dict:
    """Set which Page fields the app receives. Meta re-verifies the callback URL."""
    resp = _client.post(
        f"{_BASE}/{settings.app_id}/subscriptions",
        data={
            "object": "page",
            "callback_url": callback_url,
            "verify_token": settings.verify_token,
            "fields": ",".join(fields),
            "include_values": "true",
            "access_token": _app_token(),
        },
    )
    data = resp.json()
    if "error" in data:
        err = data["error"]
        raise RuntimeError(f"App subscription failed: {err.get('code')} {err.get('message', '')[:200]}")
    return data


def subscribed_fields() -> list[str]:
    data = _get(f"{settings.page_id}/subscribed_apps", page_token())
    for app in data.get("data", []):
        if app.get("id") == settings.app_id:
            return app.get("subscribed_fields", [])
    return []


def send_message(recipient_psid: str, text: str) -> dict:
    """Reply in Messenger. messaging_type RESPONSE = answering the user's message."""
    return _post(
        "me/messages",
        {
            "recipient": json.dumps({"id": recipient_psid}),
            "messaging_type": "RESPONSE",
            "message": json.dumps({"text": text[:2000]}),
        },
    )


def sender_action(recipient_psid: str, action: str) -> dict:
    """Show "seen" or "typing..." in Messenger. Sent on its own, without a message."""
    if action not in ("mark_seen", "typing_on", "typing_off"):
        raise ValueError(action)
    return _post("me/messages", {"recipient": json.dumps({"id": recipient_psid}), "sender_action": action})


def reply_to_comment(comment_id: str, text: str) -> dict:
    return _post(f"{comment_id}/comments", {"message": text})


def hide_comment(comment_id: str) -> dict:
    """Hide (not delete) a comment: reversible from the Page."""
    return _post(comment_id, {"is_hidden": "true"})


def publish_post(message: str, link: str | None = None) -> str:
    """Publish a post on the Page now. Needs pages_manage_posts. Returns the new post id."""
    data = {"message": message}
    if link:
        data["link"] = link
    return _post(f"{settings.page_id}/feed", data)["id"]


def ig_send_message(ig_user_id: str, recipient_id: str, text: str) -> dict:
    """Instagram DM via the Graph API (needs the Instagram Messaging product on the app)."""
    return _post(
        f"{ig_user_id}/messages",
        {"recipient": json.dumps({"id": recipient_id}), "message": json.dumps({"text": text[:2000]})},
    )


def ig_reply_comment(comment_id: str, text: str) -> dict:
    return _post(f"{comment_id}/replies", {"message": text})


def user_profile(psid: str) -> dict:
    """Public profile of someone who messaged the Page: name and a short-lived picture URL.

    Needs the Business Asset User Profile Access feature once the app is live; in development
    mode it works for people with a role on the app. Returns {} when Meta shares nothing.
    """
    return _get(psid, page_token(), {"fields": "first_name,last_name,name,profile_pic"})
