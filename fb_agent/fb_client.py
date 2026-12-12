"""Minimal Facebook Graph API client for the actions the agent may take.

Tokens are sent in the POST body or the Authorization header, never in a URL,
so they do not end up in proxy or server access logs, and they are never logged.
(The one exception is Meta's debug_token, which only accepts the token being
inspected as a query parameter; httpx logging is kept at WARNING for that.)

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
# trust_env=False: an ambient proxy env var must not reroute (or, if malformed,
# crash) Graph calls.
_client = httpx.Client(timeout=15.0, trust_env=False)

_page_token: str | None = None
_lock = threading.Lock()

# Meta error codes meaning the access token itself was rejected (invalid /
# expired / invalidated session), as opposed to a permission or content error.
_AUTH_ERROR_CODES = {102, 190, 463, 467}


class GraphError(RuntimeError):
    """A Graph API error with Meta's own message (never contains the token)."""

    def __init__(self, code, message: str, error_type: str | None = None, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.error_type = error_type
        self.status = status

    @property
    def is_auth_error(self) -> bool:
        return self.code in _AUTH_ERROR_CODES or self.error_type == "OAuthException" or self.status == 401


def _error_of(data: object) -> dict:
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return data["error"]
    return {}


def _is_auth_error(status: int, data: object) -> bool:
    err = _error_of(data)
    return status == 401 or err.get("code") in _AUTH_ERROR_CODES or err.get("type") == "OAuthException"


def _json(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        resp.raise_for_status()
        raise GraphError(None, "Unexpected answer from Facebook", status=resp.status_code) from None
    if not isinstance(data, dict):
        raise GraphError(None, "Unexpected answer from Facebook", status=resp.status_code)
    return data


def _get(path: str, token: str, params: dict | None = None) -> dict:
    resp = _client.get(f"{_BASE}/{path}", params=params or {}, headers={"Authorization": f"Bearer {token}"})
    data = _json(resp)
    err = _error_of(data)
    if err:
        raise GraphError(
            err.get("code"),
            f"Graph API {path.split('/')[0]} failed: {err.get('code')} {str(err.get('message') or '')[:200]}",
            error_type=err.get("type"), status=resp.status_code,
        )
    if resp.is_error:
        resp.raise_for_status()
    return data


def inspect_token(token: str) -> dict:
    """Type, page, scopes and expiry of a token (uses the app token; prints nothing secret)."""
    app_token = f"{settings.app_id}|{settings.app_secret}"
    data = _get("debug_token", app_token, {"input_token": token}).get("data")
    return data if isinstance(data, dict) else {}


def page_token() -> str:
    """The Page access token for FB_PAGE_ID, derived once and cached in memory.

    The cache is dropped (see _invalidate_page_token) when Graph rejects the
    token, so a revoked/rotated derived token recovers without a restart.
    """
    global _page_token
    with _lock:
        if _page_token:
            return _page_token
        configured = settings.page_access_token
        info = inspect_token(configured)
        if not info.get("is_valid"):
            raise RuntimeError("FB_PAGE_ACCESS_TOKEN is not valid (expired or revoked)")
        if info.get("type") == "PAGE":
            if str(info.get("profile_id") or "") != str(settings.page_id):
                raise RuntimeError("FB_PAGE_ACCESS_TOKEN belongs to a different Page than FB_PAGE_ID")
            _page_token = configured
        elif info.get("type") in ("USER", "SYSTEM_USER"):
            data = _get(settings.page_id, configured, {"fields": "access_token,name"})
            if not data.get("access_token"):
                raise RuntimeError("This user cannot manage FB_PAGE_ID, or pages_show_list is missing")
            _page_token = data["access_token"]
            if info.get("type") == "USER":
                exp = info.get("expires_at")
                try:
                    expiry = datetime.datetime.fromtimestamp(exp, settings.tzinfo) if exp else "never"
                except (TypeError, ValueError, OverflowError, OSError):
                    expiry = "unknown"
                log.warning(
                    "Using a User token: Page token for '%s' derived in memory. It stops working when the "
                    "User token expires (%s). Store a long-lived Page token for production.",
                    data.get("name"), expiry,
                )
        else:
            raise RuntimeError(f"Unsupported token type: {info.get('type')}")
        return _page_token


def _invalidate_page_token(stale: str) -> None:
    """Forget the cached token, but only if it is still the rejected one."""
    global _page_token
    with _lock:
        if _page_token == stale:
            _page_token = None


def _get_with_page_token(path: str, params: dict | None = None) -> dict:
    """GET with the Page token; on an auth error, re-derive it and retry once.

    An auth error means Graph rejected the request before acting on it, so
    one retry with a fresh token cannot duplicate an action.
    """
    for attempt in (0, 1):
        token = page_token()
        try:
            return _get(path, token, params)
        except GraphError as exc:
            if attempt or not exc.is_auth_error:
                raise
            log.warning("Graph API rejected the cached Page token; deriving a fresh one")
            _invalidate_page_token(token)
    raise AssertionError("unreachable")  # pragma: no cover


def _post(path: str, data: dict) -> dict:
    for attempt in (0, 1):
        token = page_token()
        resp = _client.post(f"{_BASE}/{path}", data={**data, "access_token": token})
        try:
            payload = _json(resp)
        except GraphError:
            if resp.is_error and attempt == 0 and resp.status_code == 401:
                _invalidate_page_token(token)
                continue
            raise
        err = _error_of(payload)
        if resp.is_error or err:
            if attempt == 0 and _is_auth_error(resp.status_code, payload):
                log.warning("Graph API rejected the cached Page token; deriving a fresh one")
                _invalidate_page_token(token)
                continue
            # Log only the status and Meta's error code: never the body.
            log.error("Graph API %s failed: HTTP %s code %s", path, resp.status_code, err.get("code"))
            if resp.is_error:
                resp.raise_for_status()
            raise GraphError(err.get("code"),
                             str(err.get("error_user_msg") or err.get("message") or "Facebook error")[:300],
                             error_type=err.get("type"), status=resp.status_code)
        return payload
    raise AssertionError("unreachable")  # pragma: no cover


def page_call(method: str, path: str, params: dict | None = None) -> dict:
    """One Graph request with the Page token: GET params in the query, POST/DELETE in the body.

    On an auth error the cached token is dropped, re-derived, and the request
    retried once (Graph rejected it before acting, so this cannot duplicate).
    """
    if method not in ("GET", "POST", "DELETE"):
        raise ValueError(method)
    url = f"{_BASE}/{path}"
    for attempt in (0, 1):
        token = page_token()
        headers = {"Authorization": f"Bearer {token}"}
        if method == "GET":
            resp = _client.get(url, params=params or {}, headers=headers)
        elif method == "POST":
            resp = _client.post(url, data=params or {}, headers=headers)
        else:
            resp = _client.request("DELETE", url, data=params or {}, headers=headers)
        data = _json(resp)
        err = _error_of(data)
        if err or resp.is_error:
            if attempt == 0 and _is_auth_error(resp.status_code, data):
                log.warning("Graph API rejected the cached Page token; deriving a fresh one")
                _invalidate_page_token(token)
                continue
            log.warning("Graph API %s %s failed: %s", method, path.split("/")[0], err.get("code"))
            raise GraphError(err.get("code"),
                             str(err.get("error_user_msg") or err.get("message") or "Facebook error")[:300],
                             error_type=err.get("type"), status=resp.status_code)
        return data
    raise AssertionError("unreachable")  # pragma: no cover


def subscribe_page(fields: list[str]) -> dict:
    """Subscribe this app to the Page's webhook fields (e.g. messages, feed)."""
    return _post(f"{settings.page_id}/subscribed_apps", {"subscribed_fields": ",".join(fields)})


def _app_token() -> str:
    return f"{settings.app_id}|{settings.app_secret}"


def app_subscription_fields() -> tuple[str, list[str]]:
    """(callback_url, fields) of the app's 'page' webhook subscription."""
    data = _get(f"{settings.app_id}/subscriptions", _app_token())
    for sub in data.get("data") or []:
        if isinstance(sub, dict) and sub.get("object") == "page":
            fields = [f["name"] for f in sub.get("fields") or [] if isinstance(f, dict) and f.get("name")]
            return sub.get("callback_url") or "", fields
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
    data = _json(resp)
    err = _error_of(data)
    if err or resp.is_error:
        raise GraphError(err.get("code"),
                         f"App subscription failed: {err.get('code')} {str(err.get('message') or '')[:200]}",
                         error_type=err.get("type"), status=resp.status_code)
    return data


def subscribed_fields() -> list[str]:
    data = _get_with_page_token(f"{settings.page_id}/subscribed_apps")
    for app in data.get("data") or []:
        if isinstance(app, dict) and str(app.get("id") or "") == str(settings.app_id):
            fields = app.get("subscribed_fields")
            return fields if isinstance(fields, list) else []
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
    post_id = _post(f"{settings.page_id}/feed", data).get("id")
    if not post_id:
        raise GraphError(None, "Facebook did not return a post id")
    return str(post_id)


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
    return _get_with_page_token(psid, {"fields": "first_name,last_name,name,profile_pic"})
