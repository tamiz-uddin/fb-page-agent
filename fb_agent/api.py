"""Dashboard API. Every route except /api/login requires a signed-in session.

The session cookie is SameSite=Strict and state-changing routes take JSON
bodies only, which together block cross-site request forgery.
"""
import asyncio
import json
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

import ai_provider
import auth
import bus
import db
import fb_client
import importer
import planner
import proactive
import autonomy
import insights
import media
import legal
import memory
import page_control
import profiles
import security
import studio
import telegram_bot
import timing
import training
import voice
from agent import decide
from config import settings

router = APIRouter(prefix="/api")
User = Depends(auth.require_user)


class LoginBody(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)
    code: str | None = Field(default=None, max_length=20)  # authenticator or recovery code


@router.post("/login")
def login(body: LoginBody, request: Request) -> dict:
    ip = auth.client_ip(request)
    if auth.too_many_failures(ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in 15 minutes.")
    user_ok = auth.constant_time_equals(body.username, settings.admin_username)
    pw_ok = auth.verify_password(body.password, settings.admin_password_hash)
    if not (user_ok and pw_ok):
        auth.record_failure(ip)
        raise HTTPException(status_code=401, detail="Wrong username or password")
    if security.enabled():
        if not body.code:
            # Password was right; ask for the second step. Not counted as a failure.
            raise HTTPException(status_code=401, detail="two_factor_required")
        if not security.verify(body.code):
            auth.record_failure(ip)  # wrong codes count towards the same lockout
            raise HTTPException(status_code=401, detail="Wrong or already used code")
    auth.clear_failures(ip)
    request.session.clear()
    request.session["user"] = settings.admin_username
    return {"user": settings.admin_username}


@router.post("/logout")
def logout(request: Request) -> dict:
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(user: str = User) -> dict:
    return {"user": user}


class CodeBody(BaseModel):
    code: str = Field(min_length=6, max_length=20)


def _require_code(request: Request, code: str) -> None:
    """Sensitive security changes need a current code; wrong ones count towards the lockout."""
    ip = auth.client_ip(request)
    if auth.too_many_failures(ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in 15 minutes.")
    if not security.verify(code):
        auth.record_failure(ip)
        raise HTTPException(status_code=400, detail="Wrong or already used code")


@router.get("/security")
def security_status(_: str = User) -> dict:
    return {"two_factor": security.enabled(), "recovery_codes_left": security.recovery_codes_left()}


@router.post("/security/2fa/setup")
def two_factor_setup(user: str = User) -> dict:
    if security.enabled():
        raise HTTPException(status_code=409, detail="Two-step sign-in is already on")
    return security.begin_setup(user)


@router.post("/security/2fa/enable")
def two_factor_enable(body: CodeBody, request: Request, _: str = User) -> dict:
    ip = auth.client_ip(request)
    if auth.too_many_failures(ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in 15 minutes.")
    codes = security.confirm_setup(body.code)
    if codes is None:
        auth.record_failure(ip)
        raise HTTPException(status_code=400, detail="That code did not match. Check the time on your phone and try again.")
    return {"recovery_codes": codes}


@router.post("/security/2fa/disable")
def two_factor_disable(body: CodeBody, request: Request, _: str = User) -> dict:
    _require_code(request, body.code)
    security.disable()
    return {"two_factor": False}


@router.post("/security/recovery-codes")
def recovery_codes(body: CodeBody, request: Request, _: str = User) -> dict:
    _require_code(request, body.code)
    return {"recovery_codes": security.regenerate_recovery_codes()}


@router.get("/events")
def list_events(
    status: str | None = None,
    channel: Literal["dm", "comment"] | None = None,
    platform: str | None = Query(default=None, max_length=20),
    q: str | None = Query(default=None, max_length=200),
    sender_id: str | None = None,
    before_id: int | None = None,
    limit: int = 50,
    _: str = User,
) -> list[dict]:
    statuses = [s for s in (status or "").split(",") if s] or None
    return db.list_events(statuses, channel, platform, q, sender_id, before_id, limit)


@router.get("/threads")
def list_threads(
    q: str | None = Query(default=None, max_length=200),
    needs: bool = False,
    platform: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=100, ge=1, le=300),
    _: str = User,
) -> list[dict]:
    """Conversations, one per person, newest activity first."""
    return db.list_threads(q, needs, platform, limit)


@router.get("/threads/{platform}/{sender_id}")
def get_thread(platform: str, sender_id: str, limit: int = Query(default=200, ge=1, le=500), _: str = User) -> dict:
    items = db.thread_events(platform, sender_id, limit)
    if not items:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"platform": platform, "sender_id": sender_id, "contact": db.find_contact(platform, sender_id),
            "events": items}


def _event_or_404(event_id: int) -> dict:
    ev = db.get_event(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")
    return ev


@router.get("/events/{event_id}")
def get_event(event_id: int, _: str = User) -> dict:
    ev = _event_or_404(event_id)
    history = (
        db.list_events(sender_id=ev["sender_id"], platform=ev["platform"], limit=20) if ev["sender_id"] else []
    )
    contact = db.find_contact(ev["platform"], ev["sender_id"]) if ev["sender_id"] else None
    return {"event": ev, "history": [h for h in history if h["id"] != event_id], "contact": contact}


class SendBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def _act(ev: dict, action: str, text: str, user: str) -> dict:
    from app import AlreadySent, act, graph_error_text
    from connectors import UnsupportedAction

    if ev["status"] in (db.SENDING, db.MERGED):
        raise HTTPException(status_code=409, detail="This reply is being sent, or was answered together with a later message")
    try:
        return await run_in_threadpool(act, ev, action, text, user)
    except AlreadySent as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except UnsupportedAction as exc:
        # e.g. hiding an Instagram comment: a clear 400, not a misleading 502.
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception as exc:
        platform = (ev.get("platform") or "facebook").capitalize()
        raise HTTPException(status_code=502, detail=f"{platform} rejected it: {graph_error_text(exc)}")


@router.post("/events/{event_id}/approve")
async def approve(event_id: int, user: str = User) -> dict:
    """Carry out the agent's own proposal (draft, dry-run or failed attempt)."""
    ev = _event_or_404(event_id)
    if ev["action"] not in ("reply", "hide"):
        raise HTTPException(status_code=400, detail="The agent proposed nothing to approve")
    if ev["status"] == db.FOLLOW_UP:
        # The holding reply already went out; there is nothing to approve.
        # The working path is POST /events/{id}/reply with the follow-up text.
        raise HTTPException(status_code=409,
                            detail="The holding reply was already sent. Write your follow-up and send it as a reply.")
    if ev["status"] in (db.SENT, db.HIDDEN, db.RESOLVED, db.IGNORED, db.MERGED, db.SENDING, db.THINKING):
        raise HTTPException(status_code=409, detail="Already done")
    return await _act(ev, ev["action"], ev["reply"] or "", user)


@router.post("/events/{event_id}/reply")
async def reply(event_id: int, body: SendBody, user: str = User) -> dict:
    """Send a reply written (or edited) by the admin.

    On a finished event (sent/resolved/follow_up/...) this sends a new
    outgoing message; the original row and its history are preserved.
    """
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="Write the reply text first")
    return await _act(_event_or_404(event_id), "reply", body.text.strip(), user)


@router.post("/events/{event_id}/hold")
def hold(event_id: int, user: str = User) -> dict:
    """Stop a waiting reply from going out: it becomes a draft for the owner."""
    ev = _event_or_404(event_id)
    if ev["status"] != db.WAITING or not db.take_waiting(event_id):
        raise HTTPException(status_code=409, detail="This reply is no longer waiting")
    updated = db.update_event(event_id, status=db.DRAFT, send_at=None)
    bus.publish("event", updated)
    return updated


@router.post("/events/{event_id}/hide")
async def hide(event_id: int, user: str = User) -> dict:
    ev = _event_or_404(event_id)
    if ev["channel"] != "comment":
        raise HTTPException(status_code=400, detail="Only comments can be hidden")
    if ev["platform"] == "instagram":
        raise HTTPException(status_code=400,
                            detail="Instagram comments cannot be hidden through the API; hide it in the Instagram app.")
    return await _act(ev, "hide", "", user)


@router.post("/events/{event_id}/resolve")
def resolve(event_id: int, user: str = User) -> dict:
    ev = _event_or_404(event_id)
    if ev["status"] in (db.SENDING, db.MERGED, db.THINKING):
        raise HTTPException(status_code=409, detail="This is being handled right now")
    updated = db.update_event_if(event_id, (ev["status"],), status=db.RESOLVED, handled_by=user, send_at=None)
    if updated is None:
        raise HTTPException(status_code=409, detail="This changed just now; refresh and try again")
    bus.publish("event", updated)
    return updated


@router.get("/stats")
def stats(_: str = User) -> dict:
    return db.stats()


@router.get("/followups")
def get_followups(_: str = User) -> list[dict]:
    """Holding replies the agent sent where you still have to act ("I'll confirm and get back")."""
    out = []
    for e in db.list_events([db.FOLLOW_UP], limit=100):
        contact = db.find_contact(e["platform"], e["sender_id"]) if e.get("sender_id") else None
        out.append({**e, "contact": contact})
    return out


@router.get("/proactive")
def get_proactive(refresh: bool = False, _: str = User) -> dict:
    """Message ideas from memory (birthdays, promises, silence) — cached, drafts only."""
    from agent import LLMError

    try:
        return proactive.suggest(refresh=refresh)
    except LLMError as exc:
        raise _llm_failure(exc)


class ProactiveBody(BaseModel):
    contact_id: int
    fact_id: int | None = None  # set when dismissing a due-loop suggestion: closes the loop


@router.post("/proactive/dismiss")
def dismiss_proactive(body: ProactiveBody, _: str = User) -> dict:
    return proactive.dismiss(body.contact_id, body.fact_id)


class ProactiveAcceptBody(BaseModel):
    contact_id: int
    text: str = Field(min_length=1, max_length=2000)


@router.post("/proactive/accept")
def accept_proactive(body: ProactiveAcceptBody, user: str = User) -> dict:
    """Create the suggested message as a draft in the Inbox; the owner approves and sends it."""
    try:
        ev = proactive.accept(body.contact_id, body.text, user)
    except ValueError as exc:
        code = 404 if str(exc) == "Person not found" else 400
        raise HTTPException(status_code=code, detail=str(exc)) from None
    if not ev:
        raise HTTPException(status_code=500, detail="Could not create the draft")
    return {"event": ev}


@router.get("/shadow")
def get_shadow(_: str = User) -> dict:
    """Dry-run proposals and corrections: what the agent would say vs what you actually sent."""
    proposed = db.list_events([db.DRY_RUN], limit=50)
    corrected = db.edited_events(100)
    return {"proposed": proposed, "corrected": corrected}


@router.get("/shadow/export")
def export_shadow(_: str = User) -> dict:
    """Candidate eval scenarios from shadow edit pairs (roadmap 3.4):
    owner-edited drafts and critic revisions, draft = bad example, sent =
    target. Review and edit before adding lines to evals/scenarios.jsonl;
    nothing is added automatically."""
    from evals import shadow as shadow_evals

    def history_for(ev: dict) -> list[tuple[str, str]]:
        if ev.get("channel") != "dm" or not ev.get("sender_id"):
            return []
        turns = []
        for past in db.thread_events(ev["platform"], ev["sender_id"], 25):
            if past["id"] >= ev["id"] or past.get("channel") != "dm":
                continue
            said = (past.get("media_text") or past.get("text") or "").strip()
            if said and not said.startswith("proactive:"):
                turns.append(("them", said))
            if past.get("reply") and past.get("status") in (db.SENT, db.FOLLOW_UP) \
                    and past.get("handled_by") and past.get("action") in (None, "reply"):
                turns.append(("me", past["reply"]))
        return turns

    pairs = [(ev, history_for(ev), "owner-edited") for ev in db.edited_events(100)]
    pairs += [(ev, history_for(ev), "critic-revised") for ev in db.critic_revised_events(100)]
    scenarios = shadow_evals.scenarios_from_pairs(pairs, scope=training.scope())
    return {"scenarios": scenarios,
            "note": "Review each candidate (checks/tags especially) before adding it to "
                    "fb_agent/evals/scenarios.jsonl. example_bad is the draft that was wrong; "
                    "example_good is what was sent."}


@router.get("/stream")
async def stream(request: Request, _: str = User):
    queue = bus.subscribe()

    async def events():
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=20)
                    yield f"data: {message}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"  # keeps proxies from closing the connection
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class SettingsBody(BaseModel):
    mode: Literal["auto", "review", "dry_run"]


@router.get("/settings")
def get_settings(_: str = User) -> dict:
    from app import current_mode

    return {
        "mode": current_mode(),
        "llm_provider": ai_provider.current().provider,
        "llm_model": ai_provider.current().model,
        "retention_days": settings.retention_days,
        "page_id": settings.page_id,
    }


@router.put("/settings")
def put_settings(body: SettingsBody, user: str = User) -> dict:
    db.set_setting("mode", body.mode)
    bus.publish("settings", {"mode": body.mode, "by": user})
    return get_settings(user)


class KnowledgeBody(BaseModel):
    content: str = Field(max_length=100_000)


@router.get("/knowledge")
def get_knowledge(_: str = User) -> dict:
    path = Path(settings.knowledge_file)
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    return {"content": content, "updated_at": path.stat().st_mtime if path.exists() else None}


@router.put("/knowledge")
def put_knowledge(body: KnowledgeBody, _: str = User) -> dict:
    path = Path(settings.knowledge_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body.content, encoding="utf-8")
    tmp.replace(path)
    return {"content": body.content, "updated_at": path.stat().st_mtime}


@router.get("/pretraining")
def get_pretraining(_: str = User) -> dict:
    """The built-in pretraining pack (pretraining.md), editable like knowledge."""
    path = Path(settings.pretraining_file)
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    return {"content": content, "updated_at": path.stat().st_mtime if path.exists() else None}


@router.put("/pretraining")
def put_pretraining(body: KnowledgeBody, _: str = User) -> dict:
    path = Path(settings.pretraining_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body.content, encoding="utf-8")
    tmp.replace(path)
    return {"content": body.content, "updated_at": path.stat().st_mtime}


async def _page(fn, *args):
    from fb_client import GraphError

    try:
        return await run_in_threadpool(fn, *args)
    except page_control.ControlError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except GraphError as exc:
        raise HTTPException(status_code=502, detail=f"Facebook: {exc}") from None


class ProfileBody(BaseModel):
    about: str | None = Field(None, max_length=100)
    description: str | None = Field(None, max_length=5000)
    phone: str | None = Field(None, max_length=40)
    website: str | None = Field(None, max_length=500)
    emails: list[str] | None = Field(None, max_length=5)
    hours: dict[str, str] | None = None


class TextBody(BaseModel):
    message: str = Field(min_length=1, max_length=8000)


class HiddenBody(BaseModel):
    hidden: bool


@router.get("/page/profile")
async def page_profile(_: str = User) -> dict:
    return await _page(page_control.profile)


@router.patch("/page/profile")
async def page_profile_update(body: ProfileBody, _: str = User) -> dict:
    return await _page(page_control.update_profile, body.model_dump(exclude_none=True))


@router.get("/page/posts")
async def page_posts(after: str | None = Query(None, max_length=200), _: str = User) -> dict:
    return await _page(page_control.posts, after)


@router.get("/page/scheduled")
async def page_scheduled(_: str = User) -> list:
    return await _page(page_control.scheduled_posts)


@router.patch("/page/posts/{post_id}")
async def page_post_edit(post_id: str, body: TextBody, _: str = User) -> dict:
    return await _page(page_control.edit_post, post_id, body.message)


@router.delete("/page/posts/{post_id}")
async def page_post_delete(post_id: str, _: str = User) -> dict:
    await _page(page_control.delete_post, post_id)
    return {"ok": True}


@router.get("/page/posts/{post_id}/insights")
async def page_post_insights(post_id: str, _: str = User) -> dict:
    return await _page(page_control.post_insights, post_id)


@router.get("/page/posts/{post_id}/comments")
async def page_comments(post_id: str, after: str | None = Query(None, max_length=200), _: str = User) -> dict:
    return await _page(page_control.comments, post_id, after)


@router.post("/page/comments/{comment_id}/reply")
async def page_comment_reply(comment_id: str, body: TextBody, _: str = User) -> dict:
    return await _page(page_control.reply_comment, comment_id, body.message)


@router.post("/page/comments/{comment_id}/hidden")
async def page_comment_hide(comment_id: str, body: HiddenBody, _: str = User) -> dict:
    await _page(page_control.hide_comment, comment_id, body.hidden)
    return {"ok": True, "hidden": body.hidden}


@router.delete("/page/comments/{comment_id}")
async def page_comment_delete(comment_id: str, _: str = User) -> dict:
    await _page(page_control.delete_comment, comment_id)
    return {"ok": True}


@router.get("/page/insights")
async def page_insights(days: int = Query(28, ge=7, le=90), _: str = User) -> dict:
    return await _page(page_control.insights, days)


@router.get("/page/image")
def page_image(url: str = Query(max_length=2000), _: str = User):
    from fastapi.responses import Response

    result = profiles.fetch_image(url)
    if not result:
        raise HTTPException(status_code=404, detail="No picture")
    content, ctype = result
    return Response(content, media_type=ctype, headers={"Cache-Control": "private, max-age=3600"})


class LegalBody(BaseModel):
    operator_name: str | None = Field(None, max_length=200)
    contact_email: str | None = Field(None, max_length=200, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")
    country: str | None = Field(None, max_length=100)


@router.get("/legal")
def legal_get(_: str = User) -> dict:
    return legal.details() | {"ready": legal.ready()}


@router.put("/legal")
def legal_put(body: LegalBody, _: str = User) -> dict:
    legal.save(body.model_dump(exclude_none=True))
    return legal.details() | {"ready": legal.ready()}


class TimingBody(BaseModel):
    enabled: bool | None = None
    min_seconds: int | None = Field(None, ge=0, le=30)  # auto-reply wait is capped at 30 s
    max_seconds: int | None = Field(None, ge=5, le=30)
    typing_cps: float | None = Field(None, ge=1, le=20)
    busy_chance: float | None = Field(None, ge=0, le=1)
    combine: bool | None = None
    sleep_enabled: bool | None = None
    sleep_start: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")
    sleep_end: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")


@router.get("/timing")
def timing_get(_: str = User) -> dict:
    return timing.settings()


@router.put("/timing")
def timing_put(body: TimingBody, _: str = User) -> dict:
    try:
        return timing.save(body.model_dump(exclude_none=True))
    except ValueError:
        raise HTTPException(status_code=400, detail="Use 24-hour times like 01:00") from None
    # Note: sleep hours are in AGENT_TIMEZONE (default Asia/Dhaka); see timing.py.


class AIBody(BaseModel):
    provider: Literal["mistral", "anthropic", "openai"]
    model: str = Field("", max_length=200)
    base_url: str | None = Field(None, max_length=500)
    json_mode: bool = True
    api_key: str | None = Field(None, max_length=500)  # write-only; empty keeps the saved key


def _ai_draft(body: AIBody) -> "ai_provider.LLMConfig":
    try:
        return ai_provider.draft(body.provider, body.model, body.base_url, body.json_mode, body.api_key)
    except ai_provider.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/ai")
def ai_get(_: str = User) -> dict:
    return ai_provider.public()


@router.put("/ai")
def ai_put(body: AIBody, user: str = User) -> dict:
    cfg = _ai_draft(body)
    try:
        out = ai_provider.save(cfg, new_key=bool((body.api_key or "").strip()))
    except ai_provider.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _health_cache["data"] = None
    bus.publish("settings", {"ai": f"{out['provider']} · {out['model']}", "by": user})
    return out


@router.post("/ai/models")
async def ai_models(body: AIBody, _: str = User) -> dict:
    cfg = _ai_draft(body)
    try:
        return {"models": await run_in_threadpool(ai_provider.list_models, cfg)}
    except ai_provider.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/ai/test")
async def ai_test(body: AIBody, _: str = User) -> dict:
    cfg = _ai_draft(body)
    try:
        return await run_in_threadpool(ai_provider.test, cfg)
    except ai_provider.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.delete("/ai/key/{provider}")
def ai_forget_key(provider: Literal["mistral", "anthropic", "openai"], _: str = User) -> dict:
    _health_cache["data"] = None
    return ai_provider.forget_key(provider)


@router.post("/ai/reset")
def ai_reset(_: str = User) -> dict:
    _health_cache["data"] = None
    return ai_provider.reset_to_env()


class MediaBody(BaseModel):
    voice_enabled: bool | None = None
    image_enabled: bool | None = None
    transcribe_base_url: str | None = Field(None, max_length=500)
    transcribe_model: str | None = Field(None, max_length=200)
    transcribe_api_key: str | None = Field(None, max_length=500)


@router.get("/media")
def media_get(_: str = User) -> dict:
    return media.public()


@router.put("/media")
def media_put(body: MediaBody, user: str = User) -> dict:
    try:
        out = media.save(body.model_dump(exclude_none=True))
    except ai_provider.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    bus.publish("settings", {"media": "voice/image understanding updated", "by": user})
    return out


@router.delete("/media/key")
def media_forget_key(_: str = User) -> dict:
    return media.forget_key()


@router.post("/media/preset/mistral")
def media_mistral_preset(_: str = User) -> dict:
    """One click: Voxtral transcription (saved Mistral key) + Mistral vision."""
    try:
        return media.use_mistral_preset()
    except ai_provider.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/media/test/{kind}")
async def media_test(kind: Literal["vision", "transcription"], _: str = User) -> dict:
    fn = media.test_vision if kind == "vision" else media.test_transcription
    return await run_in_threadpool(fn)


def _telegram_or_400() -> None:
    if not telegram_bot.enabled():
        raise HTTPException(status_code=400, detail="Set TELEGRAM_BOT_TOKEN in .env and restart first")


@router.get("/telegram")
def telegram_status(_: str = User) -> dict:
    return telegram_bot.status()


@router.post("/telegram/pair")
def telegram_pair(_: str = User) -> dict:
    _telegram_or_400()
    try:
        return telegram_bot.start_pairing()
    except telegram_bot.TelegramError as exc:
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}")


@router.post("/telegram/test")
def telegram_test(_: str = User) -> dict:
    _telegram_or_400()
    try:
        telegram_bot.send("Test from your dashboard. Notifications are working.")
    except telegram_bot.TelegramError as exc:
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}")
    return {"ok": True}


@router.delete("/telegram")
def telegram_disconnect(_: str = User) -> dict:
    telegram_bot.disconnect()
    return telegram_bot.status()


def _llm_failure(exc: Exception) -> HTTPException:
    return HTTPException(status_code=502, detail=f"The AI model could not do it: {exc}")


@router.get("/voice")
def get_voice(_: str = User) -> dict:
    return voice.status()


class VoiceBody(BaseModel):
    enabled: bool | None = None
    profile: str | None = Field(default=None, max_length=4000)


@router.put("/voice")
def put_voice(body: VoiceBody, _: str = User) -> dict:
    if body.enabled is not None:
        db.set_setting("voice_enabled", "true" if body.enabled else "false")
    if body.profile is not None:
        db.set_setting("voice_profile", body.profile.strip())
    return voice.status()


@router.post("/voice/learn")
def learn_voice(_: str = User) -> dict:
    from agent import LLMError

    try:
        return voice.learn()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LLMError as exc:
        raise _llm_failure(exc)


@router.get("/voice/examples")
def voice_examples(limit: int = Query(default=30, ge=1, le=200), _: str = User) -> list[dict]:
    return [{k: e.get(k) for k in ("id", "created_at", "channel", "platform", "text", "reply", "draft", "handled_by")}
            | {"source": e["source"]} for e in voice.examples(limit)]


class VoiceExampleBody(BaseModel):
    incoming: str = Field(min_length=1, max_length=2000)
    reply: str = Field(min_length=1, max_length=2000)
    draft: str | None = Field(default=None, max_length=2000)
    channel: Literal["dm", "comment"] = "dm"


@router.post("/voice/examples")
def add_voice_example(body: VoiceExampleBody, _: str = User) -> dict:
    return db.add_voice_example(body.incoming, body.reply, body.draft, channel=body.channel)


class ImportBody(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    channel: Literal["dm", "comment"] = "dm"


@router.post("/voice/examples/import")
def import_voice_examples(body: ImportBody, _: str = User) -> dict:
    return importer.import_text(body.text, channel=body.channel)


@router.delete("/voice/examples/{example_id}")
def remove_voice_example(example_id: int, _: str = User) -> dict:
    """Delete an imported example. Live replies stay: they are activity, not training data."""
    if not db.delete_voice_example(example_id):
        raise HTTPException(status_code=404, detail="Not an imported example")
    return {"ok": True}


@router.get("/training")
def get_training(_: str = User) -> dict:
    return training.status()


class TrainingBody(BaseModel):
    scope: Literal["personal", "conversation", "business"] | None = None
    persona: str | None = Field(default=None, max_length=3000)
    rules: list[str] | None = Field(default=None, max_length=50)


@router.put("/training")
def put_training(body: TrainingBody, _: str = User) -> dict:
    return training.save(body.model_dump(exclude_none=True))


@router.get("/plans")
def get_plans(_: str = User) -> list[dict]:
    return [p for p in (planner.plan_with_steps(pl["id"]) for pl in db.list_plans()) if p]


class PlanBody(BaseModel):
    goal: str = Field(min_length=3, max_length=2000)


@router.post("/plans")
def create_plan(body: PlanBody, user: str = User) -> dict:
    """The LLM drafts the steps for the goal; the owner runs each one manually."""
    from agent import LLMError

    try:
        return planner.create(body.goal, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LLMError as exc:
        raise _llm_failure(exc)


class StepRunBody(BaseModel):
    text: str | None = Field(default=None, max_length=2000)  # edited reply/post text; null keeps the step's draft


def _plan_step_or_404(plan_id: int, step_id: int) -> tuple[dict, dict]:
    plan = db.get_plan(plan_id)
    step = db.get_plan_step(step_id)
    if not plan or not step or step["plan_id"] != plan_id:
        raise HTTPException(status_code=404, detail="Step not found")
    return plan, step


@router.post("/plans/{plan_id}/steps/{step_id}/run")
async def run_plan_step(plan_id: int, step_id: int, body: StepRunBody | None = None, user: str = User) -> dict:
    from app import AlreadySent, act, graph_error_text
    from connectors import UnsupportedAction

    plan, step = _plan_step_or_404(plan_id, step_id)
    if plan["status"] == "cancelled":
        raise HTTPException(status_code=409, detail="This plan is cancelled")
    text = (body.text.strip() if body and body.text else step["text"] or "")
    # Claim the step atomically: concurrent runs execute it at most once.
    if db.update_plan_step_if(step_id, ("pending", "failed", "skipped"), status="running", error=None) is None:
        raise HTTPException(status_code=409, detail="This step already ran")
    try:
        if step["kind"] == "post":
            if not text:
                raise HTTPException(status_code=400, detail="Write the post text first")
            post = db.create_post(brief=plan["goal"][:200], text=text, status=db.POST_DRAFT, created_by=user)
            result = json.dumps({"post_id": post["id"]})
        else:
            ev = db.get_event(step["event_id"]) if step["event_id"] else None
            if not ev:
                raise HTTPException(status_code=400, detail="The event this step targets no longer exists")
            if step["kind"] == "resolve":
                if ev["status"] in (db.SENDING, db.MERGED, db.THINKING):
                    raise HTTPException(status_code=409, detail="This event is being handled right now")
                updated = db.update_event_if(ev["id"], (ev["status"],), status=db.RESOLVED,
                                             handled_by=user, send_at=None)
                if updated is None:
                    raise HTTPException(status_code=409, detail="This event changed just now")
                bus.publish("event", updated)
                result = json.dumps({"event_id": ev["id"]})
            else:
                # Recheck the event is still open: a stale step must not
                # re-reply to (or re-hide) an event handled since planning.
                # follow_up is open for a reply (the owner's follow-up).
                open_statuses = (*db.NEEDS_ATTENTION, db.WAITING, db.DRY_RUN)
                if ev["status"] not in open_statuses:
                    raise HTTPException(status_code=409,
                                        detail="This event has already been handled since the plan was made")
                if step["kind"] == "hide" and ev["channel"] != "comment":
                    raise HTTPException(status_code=400, detail="Only comments can be hidden")
                if step["kind"] == "hide" and ev["platform"] == "instagram":
                    raise HTTPException(status_code=400,
                                        detail="Instagram comments cannot be hidden through the API; "
                                               "hide it in the Instagram app.")
                if step["kind"] == "reply" and not text:
                    raise HTTPException(status_code=400, detail="Write the reply text first, or edit the step's draft")
                updated = await run_in_threadpool(act, ev, step["kind"], text, user)
                result = json.dumps({"event_id": updated["id"], "status": updated["status"]})
    except HTTPException as exc:
        db.update_plan_step(step_id, status="failed", error=str(exc.detail)[:300])
        raise
    except AlreadySent as exc:
        db.update_plan_step(step_id, status="failed", error=str(exc))
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except UnsupportedAction as exc:
        db.update_plan_step(step_id, status="failed", error=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception as exc:
        db.update_plan_step(step_id, status="failed", error=graph_error_text(exc))
        raise HTTPException(status_code=502, detail=f"Rejected: {graph_error_text(exc)}") from None
    db.update_plan_step(step_id, status="done", result=result)
    plan = planner.refresh_plan_status(plan_id)
    bus.publish("plan", plan)
    return {"plan": plan, "step": db.get_plan_step(step_id)}


@router.post("/plans/{plan_id}/steps/{step_id}/skip")
def skip_plan_step(plan_id: int, step_id: int, _: str = User) -> dict:
    _plan_step_or_404(plan_id, step_id)
    if db.update_plan_step_if(step_id, ("pending", "failed"), status="skipped") is None:
        raise HTTPException(status_code=409, detail="This step already ran")
    plan = planner.refresh_plan_status(plan_id)
    bus.publish("plan", plan)
    return {"plan": plan, "step": db.get_plan_step(step_id)}


@router.post("/plans/{plan_id}/cancel")
def cancel_plan(plan_id: int, _: str = User) -> dict:
    if not db.get_plan(plan_id):
        raise HTTPException(status_code=404, detail="Plan not found")
    plan = db.update_plan(plan_id, status="cancelled")
    bus.publish("plan", plan)
    return {"plan": plan}


@router.delete("/plans/{plan_id}")
def remove_plan(plan_id: int, _: str = User) -> dict:
    if not db.delete_plan(plan_id):
        raise HTTPException(status_code=404, detail="Plan not found")
    return {"ok": True}


@router.get("/people")
def list_people(q: str | None = Query(default=None, max_length=200), tag: str | None = Query(default=None, max_length=50),
                limit: int = Query(default=100, ge=1, le=500), _: str = User) -> list[dict]:
    return db.list_contacts(q, tag, limit)


def _contact_or_404(contact_id: int) -> dict:
    c = db.get_contact(contact_id)
    if not c:
        raise HTTPException(status_code=404, detail="Person not found")
    return c


@router.get("/people/{contact_id}")
def get_person(contact_id: int, _: str = User) -> dict:
    c = _contact_or_404(contact_id)
    return {"contact": c, "facts": db.list_facts(contact_id, 200),
            "events": db.list_events(sender_id=c["sender_id"], platform=c["platform"], limit=50)}


class PersonBody(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    tags: list[str] | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=4000)
    summary: str | None = Field(default=None, max_length=1000)
    relationship: Literal["partner", "family", "friend", "colleague", "other", ""] | None = None


@router.patch("/people/{contact_id}")
def update_person(contact_id: int, body: PersonBody, _: str = User) -> dict:
    _contact_or_404(contact_id)
    fields = body.model_dump(exclude_none=True)
    if "tags" in fields:
        fields["tags"] = ",".join(sorted({t.strip().lower().replace(",", " ")[:30] for t in fields["tags"] if t.strip()}))
    return db.update_contact(contact_id, **fields)


class PauseBody(BaseModel):
    hours: float = Field(gt=0, le=24 * 31)


@router.post("/people/{contact_id}/pause")
def pause_person(contact_id: int, body: PauseBody, _: str = User) -> dict:
    """The owner handles this person manually for a while: their messages become drafts, not agent replies."""
    _contact_or_404(contact_id)
    return db.update_contact(contact_id, paused_until=time.time() + body.hours * 3600)


@router.post("/people/{contact_id}/resume")
def resume_person(contact_id: int, _: str = User) -> dict:
    _contact_or_404(contact_id)
    return db.update_contact(contact_id, paused_until=None)


@router.post("/people/{contact_id}/refresh")
def refresh_person(contact_id: int, _: str = User) -> dict:
    """Fetch the person's current name from the platform (replaces the saved one)."""
    updated = profiles.refresh(_contact_or_404(contact_id), overwrite=True)
    bus.publish("people", {"updated": contact_id})
    return updated


@router.get("/people/{contact_id}/avatar")
def person_avatar(contact_id: int, _: str = User):
    from fastapi.responses import Response

    result = profiles.avatar(_contact_or_404(contact_id))
    if not result:
        raise HTTPException(status_code=404, detail="No picture")
    content, ctype = result
    return Response(content, media_type=ctype, headers={"Cache-Control": "private, max-age=3600"})


@router.delete("/people/{contact_id}")
def forget_person(contact_id: int, _: str = User) -> dict:
    """Delete everything stored about one person: profile, facts and messages."""
    if not db.delete_contact(contact_id):
        raise HTTPException(status_code=404, detail="Person not found")
    bus.publish("people", {"deleted": contact_id})
    return {"ok": True}


@router.delete("/people/{contact_id}/facts/{fact_id}")
def forget_fact(contact_id: int, fact_id: int, _: str = User) -> dict:
    if not db.delete_fact(contact_id, fact_id):
        raise HTTPException(status_code=404, detail="Fact not found")
    return {"ok": True}


class FactBody(BaseModel):
    """Owner edit of a remembered fact (Memory 2.0 fields included).
    Explicit null clears event_date / due_at; omitted fields are untouched."""
    text: str | None = Field(default=None, min_length=1, max_length=300)
    kind: Literal["fact", "event", "promise", "preference", "joke", "nickname", "loop"] | None = None
    event_date: str | None = Field(default=None, max_length=10)
    due_at: float | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    status: Literal["active", "done", "superseded", "expired"] | None = None


@router.patch("/people/{contact_id}/facts/{fact_id}")
def update_fact(contact_id: int, fact_id: int, body: FactBody, _: str = User) -> dict:
    _contact_or_404(contact_id)
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    if fields.get("text") is not None:
        fields["text"] = fields["text"].strip()
    try:
        fact = db.update_fact(contact_id, fact_id, **fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not fact:
        raise HTTPException(status_code=404, detail="Fact not found")
    return fact


@router.post("/people/{contact_id}/facts/{fact_id}/dismiss")
def dismiss_fact(contact_id: int, fact_id: int, _: str = User) -> dict:
    """Close an open loop/promise: no follow-up draft will be made for it."""
    _contact_or_404(contact_id)
    fact = db.get_fact(contact_id, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="Fact not found")
    db.transition_fact(fact_id, "active", status="done")
    return db.get_fact(contact_id, fact_id)


@router.get("/people/{contact_id}/export")
def export_person(contact_id: int, _: str = User) -> dict:
    """Everything stored about one person, for an access request."""
    c = _contact_or_404(contact_id)
    return {"exported_at": time.time(), "contact": c, "facts": db.list_facts(contact_id, 1000),
            "messages": db.list_events(sender_id=c["sender_id"], platform=c["platform"], limit=200)}


@router.get("/assistant")
def get_assistant(_: str = User) -> dict:
    return autonomy.settings()


class AssistantBody(BaseModel):
    trust: dict[str, Literal["default", "auto", "review"]] | None = None
    rate_limit_per_hour: int | None = Field(default=None, ge=0, le=100)
    memory_enabled: bool | None = None
    memory2_enabled: bool | None = None
    voice_enabled: bool | None = None
    digest_enabled: bool | None = None
    digest_hour: int | None = Field(default=None, ge=0, le=23)
    critic_enabled: bool | None = None
    critic_scope: Literal["personal_dm", "dm", "all"] | None = None
    critic_daily_cap: int | None = Field(default=None, ge=0, le=1000)
    always_reply_enabled: bool | None = None


@router.put("/assistant")
def put_assistant(body: AssistantBody, _: str = User) -> dict:
    return autonomy.save(body.model_dump(exclude_none=True))


@router.get("/insights")
def get_insights(days: int = Query(default=7, ge=1, le=90), _: str = User) -> dict:
    return insights.compute(days)


@router.get("/knowledge/suggestions")
def knowledge_suggestions(_: str = User) -> dict:
    return insights.saved_suggestions()


@router.post("/knowledge/suggestions")
def refresh_knowledge_suggestions(_: str = User) -> dict:
    from agent import LLMError

    try:
        insights.suggest_knowledge()
    except LLMError as exc:
        raise _llm_failure(exc)
    return insights.saved_suggestions()


class KnowledgeAddBody(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=2000)


@router.post("/knowledge/add")
def add_knowledge(body: KnowledgeAddBody, _: str = User) -> dict:
    content = insights.add_to_knowledge(body.question, body.answer)
    return {"content": content, "updated_at": Path(settings.knowledge_file).stat().st_mtime}


class BriefBody(BaseModel):
    brief: str = Field(min_length=3, max_length=2000)
    count: int = Field(default=3, ge=1, le=5)


@router.post("/posts/generate")
def generate_posts(body: BriefBody, _: str = User) -> dict:
    from agent import LLMError

    try:
        return {"drafts": studio.generate(body.brief, body.count)}
    except LLMError as exc:
        raise _llm_failure(exc)


class PostBody(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=5000)
    link: str | None = Field(default=None, max_length=1000, pattern=r"^(https?://\S+)?$")
    brief: str | None = Field(default=None, max_length=2000)
    scheduled_at: float | None = None  # unix seconds; null = publish on approval


def _check_schedule(ts: float | None) -> None:
    if ts is not None and not (time.time() - 60 < ts < time.time() + studio.MAX_AHEAD):
        raise HTTPException(status_code=400, detail="Pick a time in the next 60 days")


@router.get("/posts")
def list_posts(_: str = User) -> list[dict]:
    return db.list_posts()


@router.post("/posts")
def create_post(body: PostBody, user: str = User) -> dict:
    if not body.text:
        raise HTTPException(status_code=400, detail="Write the post text first")
    _check_schedule(body.scheduled_at)
    post = db.create_post(text=body.text.strip(), link=body.link or None, brief=body.brief or "",
                          scheduled_at=body.scheduled_at, status=db.POST_DRAFT, created_by=user)
    bus.publish("post", post)
    return post


def _post_or_404(post_id: int) -> dict:
    post = db.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@router.patch("/posts/{post_id}")
def update_post(post_id: int, body: PostBody, _: str = User) -> dict:
    post = _post_or_404(post_id)
    if post["status"] in (db.POST_PUBLISHED, db.POST_PUBLISHING):
        raise HTTPException(status_code=409, detail="Published posts cannot be edited here")
    fields = body.model_dump(exclude_unset=True)
    if "text" in fields and not fields["text"]:
        raise HTTPException(status_code=400, detail="The post needs text")
    _check_schedule(fields.get("scheduled_at"))
    if "link" in fields:
        fields["link"] = fields["link"] or None
    if post["status"] in (db.POST_SCHEDULED, db.POST_PENDING):
        # Changed after approval/submission: back to draft so a stale Telegram
        # approval button (which only acts on pending posts) cannot publish it.
        fields["status"] = db.POST_DRAFT
    # CAS from the status we read: losing a race with the publisher is a 409,
    # never an edit landing on a post that is being published.
    updated = db.update_post_if(post_id, (post["status"],), **fields)
    if updated is None:
        raise HTTPException(status_code=409, detail="This post changed just now; refresh and try again")
    bus.publish("post", updated)
    return updated


@router.post("/posts/{post_id}/submit")
def submit_post(post_id: int, _: str = User) -> dict:
    """Send for approval on Telegram (and in the dashboard)."""
    post = _post_or_404(post_id)
    if post["status"] not in (db.POST_DRAFT, db.POST_FAILED):
        raise HTTPException(status_code=409, detail=f"A {post['status']} post cannot be sent for approval")
    try:
        return studio.submit_for_approval(post_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/posts/{post_id}/approve")
async def approve_post(post_id: int, _: str = User) -> dict:
    _post_or_404(post_id)
    try:
        return await run_in_threadpool(studio.approve, post_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/posts/{post_id}/unschedule")
def unschedule_post(post_id: int, _: str = User) -> dict:
    post = _post_or_404(post_id)
    if post["status"] not in (db.POST_SCHEDULED, db.POST_PENDING):
        raise HTTPException(status_code=409, detail="Only scheduled or pending posts can be moved back")
    updated = db.update_post_if(post_id, (db.POST_SCHEDULED, db.POST_PENDING), status=db.POST_DRAFT)
    if updated is None:
        raise HTTPException(status_code=409, detail="This post changed just now; refresh and try again")
    bus.publish("post", updated)
    return updated


@router.delete("/posts/{post_id}")
def delete_post(post_id: int, _: str = User) -> dict:
    """Remove a post from the studio. Published posts stay on Facebook."""
    post = _post_or_404(post_id)
    if post["status"] == db.POST_PUBLISHING or not db.delete_post(post_id):
        raise HTTPException(status_code=409, detail="This post is being published right now")
    bus.publish("post", {"id": post_id, "deleted": True})
    return {"ok": True}


class Turn(BaseModel):
    role: Literal["customer", "page"]
    text: str = Field(min_length=1, max_length=2000)


class PlaygroundBody(BaseModel):
    channel: Literal["dm", "comment"]
    platform: Literal["facebook", "instagram"] = "facebook"
    text: str = Field(min_length=1, max_length=2000)
    use_voice: bool = True  # training: persona, rules and voice
    history: list[Turn] = Field(default_factory=list, max_length=40)
    # Stored relationship to preview the Auto guarantee playbook for
    # (e.g. "partner, adult 18+"); empty = unknown person.
    relationship: str = Field(default="", max_length=200)


@router.post("/playground")
async def playground(body: PlaygroundBody, _: str = User) -> dict:
    """Ask the agent what it would do, optionally mid-conversation. Nothing is stored or posted."""
    started = time.monotonic()
    context = ""
    if body.use_voice:
        context = training.context() + await run_in_threadpool(voice.context_for, body.text, body.channel)
    context += training.format_history([("them" if t.role == "customer" else "me", t.text) for t in body.history])
    scope = training.scope()
    # The Playground previews Auto mode: a genuine personal DM always gets
    # the guaranteed relation/mood reply, toggle or not. Nothing is sent.
    always = body.channel == "dm" and scope == "personal"
    decision = await run_in_threadpool(
        decide, body.channel, body.text, body.platform, context, scope, None, False, always,
        body.relationship)
    return {**decision.model_dump(), "latency_ms": int((time.monotonic() - started) * 1000)}


_health_cache: dict = {"at": 0.0, "data": None}
REQUIRED_SCOPES = {
    "pages_messaging", "pages_manage_metadata", "pages_read_engagement",
    "pages_read_user_content", "pages_manage_engagement",
}


def _webhook_diag() -> dict:
    try:
        diag = json.loads(db.get_setting("webhook_diag", "{}") or "{}")
    except ValueError:
        diag = {}
    if not isinstance(diag, dict) or not diag.get("at"):
        return {"last_at": None, "last_items": None, "last_kinds": []}
    return {"last_at": diag["at"], "last_items": diag.get("items"),
            "last_kinds": diag.get("kinds") or []}


def _check_health() -> dict:
    out: dict = {"checked_at": time.time()}
    try:
        info = fb_client.inspect_token(settings.page_access_token)
        out["token"] = {
            "ok": bool(info.get("is_valid")),
            "type": info.get("type"),
            "expires_at": info.get("expires_at") or None,  # 0 from Meta means the token never expires
            # Even a non-expiring token stops reading data after this; re-authorise the app before it.
            "data_access_expires_at": info.get("data_access_expires_at") or None,
            "missing_scopes": sorted(REQUIRED_SCOPES - set(info.get("scopes", []))),
            # Optional: only the content studio needs it.
            "can_publish": "pages_manage_posts" in set(info.get("scopes", [])),
        }
    except Exception as exc:
        out["token"] = {"ok": False, "error": str(exc)[:200]}
    try:
        callback, app_fields = fb_client.app_subscription_fields()
        page_fields = fb_client.subscribed_fields()
        required = {"messages", "messaging_postbacks", "messaging_referrals",
                    "messaging_optins", "standby", "feed"}
        out["webhook"] = {
            "ok": required <= set(app_fields) and required <= set(page_fields),
            "missing_fields": sorted(required - set(app_fields) | required - set(page_fields)),
            **_webhook_diag(),
            "callback_url": callback,
            "app_fields": app_fields,
            "page_fields": page_fields,
        }
    except Exception as exc:
        out["webhook"] = {"ok": False, "error": str(exc)[:200]}
    cfg = ai_provider.current()
    out["llm"] = {
        "provider": ai_provider.PROVIDERS[cfg.provider]["label"],
        "model": cfg.model,
        "ok": bool(cfg.model) and (bool(cfg.api_key) or cfg.provider == "anthropic"),
    }
    return out


@router.get("/health")
async def health(refresh: bool = False, _: str = User) -> dict:
    if refresh or not _health_cache["data"] or time.time() - _health_cache["at"] > 60:
        _health_cache["data"] = await run_in_threadpool(_check_health)
        _health_cache["at"] = time.time()
    return _health_cache["data"]
