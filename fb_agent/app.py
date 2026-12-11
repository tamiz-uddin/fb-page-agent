"""Webhook server for Facebook Page automation.

- GET  /webhook  Meta's verification handshake
- POST /webhook  Page events (Messenger messages, feed comments)

Each POST is checked against the X-Hub-Signature-256 header, acknowledged
with 200 straight away, and processed in the background. Meta disables the
webhook if delivery keeps failing for an hour, so the handler must stay fast.
"""
import hashlib
import hmac
import json
import logging
from collections import OrderedDict

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from agent import decide
from config import settings
from fb_client import hide_comment, reply_to_comment, send_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fb_agent")

app = FastAPI(title="Facebook Page Automation Agent")


class _SeenIds:
    """Remembers recent event ids so Meta's retries are not handled twice."""

    def __init__(self, max_size: int = 5000) -> None:
        self._ids: OrderedDict[str, None] = OrderedDict()
        self._max = max_size

    def add(self, event_id: str) -> bool:
        """Return True if the id is new."""
        if event_id in self._ids:
            return False
        self._ids[event_id] = None
        if len(self._ids) > self._max:
            self._ids.popitem(last=False)
        return True


seen = _SeenIds()


def _valid_signature(body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@app.get("/webhook", response_class=PlainTextResponse)
def verify(
    mode: str = Query(alias="hub.mode", default=""),
    token: str = Query(alias="hub.verify_token", default=""),
    challenge: str = Query(alias="hub.challenge", default=""),
) -> str:
    if mode == "subscribe" and hmac.compare_digest(token, settings.verify_token):
        return challenge
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/webhook")
async def receive(request: Request, background: BackgroundTasks) -> dict:
    body = await request.body()
    if not _valid_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=403, detail="Bad signature")

    payload = json.loads(body)
    if payload.get("object") != "page":
        return {"status": "ignored"}

    for entry in payload.get("entry", []):
        for event in entry.get("messaging", []):
            background.add_task(handle_message_event, event)
        for change in entry.get("changes", []):
            if change.get("field") == "feed":
                background.add_task(handle_feed_change, change.get("value", {}))

    return {"status": "ok"}


def handle_message_event(event: dict) -> None:
    message = event.get("message")
    if not message or message.get("is_echo"):
        return  # delivery/read receipts, or our own outgoing messages
    text = message.get("text")
    sender_id = event.get("sender", {}).get("id")
    mid = message.get("mid", "")
    if not text or not sender_id or not seen.add(f"msg:{mid}"):
        return

    decision = decide(channel="messenger", text=text)
    log.info("messenger mid=%s action=%s reason=%s", mid, decision.action, decision.reason)

    if decision.action == "reply" and decision.reply:
        if settings.dry_run:
            log.info("[DRY_RUN] would send Messenger reply to mid=%s", mid)
        else:
            send_message(sender_id, decision.reply)
    elif decision.action == "escalate":
        log.warning("ESCALATE messenger mid=%s: %s", mid, decision.reason)


def handle_feed_change(value: dict) -> None:
    if value.get("item") != "comment" or value.get("verb") != "add":
        return
    comment_id = value.get("comment_id")
    text = value.get("message")
    author_id = value.get("from", {}).get("id")
    if not comment_id or not text or not seen.add(f"comment:{comment_id}"):
        return
    if author_id == settings.page_id:
        return  # our own reply; answering it would loop

    decision = decide(channel="comment", text=text)
    log.info("comment id=%s action=%s reason=%s", comment_id, decision.action, decision.reason)

    if settings.dry_run:
        if decision.action in ("reply", "hide"):
            log.info("[DRY_RUN] would %s comment id=%s", decision.action, comment_id)
        return

    if decision.action == "reply" and decision.reply:
        reply_to_comment(comment_id, decision.reply)
    elif decision.action == "hide":
        hide_comment(comment_id)
    elif decision.action == "escalate":
        log.warning("ESCALATE comment id=%s: %s", comment_id, decision.reason)
