"""Webhook server and dashboard for Facebook Page automation.

- GET  /webhook  Meta's verification handshake
- POST /webhook  Page events (Messenger messages, feed comments)
- /api/...       Dashboard API (login required), see api.py
- /              Dashboard UI (built React app in ../web/dist)

Each webhook POST is checked against X-Hub-Signature-256, acknowledged with
200 straight away, and processed in the background. Meta disables the webhook
if delivery keeps failing for an hour, so the handler must stay fast.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import bus
import db
from agent import decide
from config import settings
from fb_client import hide_comment, reply_to_comment, send_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fb_agent")
# httpx logs every request URL at INFO; Graph API's debug_token carries a token
# in its query string, so keep these loggers quiet.
for _name in ("httpx", "httpcore", "openai", "anthropic"):
    logging.getLogger(_name).setLevel(logging.WARNING)

_SECRET_QUERY = re.compile(r"((?:hub[._]verify_token|access_token)=)[^&\s]+", re.IGNORECASE)


class _RedactQuery(logging.Filter):
    """Meta's webhook handshake puts the verify token in the URL; keep it out of access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_SECRET_QUERY.sub(r"\1[redacted]", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactQuery())

MODES = ("auto", "review", "dry_run")


def current_mode() -> str:
    default = "dry_run" if settings.dry_run else "auto"
    mode = db.get_setting("mode", default)
    return mode if mode in MODES else default


async def _purge_loop() -> None:
    while True:
        removed = db.purge_older_than(settings.retention_days)
        if removed:
            log.info("Retention: deleted %d events older than %d days", removed, settings.retention_days)
        await asyncio.sleep(6 * 3600)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    bus.bind_loop(asyncio.get_running_loop())
    task = asyncio.create_task(_purge_loop())
    yield
    task.cancel()


app = FastAPI(title="Facebook Page Automation Agent", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="fbagent_session",
    max_age=7 * 24 * 3600,
    same_site="strict",
    https_only=settings.cookie_secure,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if not request.url.path.startswith("/webhook"):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
    return response


# --------------------------------------------------------------------------- webhook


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
    mid = message.get("mid")
    if not text or not sender_id or not mid:
        return
    ev = db.insert_event(
        channel="messenger", external_id=mid, sender_id=sender_id, text=text, status=db.THINKING
    )
    if ev:
        _process(ev)


def handle_feed_change(value: dict) -> None:
    if value.get("item") != "comment" or value.get("verb") != "add":
        return
    comment_id = value.get("comment_id")
    text = value.get("message")
    author = value.get("from", {})
    if not comment_id or not text:
        return
    if author.get("id") == settings.page_id:
        return  # our own reply; answering it would loop
    ev = db.insert_event(
        channel="comment",
        external_id=comment_id,
        sender_id=author.get("id"),
        sender_name=author.get("name"),
        post_id=value.get("post_id"),
        text=text,
        status=db.THINKING,
    )
    if ev:
        _process(ev)


# --------------------------------------------------------------------------- pipeline


def perform(ev: dict, action: str, reply: str = "") -> None:
    """Carry out an action on Facebook. Raises on Graph API errors."""
    if action == "reply":
        if ev["channel"] == "messenger":
            send_message(ev["sender_id"], reply)
        else:
            reply_to_comment(ev["external_id"], reply)
    elif action == "hide":
        if ev["channel"] != "comment":
            raise ValueError("Only comments can be hidden")
        hide_comment(ev["external_id"])
    else:
        raise ValueError(f"Nothing to perform for action {action!r}")


def graph_error_text(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            return response.json()["error"]["message"][:300]
        except Exception:
            return f"HTTP {response.status_code}"
    return str(exc)[:300]


def _process(ev: dict) -> None:
    bus.publish("event", ev)
    started = time.monotonic()
    decision = decide(channel=ev["channel"], text=ev["text"])
    latency_ms = int((time.monotonic() - started) * 1000)
    mode = current_mode()

    fields = {
        "action": decision.action,
        "reply": decision.reply,
        "reason": decision.reason,
        "latency_ms": latency_ms,
        "handled_by": "agent",
        "error": None,
    }
    if decision.action == "ignore":
        fields["status"] = db.IGNORED
    elif decision.action == "escalate":
        fields["status"] = db.ESCALATED
    elif mode == "dry_run":
        fields["status"] = db.DRY_RUN
    elif mode == "review":
        fields["status"] = db.DRAFT
    else:
        try:
            perform(ev, decision.action, decision.reply)
            fields["status"] = db.SENT if decision.action == "reply" else db.HIDDEN
        except Exception as exc:
            fields["status"] = db.ERROR
            fields["error"] = graph_error_text(exc)
            log.error("Action %s failed for event %s: %s", decision.action, ev["id"], fields["error"])

    updated = db.update_event(ev["id"], **fields)
    log.info("%s event=%s action=%s status=%s %dms", ev["channel"], ev["id"], decision.action,
             fields["status"], latency_ms)
    bus.publish("event", updated)


# --------------------------------------------------------------------------- dashboard

from api import router as api_router  # noqa: E402  (api imports helpers from this module)

app.include_router(api_router)


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    """Liveness probe for Docker. Reveals nothing about configuration."""
    return {"ok": True}

STATIC_DIR = Path(os.environ.get("STATIC_DIR", Path(__file__).resolve().parent.parent / "web" / "dist"))

if (STATIC_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith(("api/", "webhook")):
        raise HTTPException(status_code=404)
    candidate = (STATIC_DIR / path).resolve()
    if path and candidate.is_file() and STATIC_DIR.resolve() in candidate.parents:
        return FileResponse(candidate)
    index = STATIC_DIR / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    raise HTTPException(status_code=404, detail="Dashboard not built. Run: cd web && npm run build")
