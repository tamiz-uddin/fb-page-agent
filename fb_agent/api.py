"""Dashboard API. Every route except /api/login requires a signed-in session.

The session cookie is SameSite=Strict and state-changing routes take JSON
bodies only, which together block cross-site request forgery.
"""
import asyncio
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

import auth
import bus
import db
import fb_client
import security
import telegram_bot
from agent import decide
from config import settings

router = APIRouter(prefix="/api")
User = Depends(auth.require_user)


# --------------------------------------------------------------------------- auth


class LoginBody(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)
    code: str | None = Field(default=None, max_length=20)  # authenticator or recovery code


@router.post("/login")
def login(body: LoginBody, request: Request) -> dict:
    ip = auth.client_ip(request)
    if auth.too_many_failures(ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in 15 minutes.")
    user_ok = auth.hmac.compare_digest(body.username, settings.admin_username)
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


# --------------------------------------------------------------------------- two-step sign-in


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


# --------------------------------------------------------------------------- events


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
    return {"event": ev, "history": [h for h in history if h["id"] != event_id]}


class SendBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def _act(ev: dict, action: str, text: str, user: str) -> dict:
    from app import act, graph_error_text

    try:
        return await run_in_threadpool(act, ev, action, text, user)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Facebook rejected it: {graph_error_text(exc)}")


@router.post("/events/{event_id}/approve")
async def approve(event_id: int, user: str = User) -> dict:
    """Carry out the agent's own proposal (draft, dry-run or failed attempt)."""
    ev = _event_or_404(event_id)
    if ev["action"] not in ("reply", "hide"):
        raise HTTPException(status_code=400, detail="The agent proposed nothing to approve")
    if ev["status"] in (db.SENT, db.HIDDEN):
        raise HTTPException(status_code=409, detail="Already done")
    return await _act(ev, ev["action"], ev["reply"] or "", user)


@router.post("/events/{event_id}/reply")
async def reply(event_id: int, body: SendBody, user: str = User) -> dict:
    """Send a reply written (or edited) by the admin."""
    return await _act(_event_or_404(event_id), "reply", body.text.strip(), user)


@router.post("/events/{event_id}/hide")
async def hide(event_id: int, user: str = User) -> dict:
    ev = _event_or_404(event_id)
    if ev["channel"] != "comment":
        raise HTTPException(status_code=400, detail="Only comments can be hidden")
    return await _act(ev, "hide", "", user)


@router.post("/events/{event_id}/resolve")
def resolve(event_id: int, user: str = User) -> dict:
    _event_or_404(event_id)
    updated = db.update_event(event_id, status=db.RESOLVED, handled_by=user)
    bus.publish("event", updated)
    return updated


@router.get("/stats")
def stats(_: str = User) -> dict:
    return db.stats()


# --------------------------------------------------------------------------- live stream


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


# --------------------------------------------------------------------------- settings & knowledge


class SettingsBody(BaseModel):
    mode: Literal["auto", "review", "dry_run"]


@router.get("/settings")
def get_settings(_: str = User) -> dict:
    from app import current_mode

    return {
        "mode": current_mode(),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.openai_model if settings.llm_provider == "openai" else settings.claude_model,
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


# --------------------------------------------------------------------------- telegram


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


# --------------------------------------------------------------------------- playground & health


class PlaygroundBody(BaseModel):
    channel: Literal["dm", "comment"]
    platform: Literal["facebook", "instagram"] = "facebook"
    text: str = Field(min_length=1, max_length=2000)


@router.post("/playground")
async def playground(body: PlaygroundBody, _: str = User) -> dict:
    """Ask the agent what it would do. Nothing is stored or posted."""
    started = time.monotonic()
    decision = await run_in_threadpool(decide, body.channel, body.text, body.platform)
    return {**decision.model_dump(), "latency_ms": int((time.monotonic() - started) * 1000)}


_health_cache: dict = {"at": 0.0, "data": None}
REQUIRED_SCOPES = {
    "pages_messaging", "pages_manage_metadata", "pages_read_engagement",
    "pages_read_user_content", "pages_manage_engagement",
}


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
        }
    except Exception as exc:
        out["token"] = {"ok": False, "error": str(exc)[:200]}
    try:
        callback, app_fields = fb_client.app_subscription_fields()
        page_fields = fb_client.subscribed_fields()
        out["webhook"] = {
            "ok": {"messages", "feed"} <= set(app_fields) and {"messages", "feed"} <= set(page_fields),
            "callback_url": callback,
            "app_fields": app_fields,
            "page_fields": page_fields,
        }
    except Exception as exc:
        out["webhook"] = {"ok": False, "error": str(exc)[:200]}
    out["llm"] = {
        "provider": settings.llm_provider,
        "model": settings.openai_model if settings.llm_provider == "openai" else settings.claude_model,
    }
    return out


@router.get("/health")
async def health(refresh: bool = False, _: str = User) -> dict:
    if refresh or not _health_cache["data"] or time.time() - _health_cache["at"] > 60:
        _health_cache["data"] = await run_in_threadpool(_check_health)
        _health_cache["at"] = time.time()
    return _health_cache["data"]
