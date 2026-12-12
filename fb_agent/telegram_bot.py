"""Telegram approvals: drafts, escalations and failures reach the owner's phone.

Each notification has buttons (Send / Edit / Skip, or Reply / Resolve). Replying
to a notification, or to an Edit prompt, sends that text as the reply.

Security
- Only one chat is trusted: the one paired from the signed-in dashboard with a
  one-time deep link (t.me/<bot>?start=<code>, valid 10 minutes, stored hashed).
  Messages and button presses from anyone else are ignored without an answer.
- The bot token sits in the request path, so errors are logged without URLs.
- Uses long polling (getUpdates), so no public endpoint is needed. Run a single
  server process: Telegram allows one poller per bot.
"""
import asyncio
import datetime
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import threading
import time

import httpx

import bus
import db
from config import settings

log = logging.getLogger("fb_agent.telegram")

API = "https://api.telegram.org"
PAIR_TTL = 600
POLL_TIMEOUT = 30
NOTIFY_STATUSES = (db.DRAFT, db.ESCALATED, db.ERROR, db.FOLLOW_UP)
TEXT_LIMIT = 1200  # per quoted field; a Telegram message holds 4096 characters

# trust_env=False: an ambient proxy env var must not reroute (or, if
# malformed, crash) Telegram calls; the token is in the request path.
_client = httpx.Client(timeout=15.0, trust_env=False)
_bot: dict | None = None
# Serialises actions taken from Telegram (approve/skip/reply, post approval,
# pairing) so a double-tap or two updates handled at once cannot carry the
# same action out twice. Polling is already sequential; this also covers
# handle_update being called from anywhere else. It cannot stop a dashboard
# action racing a Telegram one: that needs the claim in app.act() itself.
_action_lock = threading.RLock()

STATUS_LABEL = {
    db.DRAFT: "Waiting for your approval",
    db.ESCALATED: "Needs you",
    db.FOLLOW_UP: "Agent replied, please follow up",
    db.ERROR: "Failed to send",
    db.SENT: "Sent",
    db.HIDDEN: "Hidden",
    db.RESOLVED: "Resolved",
    db.IGNORED: "Ignored",
    db.DRY_RUN: "Dry run",
}
CHANNEL_LABEL = {"dm": "message", "comment": "comment"}
# The first line of every notification and Edit prompt names the event, so a
# reply to either can be matched without keeping state.
_EVENT_REF = re.compile(r"^(?:Write your reply to )?#(\d+)\b")


class TelegramError(Exception):
    pass


def enabled() -> bool:
    return bool(settings.telegram_bot_token)


def _url(method: str) -> str:
    return f"{API}/bot{settings.telegram_bot_token}/{method}"


def _safe(exc: Exception) -> str:
    """Describe an error without the request URL, which contains the token."""
    if isinstance(exc, TelegramError):
        return str(exc)
    if isinstance(exc, httpx.HTTPError):
        return type(exc).__name__
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def _result(response: httpx.Response):
    try:
        data = response.json()
    except ValueError:
        raise TelegramError(f"HTTP {response.status_code}") from None
    if not isinstance(data, dict) or not data.get("ok"):
        description = data.get("description") if isinstance(data, dict) else None
        raise TelegramError(str(description or f"HTTP {response.status_code}")[:200])
    return data.get("result")


def call(method: str, **params):
    try:
        response = _client.post(_url(method), json=params)
    except httpx.HTTPError as exc:
        raise TelegramError(_safe(exc)) from None
    return _result(response)


def owner_chat_id() -> int | None:
    value = db.get_setting("telegram_chat_id")
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def _is_owner(chat_id) -> bool:
    owner = owner_chat_id()
    return owner is not None and chat_id == owner


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def bot_info() -> dict:
    global _bot
    if _bot is None:
        _bot = call("getMe")
    return _bot


def status() -> dict:
    out = {"configured": enabled(), "connected": owner_chat_id() is not None, "bot_username": None, "error": None}
    if enabled():
        try:
            out["bot_username"] = bot_info().get("username")
        except TelegramError as exc:
            out["error"] = str(exc)
    return out


def start_pairing() -> dict:
    """A one-time link that makes the chat opening it the owner chat."""
    code = secrets.token_urlsafe(18)  # A-Z a-z 0-9 _ - only, as deep links require
    expires_at = time.time() + PAIR_TTL
    db.set_setting("telegram_pair", json.dumps({"hash": _hash(code), "exp": expires_at}))
    return {"link": f"https://t.me/{bot_info()['username']}?start={code}", "expires_at": expires_at}


def _try_pair(chat_id: int, code: str) -> bool:
    with _action_lock:
        return _try_pair_locked(chat_id, code)


def _try_pair_locked(chat_id: int, code: str) -> bool:
    raw = db.get_setting("telegram_pair")
    if not raw:
        return False
    try:
        pending = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(pending, dict):
        return False
    try:
        expires = float(pending.get("exp") or 0)
    except (TypeError, ValueError):
        return False
    # Encode before comparing: stored values are ASCII, input may not be.
    if (time.time() > expires
            or not hmac.compare_digest(str(pending.get("hash") or "").encode(), _hash(code).encode())):
        return False
    db.delete_setting("telegram_pair")
    db.set_setting("telegram_chat_id", str(chat_id))
    log.info("Telegram owner chat connected")
    bus.publish("telegram", {"connected": True})
    send(
        "Connected. Messages that need you will arrive here.\n\n"
        "Use the buttons to send or skip a suggested reply, or reply to any notification "
        "with your own text to send that instead."
    )
    return True


def disconnect() -> None:
    if owner_chat_id() is not None:
        try:
            send("Disconnected from the dashboard. You will get no more notifications here.")
        except TelegramError:
            pass
    db.delete_setting("telegram_chat_id")
    db.delete_setting("telegram_pair")
    bus.publish("telegram", {"connected": False})


def send(text: str, **params) -> dict:
    chat_id = owner_chat_id()
    if chat_id is None:
        raise TelegramError("No Telegram chat is connected")
    return call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
                link_preview_options={"is_disabled": True}, **params)


def _clip(text: str | None) -> str:
    text = (text or "").strip()
    return html.escape(text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + "…")


def format_event(ev: dict, footer: str = "") -> str:
    platform = (ev.get("platform") or "facebook").capitalize()
    lines = [
        f"#{ev['id']} · {html.escape(STATUS_LABEL.get(ev['status'], ev['status']))}",
        f"<b>{html.escape(ev.get('sender_name') or 'Someone')}</b> · {platform} "
        f"{CHANNEL_LABEL.get(ev['channel'], ev['channel'])}",
        "",
        f"<blockquote>{_clip(ev.get('text'))}</blockquote>",
    ]
    if ev.get("reply") and ev.get("action") == "reply":
        sent = ev["status"] in (db.SENT, db.FOLLOW_UP)
        lines += ["", "<b>Agent's reply (sent)</b>" if ev["status"] == db.FOLLOW_UP
                  else "<b>Reply</b>" if sent else "<b>Suggested reply</b>", _clip(ev["reply"])]
    elif ev.get("action") == "hide" and ev["status"] not in (db.HIDDEN,):
        lines += ["", "<b>Suggested:</b> hide this comment"]
    if ev.get("reason") and ev["status"] in NOTIFY_STATUSES:
        lines += ["", f"<i>{_clip(ev['reason'])}</i>"]
    if ev.get("topic") and ev["status"] in NOTIFY_STATUSES:
        lines += [f"Topic: {html.escape(ev['topic'])} · mood: {html.escape(ev.get('emotion') or '?')}"
                  f" · confidence: {html.escape(ev.get('confidence') or '?')}"]
    if ev.get("error") and ev["status"] == db.ERROR:
        lines += [f"<i>Error: {_clip(ev['error'])}</i>"]
    if footer:
        lines += ["", footer]
    return "\n".join(lines)


def buttons(ev: dict) -> dict:
    i = ev["id"]
    if ev["status"] in (db.DRAFT, db.ERROR) and ev.get("action") == "reply" and ev.get("reply"):
        row = [("Send", f"a:{i}"), ("Edit", f"e:{i}"), ("Skip", f"s:{i}")]
    elif ev["status"] in (db.DRAFT, db.ERROR) and ev.get("action") == "hide":
        row = [("Hide", f"a:{i}"), ("Reply", f"e:{i}"), ("Skip", f"s:{i}")]
    else:
        row = [("Reply", f"e:{i}"), ("Resolve", f"s:{i}")]
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row]]}


def notify(ev: dict | None) -> None:
    """Called from the pipeline. Never raises: Telegram trouble must not stop replies."""
    if not ev or not enabled() or ev["status"] not in NOTIFY_STATUSES or owner_chat_id() is None:
        return
    try:
        send(format_event(ev), reply_markup=buttons(ev))
    except Exception as exc:
        log.warning("Telegram notification for event %s failed: %s", ev["id"], _safe(exc))


def _who() -> str:
    return f"{settings.admin_username} (Telegram)"


def _carry_out(event_id: int, op: str, text: str = "") -> tuple[dict | None, str]:
    """Returns (updated event or None, short result for the owner).

    Held under _action_lock from the status check to the send, so approving
    the same event twice from Telegram sends it once; the second attempt
    re-reads the event, sees it handled, and says so.
    """
    with _action_lock:
        return _carry_out_locked(event_id, op, text)


def _carry_out_locked(event_id: int, op: str, text: str = "") -> tuple[dict | None, str]:
    from app import AlreadySent, act, graph_error_text

    ev = db.get_event(event_id)
    if not ev:
        return None, "That message no longer exists."
    if ev["status"] in (db.SENT, db.HIDDEN, db.SENDING, db.MERGED) or (ev["status"] == db.FOLLOW_UP and op == "approve"):
        return None, "Already handled."
    if op == "skip":
        updated = db.update_event(event_id, status=db.RESOLVED, handled_by=_who())
        bus.publish("event", updated)
        return updated, "Marked as resolved."
    if op == "approve":
        if ev["action"] not in ("reply", "hide"):
            return None, "The agent proposed nothing to approve."
        action, text = ev["action"], ev["reply"] or ""
    else:
        action = "reply"
    try:
        updated = act(ev, action, text, _who())
    except AlreadySent:
        return None, "Already sent."
    except Exception as exc:
        platform = "Instagram" if ev.get("platform") == "instagram" else "Facebook"
        return None, f"{platform} rejected it: {graph_error_text(exc)}"
    return updated, "Sent." if action == "reply" else "Hidden."


def notify_post(post: dict) -> None:
    """Ask the owner to approve a Page post. Never raises."""
    if not enabled() or owner_chat_id() is None:
        return
    # AGENT_TIMEZONE, not the server's timezone.
    when = (datetime.datetime.fromtimestamp(post["scheduled_at"], settings.tzinfo).strftime("%d %b %H:%M")
            if post.get("scheduled_at") else "as soon as you approve")
    text = (f"P{post['id']} · Page post for approval\nPublishes: {when}\n\n"
            f"<blockquote>{_clip(post['text'])}</blockquote>"
            + (f"\n{html.escape(post['link'])}" if post.get("link") else ""))
    keyboard = {"inline_keyboard": [[{"text": "Approve", "callback_data": f"pa:{post['id']}"},
                                     {"text": "Discard", "callback_data": f"pd:{post['id']}"}]]}
    try:
        send(text, reply_markup=keyboard)
    except Exception as exc:
        log.warning("Telegram post approval for %s failed: %s", post["id"], _safe(exc))


def _on_post_callback(op: str, post_id: int, message: dict, answer) -> None:
    with _action_lock:
        _on_post_callback_locked(op, post_id, message, answer)


def _on_post_callback_locked(op: str, post_id: int, message: dict, answer) -> None:
    import studio

    post = db.get_post(post_id)
    if not post:
        answer("That post no longer exists.", alert=True)
        return
    if op == "pd":
        updated = db.update_post_if(post_id, (db.POST_PENDING, db.POST_SCHEDULED), status=db.POST_DRAFT)
        if updated is None:
            answer("Already handled.", alert=True)
            return
        result = "Moved back to drafts."
        bus.publish("post", updated)
    elif post["status"] != db.POST_PENDING:
        # A stale approval button must not publish a post that was edited or
        # moved back to drafts after the message was sent.
        answer("This post is no longer awaiting approval.", alert=True)
        return
    else:
        try:
            updated = studio.approve(post_id)
        except (LookupError, ValueError) as exc:
            answer(str(exc), alert=True)
            return
        result = {db.POST_SCHEDULED: "Approved and scheduled.", db.POST_PUBLISHED: "Published."}.get(
            updated["status"], f"Failed: {updated.get('error') or 'unknown error'}")
    answer(result[:200])
    if message.get("message_id"):
        try:
            call("editMessageText", chat_id=owner_chat_id(), message_id=message["message_id"],
                 text=f"P{post_id} · {html.escape(result)}\n\n<blockquote>{_clip(updated['text'])}</blockquote>",
                 parse_mode="HTML", reply_markup={"inline_keyboard": []})
        except TelegramError as exc:
            log.info("Could not update Telegram message: %s", exc)


def _command(text: str) -> None:
    from app import current_mode

    command = text.split()[0].split("@")[0].lower()
    if command == "/pause":
        db.set_setting("mode", "review")
        bus.publish("settings", {"mode": "review", "by": _who()})
        send("Paused: every reply now waits for your approval. Send /resume to let the agent reply again.")
    elif command == "/resume":
        db.set_setting("mode", "auto")
        bus.publish("settings", {"mode": "auto", "by": _who()})
        send("Resumed: the agent replies on its own again (topics set to ask you still come here).")
    elif command == "/status":
        waiting = len(db.list_events(list(db.NEEDS_ATTENTION), limit=200))
        label = {"auto": "Auto-reply", "review": "Review first", "dry_run": "Dry run"}.get(current_mode(), current_mode())
        send(f"Mode: <b>{label}</b>\nWaiting for you: {waiting}")
    elif command in ("/summary", "/digest"):
        import insights

        send(insights.digest_text())
    else:
        send("Commands: /status, /pause, /resume, /summary\n\n"
             "Reply to a notification with your text to send it as the reply.")


def _on_callback(query: dict) -> None:
    def answer(text: str = "", alert: bool = False) -> None:
        call("answerCallbackQuery", callback_query_id=query["id"], text=text[:200], show_alert=alert)

    message = query.get("message") or {}
    if not _is_owner(query.get("from", {}).get("id")) or not _is_owner(message.get("chat", {}).get("id")):
        return  # not ours: no answer, no hint that the bot does anything
    op, _, raw_id = (query.get("data") or "").partition(":")
    if op not in ("a", "e", "s", "pa", "pd") or not raw_id.isdigit():
        answer()
        return
    if op in ("pa", "pd"):
        _on_post_callback(op, int(raw_id), message, answer)
        return
    event_id = int(raw_id)

    if op == "e":
        ev = db.get_event(event_id)
        if not ev:
            answer("That message no longer exists.", alert=True)
            return
        draft = f"\n\nSuggested:\n<code>{_clip(ev['reply'])}</code>" if ev.get("reply") else ""
        send(f"Write your reply to #{event_id} ({html.escape(ev.get('sender_name') or 'Someone')}).{draft}",
             reply_markup={"force_reply": True, "input_field_placeholder": "Your reply"})
        answer()
        return

    updated, result = _carry_out(event_id, "approve" if op == "a" else "skip")
    answer(result, alert=updated is None)
    if updated and message.get("message_id"):
        _close(message["message_id"], updated, result)


def _close(message_id: int, ev: dict, result: str) -> None:
    """Rewrite a notification with its outcome and remove its buttons."""
    try:
        call("editMessageText", chat_id=owner_chat_id(), message_id=message_id,
             text=format_event(ev, f"<b>{html.escape(result)}</b>"), parse_mode="HTML",
             reply_markup={"inline_keyboard": []})
    except TelegramError as exc:
        log.info("Could not update Telegram message: %s", exc)


def _on_message(message: dict) -> None:
    chat = message.get("chat", {})
    if chat.get("type") != "private":
        return
    text = (message.get("text") or "").strip()
    if text.startswith("/start "):
        if chat.get("id") is not None:
            _try_pair(chat["id"], text.split(" ", 1)[1].strip())
        return
    if not _is_owner(chat.get("id")) or not _is_owner(message.get("from", {}).get("id")):
        return

    original = message.get("reply_to_message") or {}
    match = _EVENT_REF.match(original.get("text") or "") if original.get("from", {}).get("is_bot") else None
    if match and text:
        if len(text) > 2000:
            send("That reply is too long (2000 characters at most).")
            return
        updated, result = _carry_out(int(match.group(1)), "reply", text)
        send(html.escape(result) if updated is None else f"#{updated['id']}: {html.escape(result)}")
        return
    _command(text if text.startswith("/") else "/help")


def handle_update(update: dict) -> None:
    if not isinstance(update, dict):
        return
    if isinstance(update.get("callback_query"), dict):
        _on_callback(update["callback_query"])
    elif isinstance(update.get("message"), dict):
        _on_message(update["message"])


async def poll_forever() -> None:
    offset = int(db.get_setting("telegram_offset", "0") or 0)
    backoff = 1
    timeout = httpx.Timeout(10.0, read=POLL_TIMEOUT + 10)
    log.info("Telegram approvals: polling for updates")
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        while True:
            try:
                params: dict = {"timeout": POLL_TIMEOUT, "allowed_updates": ["message", "callback_query"]}
                if offset:
                    params["offset"] = offset
                try:
                    response = await client.post(_url("getUpdates"), json=params)
                except httpx.HTTPError as exc:
                    raise TelegramError(_safe(exc)) from None
                for update in _result(response):
                    offset = update["update_id"] + 1
                    try:
                        await asyncio.to_thread(handle_update, update)
                    except Exception as exc:
                        log.error("Telegram update failed: %s", _safe(exc))
                    await asyncio.to_thread(db.set_setting, "telegram_offset", str(offset))
                backoff = 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Telegram polling failed, retrying in %ds: %s", backoff, _safe(exc))
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
