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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import autonomy
import bus
import db
import insights
import legal
import jobs
import memory
import profiles
import studio
import telegram_bot
import timing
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


_signals: dict[int, dict] = {}  # event id -> {"seen_at", "typing_at", "seen", "typed_at"}; lost on restart (harmless)


def _signal(ev: dict, action: str) -> None:
    connector = connectors.get(ev["platform"])
    if hasattr(connector, "signal"):
        try:
            connector.signal(ev, action)
        except Exception as exc:  # indicators are cosmetic: never block the reply
            log.info("Sender action %s skipped for event %s: %s", action, ev["id"], type(exc).__name__)


def _signals_due(now: float) -> list[tuple[dict, str]]:
    waiting = {ev["id"]: ev for ev in db.waiting_events()}
    for gone in set(_signals) - set(waiting):
        _signals.pop(gone, None)
    due = []
    for ev_id, sig in _signals.items():
        ev = waiting[ev_id]
        if not sig["seen"] and now >= sig["seen_at"]:
            sig["seen"] = True
            due.append((ev, "mark_seen"))
        if now >= sig["typing_at"] and now - sig.get("typed_at", 0) >= timing.TYPING_REFRESH:
            sig["typed_at"] = now
            due.append((ev, "typing_on"))
    return due


def deliver(ev: dict) -> dict:
    """Send a reply that waited for its natural time (ev is already marked sending)."""
    mode = current_mode()
    if mode != "auto":  # the owner switched to review or dry run while it waited
        updated = db.update_event(ev["id"], status=db.DRAFT if mode == "review" else db.DRY_RUN, send_at=None,
                                  reason=f"{ev.get('reason') or ''} Held: the mode changed before it was sent.".strip())
    else:
        try:
            perform(ev, "reply", ev["reply"] or "")
            updated = db.update_event(ev["id"], status=db.FOLLOW_UP if ev.get("follow_up") else db.SENT,
                                      send_at=None, error=None)
        except Exception as exc:
            updated = db.update_event(ev["id"], status=db.ERROR, error=graph_error_text(exc), send_at=None)
            log.error("Delayed reply failed for event %s: %s", ev["id"], updated["error"])
    bus.publish("event", updated)
    telegram_bot.notify(updated)
    if updated["status"] == db.ERROR:
        autonomy.check_breaker(mode)
    memory.schedule_update(updated)
    return updated


async def _delivery_loop() -> None:
    for ev in db.waiting_events():  # after a restart: no "seen" again, only typing before the send
        _signals[ev["id"]] = {"seen_at": 0, "typing_at": (ev["send_at"] or 0) - 5, "seen": True}
    while True:
        try:
            now = time.time()
            for ev, action in await asyncio.to_thread(_signals_due, now):
                await asyncio.to_thread(_signal, ev, action)
            for ev in await asyncio.to_thread(db.claim_due_replies, now):
                _signals.pop(ev["id"], None)
                await asyncio.to_thread(deliver, ev)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Delivery loop error")
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    if added := db.backfill_contacts():
        log.info("People: created %d from earlier messages", added)
    jobs.submit(profiles.backfill)
    if stuck := db.release_stuck_sending():
        log.warning("%d replies were interrupted while sending; marked for checking", stuck)
    bus.bind_loop(asyncio.get_running_loop())
    tasks = [asyncio.create_task(_purge_loop()), asyncio.create_task(studio.publish_loop()),
             asyncio.create_task(_delivery_loop())]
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
        thread_id=item.thread_id,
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


def perform(ev: dict, action: str, reply: str = "") -> None:
    """Carry out an action through the event's platform connector. Raises on API errors."""
    connector = connectors.get(ev["platform"])
    if action == "reply":
        connector.reply(ev, reply)
    elif action == "hide":
        connector.hide(ev)
    else:
        raise ValueError(f"Nothing to perform for action {action!r}")


class AlreadySent(RuntimeError):
    pass


def act(ev: dict, action: str, text: str, by: str) -> dict:
    """A person's decision (dashboard or Telegram): perform it, record it, tell the dashboard.

    Raises on API errors, leaving the event unchanged.
    """
    if ev["status"] == db.FOLLOW_UP and action == "reply":
        return _follow_up(ev, text, by)
    taken = ev["status"] == db.WAITING
    if taken and not db.take_waiting(ev["id"]):
        raise AlreadySent("This reply has just been sent.")
    try:
        perform(ev, action, text)
    except Exception:
        if taken:  # nothing went out: keep it for the owner, never auto-send it later
            bus.publish("event", db.update_event(ev["id"], status=db.DRAFT, send_at=None))
        raise
    fields = {"status": db.SENT if action == "reply" else db.HIDDEN, "handled_by": by, "error": None, "send_at": None}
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
        jobs.submit(autonomy.learn_from_edits)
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
    if ev["channel"] == "dm" and ev.get("sender_id") and timing.settings()["combine"]:
        for merged in db.merge_waiting(ev["platform"], ev["sender_id"], ev["id"]):
            _signals.pop(merged["id"], None)
            bus.publish("event", merged)
    if ev["channel"] == "dm" and ev.get("sender_id"):
        contact = db.find_contact(ev["platform"], ev["sender_id"])
        if contact and contact.get("paused_until") and contact["paused_until"] > time.time():
            import datetime

            until = datetime.datetime.fromtimestamp(contact["paused_until"]).strftime("%d %b %H:%M")
            updated = db.update_event(ev["id"], status=db.DRAFT, handled_by="agent",
                                      reason=f"You paused the agent for this person until {until}. Reply yourself from the Inbox.")
            bus.publish("event", updated)
            telegram_bot.notify(updated)
            log.info("Agent paused for sender %s (event %s)", ev["sender_id"], ev["id"])
            return
    if ev["channel"] == "dm" and _DELETE_REQUEST.search(ev.get("text") or ""):
        updated = db.update_event(ev["id"], status=db.ESCALATED, action="escalate", handled_by="agent",
                                  reason="Data deletion request: forget this person on the People page, then confirm.")
        bus.publish("event", updated)
        telegram_bot.notify(updated)
        return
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
    elif decision.action == "reply" and timing.settings()["enabled"]:
        when = timing.plan(ev["text"], decision.reply, decision.emotion, _last_reply_at(ev))
        fields.update(status=db.WAITING, send_at=when["send_at"], follow_up=decision.follow_up)
        _signals[ev["id"]] = {"seen_at": when["seen_at"], "typing_at": when["typing_at"], "seen": False}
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


_DELETE_REQUEST = re.compile(r"\b(delete|erase|remove)\s+(all\s+)?(my|of my)\s+(data|information|info)\b", re.I)


def _last_reply_at(ev: dict) -> float | None:
    """When we last answered this person (for a live back-and-forth, replies come quicker)."""
    if not ev.get("sender_id"):
        return None
    sent = [e["updated_at"] for e in db.thread_events(ev["platform"], ev["sender_id"], 6)
            if e["id"] != ev["id"] and e["status"] in (db.SENT, db.FOLLOW_UP)]
    return max(sent) if sent else None


def assistant_context(ev: dict) -> str:
    """Owner's voice and memory of the person, for the decision prompt. Never fails the reply."""
    parts = []
    contact = db.find_contact(ev["platform"], ev.get("sender_id")) if ev.get("sender_id") else None
    relationship = contact.get("relationship") if contact else None
    for build in (training.context,
                  lambda: voice.context_for(ev["text"] or "", ev["channel"], relationship),
                  lambda: memory.context_for(ev["platform"], ev.get("sender_id"), ev["channel"]),
                  lambda: training.history_for(ev)):
        try:
            parts.append(build())
        except Exception as exc:
            log.error("Building prompt context failed: %s: %s", type(exc).__name__, str(exc)[:200])
    return "".join(parts)


from api import router as api_router  # noqa: E402  (api imports helpers from this module)

app.include_router(api_router)


@app.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
def privacy_page() -> str:
    return legal.privacy_html()


@app.get("/terms", response_class=HTMLResponse, include_in_schema=False)
def terms_page() -> str:
    return legal.terms_html()


@app.get("/data-deletion", response_class=HTMLResponse, include_in_schema=False)
def data_deletion_page(code: str | None = Query(None, max_length=40)) -> str:
    return legal.deletion_html(code)


@app.post("/data-deletion/callback", include_in_schema=False)
async def data_deletion_callback(request: Request):
    from urllib.parse import parse_qs

    body = (await request.body())[:20_000]
    signed = parse_qs(body.decode("utf-8", "replace")).get("signed_request", [""])[0]
    base = settings.public_url or str(request.base_url)
    try:
        return JSONResponse(await asyncio.to_thread(legal.handle_callback, signed, base))
    except legal.SignedRequestError:
        raise HTTPException(status_code=400, detail="Invalid signed_request") from None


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
