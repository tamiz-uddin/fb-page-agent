"""Webhook server and dashboard for social media automation.

- GET  /webhook  Meta's verification handshake
- POST /webhook  Meta events, parsed by the platform connectors in ./connectors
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

import autonomy
import bus
import db
import insights
import jobs
import memory
import profiles
import studio
import telegram_bot
import training
import voice
from agent import decide
from config import settings
import connectors
from connectors import Incoming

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


async def _digest_loop() -> None:
    """Send the daily summary to Telegram once a day at the chosen hour (server local time)."""
    import datetime

    while True:
        try:
            cfg = autonomy.settings()
            now = datetime.datetime.now()
            today = now.date().isoformat()
            if (cfg["digest_enabled"] and now.hour == cfg["digest_hour"]
                    and db.get_setting("digest_sent_on") != today and telegram_bot.owner_chat_id() is not None):
                db.set_setting("digest_sent_on", today)
                text = await asyncio.to_thread(insights.digest_text)
                await asyncio.to_thread(telegram_bot.send, text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Daily summary failed: %s", type(exc).__name__)
        await asyncio.sleep(300)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    if added := db.backfill_contacts():
        log.info("People: created %d from earlier messages", added)
    jobs.submit(profiles.backfill)
    bus.bind_loop(asyncio.get_running_loop())
    tasks = [asyncio.create_task(_purge_loop()), asyncio.create_task(studio.publish_loop())]
    if telegram_bot.enabled():
        tasks.append(asyncio.create_task(telegram_bot.poll_forever()))
        tasks.append(asyncio.create_task(_digest_loop()))
    yield
    for task in tasks:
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
    items = [item for c in connectors.all_connectors() for item in c.parse(payload)]
    for item in items:
        background.add_task(handle_incoming, item)
    return {"status": "ok" if items else "ignored"}


def handle_incoming(item: Incoming) -> None:
    ev = db.insert_event(
        platform=item.platform,
        channel=item.channel,
        external_id=item.external_id,
        sender_id=item.sender_id,
        sender_name=item.sender_name,
        post_id=item.post_id,
        text=item.text,
        status=db.THINKING,
    )
    if ev:  # None: a retry of something already stored
        if item.sender_id:
            db.touch_contact(item.platform, item.sender_id, item.sender_name)
            try:  # first message from someone: learn their name before notifying anyone
                contact = profiles.ensure(item.platform, item.sender_id)
                if contact and contact.get("name") and not ev.get("sender_name"):
                    ev = db.get_event(ev["id"]) or ev
            except Exception as exc:
                log.info("Profile lookup skipped: %s", type(exc).__name__)
        _process(ev)


# --------------------------------------------------------------------------- pipeline


def perform(ev: dict, action: str, reply: str = "") -> None:
    """Carry out an action through the event's platform connector. Raises on API errors."""
    connector = connectors.get(ev["platform"])
    if action == "reply":
        connector.reply(ev, reply)
    elif action == "hide":
        connector.hide(ev)
    else:
        raise ValueError(f"Nothing to perform for action {action!r}")


def act(ev: dict, action: str, text: str, by: str) -> dict:
    """A person's decision (dashboard or Telegram): perform it, record it, tell the dashboard.

    Raises on API errors, leaving the event unchanged.
    """
    if ev["status"] == db.FOLLOW_UP and action == "reply":
        return _follow_up(ev, text, by)
    perform(ev, action, text)
    fields = {"status": db.SENT if action == "reply" else db.HIDDEN, "handled_by": by, "error": None}
    if action == "reply":
        fields["reply"] = text
        # Keep the agent's unsent suggestion when the owner wrote something else: voice learning uses the pair.
        if (ev["status"] in (db.DRAFT, db.ERROR, db.DRY_RUN, db.ESCALATED) and ev.get("action") == "reply"
                and ev.get("reply") and ev["reply"].strip() != text.strip()):
            fields["draft"] = ev["reply"]
    updated = db.update_event(ev["id"], **fields)
    bus.publish("event", updated)
    if action == "reply":
        memory.schedule_update(updated)
        jobs.submit(voice.maybe_relearn)
    return updated


def _follow_up(ev: dict, text: str, by: str) -> dict:
    """The owner's follow-up after the agent's holding reply: a new outgoing message in the thread."""
    perform(ev, "reply", text)
    done = db.update_event(ev["id"], status=db.RESOLVED, handled_by=ev["handled_by"])
    bus.publish("event", done)
    out = db.insert_event(
        platform=ev["platform"], channel=ev["channel"], external_id=f"out:{ev['id']}:{time.time_ns()}",
        sender_id=ev["sender_id"], sender_name=ev.get("sender_name"), post_id=ev.get("post_id"),
        text=None, action="reply", reply=text, status=db.SENT, handled_by=by,
    )
    bus.publish("event", out)
    memory.schedule_update({**done, "reply": text, "status": db.SENT})
    return out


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
    context = assistant_context(ev)
    decision = decide(channel=ev["channel"], text=ev["text"], platform=ev["platform"], context=context,
                      scope=training.scope())
    latency_ms = int((time.monotonic() - started) * 1000)
    mode = current_mode()

    fields = {
        "action": decision.action,
        "reply": decision.reply,
        "reason": decision.reason,
        "topic": decision.topic,
        "confidence": decision.confidence,
        "emotion": decision.emotion,
        "latency_ms": latency_ms,
        "handled_by": "agent",
        "error": None,
    }
    send, note = autonomy.may_send(decision, mode, ev)
    if decision.action == "ignore":
        fields["status"] = db.IGNORED
    elif decision.action == "escalate":
        fields["status"] = db.ESCALATED
    elif mode == "dry_run":
        fields["status"] = db.DRY_RUN
    elif not send:
        fields["status"] = db.DRAFT
        if note:
            fields["reason"] = f"{decision.reason} {note}".strip()
    else:
        try:
            perform(ev, decision.action, decision.reply)
            if decision.action == "hide":
                fields["status"] = db.HIDDEN
            else:
                fields["status"] = db.FOLLOW_UP if decision.follow_up else db.SENT
        except Exception as exc:
            fields["status"] = db.ERROR
            fields["error"] = graph_error_text(exc)
            log.error("Action %s failed for event %s: %s", decision.action, ev["id"], fields["error"])

    updated = db.update_event(ev["id"], **fields)
    log.info("%s/%s event=%s action=%s status=%s %dms", ev["platform"], ev["channel"], ev["id"], decision.action,
             fields["status"], latency_ms)
    bus.publish("event", updated)
    telegram_bot.notify(updated)
    if fields["status"] == db.ERROR:
        autonomy.check_breaker(mode)
    memory.schedule_update(updated)


def assistant_context(ev: dict) -> str:
    """Owner's voice and memory of the person, for the decision prompt. Never fails the reply."""
    parts = []
    for build in (training.context,
                  lambda: voice.context_for(ev["text"] or "", ev["channel"]),
                  lambda: memory.context_for(ev["platform"], ev.get("sender_id"), ev["channel"]),
                  lambda: training.history_for(ev)):
        try:
            parts.append(build())
        except Exception as exc:
            log.error("Building prompt context failed: %s: %s", type(exc).__name__, str(exc)[:200])
    return "".join(parts)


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
