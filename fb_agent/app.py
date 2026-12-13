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
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import autonomy
import bus
import critic
import db
import insights
import legal
import jobs
import media
import memory
import proactive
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
        try:
            removed = await asyncio.to_thread(db.purge_older_than, settings.retention_days)
            if removed:
                log.info("Retention: deleted %d events older than %d days", removed, settings.retention_days)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Retention purge failed; will retry")  # one DB error must not kill retention
        await asyncio.sleep(6 * 3600)


async def _loops_loop() -> None:
    """Memory 2.0: hourly, due open loops become owner-approved drafts.

    proactive.draft_due_loops is a no-op while the memory2 flag is off, and
    itself respects pause/sleep hours/rate limits; drafts are never sent.
    """
    while True:
        try:
            created = await asyncio.to_thread(proactive.draft_due_loops)
            if created:
                log.info("Memory 2.0: %d follow-up draft(s) waiting in the Inbox", len(created))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Follow-up loop check failed; will retry")
        await asyncio.sleep(3600)


async def _digest_loop() -> None:
    """Send the daily summary to Telegram once a day at the chosen hour (owner's timezone)."""
    while True:
        try:
            cfg = autonomy.settings()
            now = timing.now_local()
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
        if _paused_contact(ev):
            continue  # held for the owner: no "seen"/"typing..." from the agent either
        if not sig["seen"] and now >= sig["seen_at"]:
            sig["seen"] = True
            due.append((ev, "mark_seen"))
        if now >= sig["typing_at"] and now - sig.get("typed_at", 0) >= timing.TYPING_REFRESH:
            sig["typed_at"] = now
            due.append((ev, "typing_on"))
    return due


def _paused_contact(ev: dict) -> dict | None:
    """The sender's contact if the owner has paused the agent for them (any channel)."""
    if not ev.get("sender_id"):
        return None
    contact = db.find_contact(ev["platform"], ev["sender_id"])
    if contact and contact.get("paused_until") and contact["paused_until"] > time.time():
        return contact
    return None


def _paused_reason(contact: dict) -> str:
    until = timing.format_local(contact["paused_until"])
    return f"You paused the agent for this person until {until}. Reply yourself from the Inbox."


def _always_reply_active(ev: dict, mode: str | None = None) -> bool:
    """Send guarantee for this event: personal DMs in Auto mode always, in
    Review-first only with the Always-reply toggle (comments/business keep
    today's rules). Pause and dry-run still override it."""
    return autonomy.send_guarantee_active(mode or current_mode(),
                                          ev.get("channel") or "",
                                          training.scope())


def _stored_relationship(ev: dict) -> str:
    """Stored relationship/notes/tags for the guarantee playbook, read even
    when memory is switched off (the adult-partner boundary needs it)."""
    if not ev.get("sender_id"):
        return ""
    contact = db.find_contact(ev["platform"], ev["sender_id"])
    if not contact:
        return ""
    return " ".join(x for x in (contact.get("relationship") or "",
                                contact.get("notes") or "",
                                contact.get("tags") or "") if x)


def deliver(ev: dict) -> dict:
    """Send a reply that waited for its natural time (ev is already claimed as sending).

    Mode and per-person pause are rechecked at send time: either may have
    changed while the reply waited, and a held reply becomes a draft instead
    of going out. Calling deliver twice on the same event sends at most once.
    """
    if ev["status"] == db.WAITING:
        claimed = db.claim_event(ev["id"], (db.WAITING,), db.SENDING)
        if claimed is None:
            return db.get_event(ev["id"]) or ev
        ev = claimed
    elif ev["status"] == db.SENDING:
        claimed = db.take_sending(ev["id"], ev.get("updated_at"))
        if claimed is None:
            return db.get_event(ev["id"]) or ev  # another deliver() owns it / already delivered
        ev = claimed
    else:
        return db.get_event(ev["id"]) or ev  # already delivered/handled
    mode = current_mode()
    paused = _paused_contact(ev)
    if (ev["channel"] == "dm" and timing.settings()["combine"]
            and db.has_newer_dm(ev["platform"], ev.get("sender_id"), ev["id"])):
        # They wrote again while this reply waited: sending it now would
        # answer only the older message. The newer decision answers both.
        updated = db.update_event(ev["id"], status=db.MERGED, send_at=None,
                                  reason=f"{ev.get('reason') or ''} Superseded by their newer message.".strip())
    elif paused:
        updated = db.update_event(ev["id"], status=db.DRAFT, send_at=None,
                                  reason=f"{ev.get('reason') or ''} Held: {_paused_reason(paused)}".strip())
    elif mode != "auto" and not _always_reply_active(ev, mode):
        # The owner switched to review or dry run while it waited. Review
        # holds it unless the Always-reply toggle extends the guarantee
        # there; dry-run and pause above always hold.
        updated = db.update_event(ev["id"], status=db.DRAFT if mode == "review" else db.DRY_RUN, send_at=None,
                                  reason=f"{ev.get('reason') or ''} Held: the mode changed before it was sent.".strip())
    else:
        try:
            perform(ev, "reply", ev["reply"] or "")
            updated = db.update_event(ev["id"], status=db.FOLLOW_UP if ev.get("follow_up") else db.SENT,
                                      send_at=None, error=None)
        except connectors.UnsupportedAction as exc:
            updated = db.update_event(ev["id"], status=db.ESCALATED, send_at=None,
                                      reason=f"{ev.get('reason') or ''} {exc}".strip(), error=None)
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
    ticks = 0
    while True:
        try:
            now = time.time()
            ticks += 1
            if ticks % 60 == 0:  # about once a minute: unstick anything interrupted mid-flight
                recovered = await asyncio.to_thread(db.recover_stuck, 900)
                if any(recovered.values()):
                    log.warning("Recovered stuck work: %s", recovered)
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
    # Nothing from a previous process can still be deciding/publishing/running:
    # unstick it all so it reaches the owner instead of being stuck forever.
    recovered = db.recover_stuck(0)
    if any(recovered.values()):
        log.warning("Recovered interrupted work on startup: %s", recovered)
    bus.bind_loop(asyncio.get_running_loop())
    tasks = [asyncio.create_task(_purge_loop()), asyncio.create_task(studio.publish_loop()),
             asyncio.create_task(_delivery_loop()), asyncio.create_task(_loops_loop())]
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
    return hmac.compare_digest(expected.encode(), header.removeprefix("sha256=").encode())


@app.get("/webhook", response_class=PlainTextResponse)
def verify(
    mode: str = Query(alias="hub.mode", default=""),
    token: str = Query(alias="hub.verify_token", default=""),
    challenge: str = Query(alias="hub.challenge", default=""),
) -> str:
    if mode == "subscribe" and hmac.compare_digest(token.encode(), settings.verify_token.encode()):
        return challenge
    raise HTTPException(status_code=403, detail="Verification failed")


MAX_WEBHOOK_BYTES = 1_000_000  # Meta event payloads are a few KB; anything huge is not Meta


def _record_webhook(payload, items: int) -> None:
    """Last-webhook diagnostics for Connection health: when Meta last
    called us, how much parsed, and what a zero-item payload contained
    (object + event kinds only, never message content). Without this a
    dropped first message is indistinguishable from Meta never sending
    it (e.g. the app still being in Development mode)."""
    try:
        kinds = []
        if isinstance(payload, dict):
            for entry in payload.get("entry") or []:
                if isinstance(entry, dict):
                    for key in ("messaging", "standby", "changes"):
                        for ev in entry.get(key) or []:
                            if isinstance(ev, dict):
                                kinds.extend(k for k in ev if k not in ("sender", "recipient", "timestamp"))
        diag = {"at": time.time(), "items": items,
                "object": payload.get("object") if isinstance(payload, dict) else None,
                "kinds": sorted(set(kinds))[:12]}
        db.set_setting("webhook_diag", json.dumps(diag))
        if items == 0:
            log.warning("Webhook payload parsed to zero items: %s", diag)
    except Exception:
        log.exception("Recording webhook diagnostics failed")


@app.post("/webhook")
async def receive(request: Request, background: BackgroundTasks) -> dict:
    # Size cap first, streaming: never read an unbounded body into memory
    # before the signature check.
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
        raise HTTPException(status_code=413, detail="Payload too large")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_WEBHOOK_BYTES:
            raise HTTPException(status_code=413, detail="Payload too large")
        chunks.append(chunk)
    body = b"".join(chunks)
    if not _valid_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=403, detail="Bad signature")

    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        _record_webhook(None, 0)
        return {"status": "ignored"}  # malformed: ack it, Meta retries would not help
    if not isinstance(payload, dict):
        _record_webhook(None, 0)
        return {"status": "ignored"}
    items = []
    for c in connectors.all_connectors():
        try:
            items.extend(c.parse(payload))
        except Exception:
            log.exception("Connector %s could not parse a webhook payload; ignoring it", c.platform)
    _record_webhook(payload, len(items))
    for item in items:
        background.add_task(handle_incoming, item)
    return {"status": "ok" if items else "ignored"}


# One decision at a time per person: without this, a message arriving
# while the previous one is still being decided (the normal case — the
# LLM takes seconds) got a parallel decision, and the first reply
# answered only the older message, ignoring the newest. Striped locks
# bound the memory; a stripe collision only serialises briefly.
_SENDER_STRIPES = [threading.Lock() for _ in range(64)]


def _sender_lock(platform: str, sender_id: str | None) -> threading.Lock:
    return _SENDER_STRIPES[hash((platform, sender_id or "")) % len(_SENDER_STRIPES)]


def handle_incoming(item: Incoming) -> None:
    if getattr(item, "outgoing", False):
        # Owner typed this in Messenger/Page Inbox: record it so history
        # shows the "Me:" turn. The agent's own sends echo too — an
        # identical reply we just sent is that echo, not a manual reply.
        if item.sender_id and not db.recent_sent_reply(
                item.platform, item.sender_id, item.text, time.time() - 600):
            out = db.insert_event(
                platform=item.platform, channel=item.channel, external_id=item.external_id,
                sender_id=item.sender_id, thread_id=item.thread_id, text=None,
                action="reply", reply=item.text, status=db.SENT, handled_by="owner")
            if out:
                bus.publish("event", out)
        return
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
        media_kind=media.primary_kind(item.attachments),
        media_status="skipped" if item.attachments else "none",
    )
    if ev:  # None: a retry of something already stored
        try:
            if item.sender_id:
                db.touch_contact(item.platform, item.sender_id, item.sender_name)
                try:  # first message from someone: learn their name before notifying anyone
                    contact = profiles.ensure(item.platform, item.sender_id)
                    if contact and contact.get("name") and not ev.get("sender_name"):
                        ev = db.get_event(ev["id"]) or ev
                except Exception as exc:
                    log.info("Profile lookup skipped: %s", type(exc).__name__)
            with _sender_lock(item.platform, item.sender_id):
                _process(ev, item.attachments)
        except Exception:
            # Never leave an event 'thinking' forever: Meta retries are deduped
            # by external_id, so a stuck event would never be seen again.
            log.exception("Processing event %s failed", ev["id"])
            updated = db.update_event_if(ev["id"], (db.THINKING,), status=db.ESCALATED, action="escalate",
                                         handled_by="agent",
                                         reason="Something went wrong while the agent was deciding. "
                                                "Please handle this one yourself.")
            if updated:
                bus.publish("event", updated)
                telegram_bot.notify(updated)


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


# Statuses an owner action (reply/hide) can claim an event from. Anything else
# is terminal (or in flight): replying then creates a new outgoing event
# instead of overwriting history, and hiding raises AlreadySent.
_CLAIMABLE = (db.THINKING, db.DRAFT, db.ESCALATED, db.ERROR, db.DRY_RUN, db.WAITING)
_TERMINAL = (db.SENT, db.HIDDEN, db.RESOLVED, db.IGNORED)


def act(ev: dict, action: str, text: str, by: str) -> dict:
    """A person's decision (dashboard or Telegram): perform it, record it, tell the dashboard.

    The event is claimed atomically (status -> 'sending') before the external
    call, so concurrent approvals send at most once; the loser raises
    AlreadySent. Replying to an already-finished event sends a new outgoing
    message and leaves the original row (its history) untouched. Raises on
    API errors, restoring the event for the owner.
    """
    fresh = db.get_event(ev["id"])
    if fresh:
        ev = fresh
    if action == "reply" and not (text or "").strip():
        raise ValueError("Write the reply text first")
    if ev["status"] == db.FOLLOW_UP and action == "reply":
        return _follow_up(ev, text, by)
    if ev["status"] in _TERMINAL and action == "reply":
        return _new_outgoing(ev, text, by)
    # Hiding stays possible after a reply/follow-up (spam noticed late); a
    # second hide, or anything in flight/merged, is AlreadySent.
    claimable = _CLAIMABLE + ((db.FOLLOW_UP, db.SENT, db.RESOLVED, db.IGNORED) if action == "hide" else ())
    if ev["status"] not in claimable:
        raise AlreadySent("This has already been handled, or is being sent right now.")
    claimed = db.claim_event(ev["id"], claimable, db.SENDING, send_at=None)
    if claimed is None:
        raise AlreadySent("This reply has just been sent.")
    _signals.pop(ev["id"], None)
    try:
        perform(claimed, action, text)
    except connectors.UnsupportedAction:
        # Not a send failure: hand it to the owner with the reason visible.
        updated = db.update_event_if(ev["id"], (db.SENDING,), status=db.ESCALATED, send_at=None)
        if updated:
            bus.publish("event", updated)
        raise
    except Exception:
        # Nothing went out: keep it for the owner, never auto-send it later.
        restore = db.DRAFT if ev["status"] == db.WAITING else ev["status"]
        updated = db.update_event_if(ev["id"], (db.SENDING,), status=restore, send_at=None)
        if updated:
            bus.publish("event", updated)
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


def _new_outgoing(ev: dict, text: str, by: str) -> dict:
    """A further message on a finished event: send it as a new outgoing event,
    preserving the original row's reply/status/history."""
    perform(ev, "reply", text)
    out = db.insert_event(
        platform=ev["platform"], channel=ev["channel"], external_id=f"out:{ev['id']}:{time.time_ns()}",
        sender_id=ev["sender_id"], sender_name=ev.get("sender_name"), post_id=ev.get("post_id"),
        thread_id=ev.get("thread_id"), text=None, action="reply", reply=text, status=db.SENT, handled_by=by,
    )
    bus.publish("event", out)
    memory.schedule_update({**ev, "reply": text, "status": db.SENT})
    jobs.submit(voice.maybe_relearn)
    return out


def _follow_up(ev: dict, text: str, by: str) -> dict:
    """The owner's follow-up after the agent's holding reply: a new outgoing message in the thread.

    Claimed atomically from 'follow_up' first, so two concurrent follow-ups
    cannot both send; a later message on the resolved event goes through
    _new_outgoing instead. (Approving a follow_up stays a 409 in the API:
    there is no proposal to approve, the holding reply already went out —
    POST /events/{id}/reply is the working path.)
    """
    claimed = db.claim_event(ev["id"], (db.FOLLOW_UP,), db.SENDING, send_at=None)
    if claimed is None:
        raise AlreadySent("This follow-up has just been sent.")
    try:
        perform(claimed, "reply", text)
    except Exception:
        updated = db.update_event_if(ev["id"], (db.SENDING,), status=db.FOLLOW_UP, send_at=None)
        if updated:
            bus.publish("event", updated)
        raise
    done = db.update_event(ev["id"], status=db.RESOLVED, handled_by=ev["handled_by"])
    bus.publish("event", done)
    out = db.insert_event(
        platform=ev["platform"], channel=ev["channel"], external_id=f"out:{ev['id']}:{time.time_ns()}",
        sender_id=ev["sender_id"], sender_name=ev.get("sender_name"), post_id=ev.get("post_id"),
        thread_id=ev.get("thread_id"), text=None, action="reply", reply=text, status=db.SENT, handled_by=by,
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


def _process(ev: dict, attachments=()) -> None:
    bus.publish("event", ev)
    # Pause applies to comments as well as DMs: a paused person's comment must
    # not be auto-replied to or hidden either.
    if paused := _paused_contact(ev):
        updated = db.update_event_if(ev["id"], (db.THINKING,), status=db.DRAFT, handled_by="agent",
                                     reason=_paused_reason(paused))
        if updated:
            bus.publish("event", updated)
            telegram_bot.notify(updated)
            log.info("Agent paused for sender %s (event %s)", ev["sender_id"], ev["id"])
        return
    if ev["channel"] == "dm" and _DELETE_REQUEST.search(ev.get("text") or ""):
        updated = db.update_event_if(ev["id"], (db.THINKING,), status=db.ESCALATED, action="escalate",
                                     handled_by="agent",
                                     reason="Data deletion request: forget this person on the People page, then confirm.")
        if updated:
            bus.publish("event", updated)
            telegram_bot.notify(updated)
        return
    # Combine quick messages: earlier unsent replies (waiting or still
    # deciding) are dropped and answered together with this one, whose
    # history contains them as unanswered "Them:" lines. After the
    # pause/delete checks, and never for a sticker-only newest message,
    # so a held/ignored newest cannot silently eat the older reply.
    if (ev["channel"] == "dm" and ev.get("sender_id") and timing.settings()["combine"]
            and (ev.get("text") or "").strip() != "[sticker]"):
        for merged in db.merge_waiting(ev["platform"], ev["sender_id"], ev["id"]):
            _signals.pop(merged["id"], None)
            bus.publish("event", merged)
    started = time.monotonic()
    # Hear/see the attachment before deciding (off by default; any failure
    # keeps the placeholder). Paused people were handled above, so their
    # media is never sent to a provider. Bytes are not stored, only the
    # transcript/description text on the event.
    understanding = media.understand(attachments)
    if attachments:
        ev = db.update_event(ev["id"], media_kind=understanding.media_kind,
                             media_text=understanding.media_text,
                             media_status=understanding.media_status) or ev
    context = assistant_context(ev)
    scope = training.scope()
    # Auto mode itself guarantees a sent, relation/mood-based reply to a
    # genuine personal DM (the Always-reply toggle only extends that into
    # Review-first; Dry-run previews it). See autonomy.guarantee_active.
    always_reply = autonomy.guarantee_active(current_mode(), ev["channel"], scope)
    decision = decide(channel=ev["channel"], text=media.prompt_text(ev["text"], understanding),
                      platform=ev["platform"], context=context, scope=scope,
                      image=understanding.image,
                      media_understood=bool(understanding.media_text),
                      always_reply=always_reply,
                      relationship=_stored_relationship(ev))
    mode = current_mode()
    # Recompute at send time: switching Auto -> Review-first (toggle off)
    # or Dry-run while deciding still holds the reply.
    send_guarantee = autonomy.send_guarantee_active(mode, ev["channel"], scope)
    send, note = autonomy.may_send(decision, mode, ev, always_reply=send_guarantee)
    # Recheck the pause immediately before acting: the owner may have paused
    # this person while the LLM was deciding. The proposal is kept as a draft.
    paused = _paused_contact(ev) if decision.action in ("reply", "hide") else None

    # Self-check critic (Phase 3, off by default): only a reply that would
    # auto-send is checked, so escalations and owner-reviewed drafts are
    # never delayed. A revision replaces the reply (original kept in
    # `draft`); an escalate verdict feeds back into may_send and forces
    # owner review with the draft attached, whatever the trust rule says.
    critic_result = None
    if send and decision.action == "reply" and not paused:
        critic_result = critic.review_event(ev, decision, scope, always_reply=always_reply)
        if critic_result is not None:
            if critic_result.verdict == "revised":
                decision = decision.model_copy(update={"reply": critic_result.reply})
            elif critic_result.verdict == "escalate":
                send, note = autonomy.may_send(decision, mode, ev, critic_verdict="escalate",
                                               always_reply=send_guarantee)
                note = None  # the critic note below says why, with flag codes
            paused = _paused_contact(ev)  # the critic may have taken a while

    latency_ms = int((time.monotonic() - started) * 1000)
    reason = decision.reason
    if critic_result is not None and critic_result.note:
        reason = f"{reason} {critic_result.note}".strip()
    fields = {
        "action": decision.action,
        "reply": decision.reply,
        "reason": reason,
        "topic": decision.topic,
        "confidence": decision.confidence,
        "emotion": decision.emotion,
        "latency_ms": latency_ms,
        "handled_by": "agent",
        "error": None,
    }
    if critic_result is not None:
        fields["critic_verdict"] = critic_result.verdict
        fields["critic_flags"] = json.dumps(critic_result.flag_codes)
        if critic_result.verdict == "revised":
            fields["draft"] = critic_result.original
    if decision.action == "ignore":
        fields["status"] = db.IGNORED
    elif decision.action == "escalate":
        fields["status"] = db.ESCALATED
    elif paused:
        fields["status"] = db.DRAFT
        fields["reason"] = f"{reason} Held: {_paused_reason(paused)}".strip()
    elif mode == "dry_run":
        fields["status"] = db.DRY_RUN
    elif not send:
        fields["status"] = db.DRAFT
        if note:
            fields["reason"] = f"{reason} {note}".strip()
    elif decision.action == "reply" and timing.settings()["enabled"]:
        # Decision time already spent counts against the 30 s wait cap.
        elapsed = max(time.time() - ev["created_at"], latency_ms / 1000) if ev.get("created_at") else latency_ms / 1000
        when = timing.plan(ev["text"], decision.reply, decision.emotion, _last_reply_at(ev),
                           elapsed_seconds=elapsed)
        fields.update(status=db.WAITING, send_at=when["send_at"], follow_up=decision.follow_up)
        updated = db.update_event_if(ev["id"], (db.THINKING,), **fields)
        if updated is None:
            return  # claimed/handled meanwhile (owner replied, or recovery ran)
        _signals[ev["id"]] = {"seen_at": when["seen_at"], "typing_at": when["typing_at"], "seen": False}
        _finish_process(updated, decision, mode, latency_ms)
        return
    else:
        # Claim before the external call: if the owner (or recovery) already
        # took this event, do not perform the action as well.
        claimed = db.claim_event(ev["id"], (db.THINKING,), db.SENDING, **fields)
        if claimed is None:
            log.info("Event %s was handled while deciding; not acting", ev["id"])
            return
        # One last pause check after claiming, before perform().
        if paused := _paused_contact(ev):
            updated = db.update_event(ev["id"], status=db.DRAFT, send_at=None,
                                      reason=f"{reason} Held: {_paused_reason(paused)}".strip())
            _finish_process(updated, decision, mode, latency_ms)
            return
        try:
            perform(claimed, decision.action, decision.reply)
            fields["status"] = db.HIDDEN if decision.action == "hide" else (
                db.FOLLOW_UP if decision.follow_up else db.SENT)
        except connectors.UnsupportedAction as exc:
            # e.g. hiding an Instagram comment: escalate, never an error, and
            # never counted by the circuit breaker.
            fields.update(status=db.ESCALATED, action="escalate", error=None,
                          reason=f"{reason} {exc}".strip())
        except Exception as exc:
            fields["status"] = db.ERROR
            fields["error"] = graph_error_text(exc)
            log.error("Action %s failed for event %s: %s", decision.action, ev["id"], fields["error"])
        updated = db.update_event(ev["id"], **fields)
        _finish_process(updated, decision, mode, latency_ms)
        return

    updated = db.update_event_if(ev["id"], (db.THINKING,), **fields)
    if updated is None:
        return
    _finish_process(updated, decision, mode, latency_ms)


def _finish_process(updated: dict, decision, mode: str, latency_ms: int) -> None:
    log.info("%s/%s event=%s action=%s status=%s %dms", updated["platform"], updated["channel"], updated["id"],
             decision.action, updated["status"], latency_ms)
    bus.publish("event", updated)
    telegram_bot.notify(updated)
    if updated["status"] == db.ERROR:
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
                  lambda: memory.context_for(ev["platform"], ev.get("sender_id"), ev["channel"],
                                             incoming_text=ev.get("media_text") or ev.get("text") or ""),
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
