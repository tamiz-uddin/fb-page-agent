"""Natural reply timing: when a reply goes out, and when "seen" and "typing..." show.

A person reads the message, thinks, then types. The delay is built the same way:
    read  = 1.5 s + incoming length / 25 characters per second
    think = a few seconds to half a minute, random, longer for long or serious messages
    type  = reply length / typing speed
then scaled by the situation:
- upset, anxious or sad people get a quicker answer (care, not speed-matching);
- an active back-and-forth (we replied in the last few minutes) is quicker;
- sometimes (busy_chance) the owner is "busy" and answers a bit later.
The result is kept between min_seconds and max_seconds, and the scheduled wait
for an auto-reply NEVER exceeds MAX_WAIT_SECONDS (30 s) — not for the human-like
delay and not for sleep hours. Sleep hours are still stored and still defer
owner-approved proactive drafts (see sleep_until), but they no longer hold an
auto-reply back: it goes out within the same 30 s cap at any hour. Time already
spent deciding (media understanding + LLM + critic) counts against the cap, so
a slow decision means a shorter (or zero) queue wait.

Sleep hours, the daily digest, proactive "today" and insights hour/weekday
buckets are all in the owner's timezone: AGENT_TIMEZONE (an IANA name such as
"Asia/Dhaka", the default), read from the environment here so no config change
is needed. An unknown name falls back to Asia/Dhaka, then UTC.
"""
import datetime
import json
import os
import random
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import db

DEFAULT_TIMEZONE = "Asia/Dhaka"
MAX_WAIT_SECONDS = 30  # hard cap: an auto-reply never waits longer than this
MAX_SEND_DELAY = MAX_WAIT_SECONDS  # back-compat alias (was Meta's 24-hour window)
_tz_cache: dict[str, datetime.tzinfo] = {}


def agent_timezone() -> datetime.tzinfo:
    """The owner's timezone (AGENT_TIMEZONE env, default Asia/Dhaka)."""
    name = (os.environ.get("AGENT_TIMEZONE") or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    if name not in _tz_cache:
        try:
            _tz_cache[name] = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            try:
                _tz_cache[name] = ZoneInfo(DEFAULT_TIMEZONE)
            except (ZoneInfoNotFoundError, ValueError):
                _tz_cache[name] = datetime.timezone.utc
    return _tz_cache[name]


def now_local(ts: float | None = None) -> datetime.datetime:
    """`ts` (epoch seconds, default now) as an aware datetime in the owner's timezone."""
    return datetime.datetime.fromtimestamp(time.time() if ts is None else ts, agent_timezone())


def today_local(ts: float | None = None) -> datetime.date:
    return now_local(ts).date()


def format_local(ts: float, fmt: str = "%d %b %H:%M") -> str:
    return now_local(ts).strftime(fmt)

DEFAULTS = {
    "enabled": True,
    "min_seconds": 8,
    "max_seconds": 30,
    "typing_cps": 5.0,        # characters per second; a fast phone typer is 4-6
    "busy_chance": 0.2,       # chance of answering later, as a busy person does
    "combine": True,          # several quick messages in a row get one reply
    "sleep_enabled": False,
    "sleep_start": "01:00",
    "sleep_end": "08:00",
}
LIMITS = {"min_seconds": (0, MAX_WAIT_SECONDS), "max_seconds": (5, MAX_WAIT_SECONDS), "typing_cps": (1.0, 20.0), "busy_chance": (0.0, 1.0)}
QUICKER = {"angry": 0.5, "frustrated": 0.5, "anxious": 0.5, "sad": 0.6, "confused": 0.8}
ACTIVE_WINDOW = 300  # seconds: we replied this recently, so the chat is live
TYPING_REFRESH = 15  # Messenger hides "typing..." after 20 s


def _clamp(cfg: dict) -> dict:
    """Force min/max inside the 30 s cap (legacy stored values included)."""
    cfg = dict(cfg)
    for key in ("min_seconds", "max_seconds"):
        lo, hi = LIMITS[key]
        try:
            value = float(cfg.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            value = float(DEFAULTS[key])
        cfg[key] = int(min(max(value, lo), hi))
    if cfg["min_seconds"] > cfg["max_seconds"]:
        cfg["min_seconds"] = cfg["max_seconds"]
    return cfg


def settings() -> dict:
    stored = json.loads(db.get_setting("reply_timing", "{}") or "{}")
    return _clamp({**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}})


def _hhmm(value: str) -> str:
    h, m = value.split(":")
    if not (0 <= int(h) < 24 and 0 <= int(m) < 60):
        raise ValueError(value)
    return f"{int(h):02d}:{int(m):02d}"


def save(values: dict) -> dict:
    current = settings()
    for key, value in values.items():
        if key not in DEFAULTS or value is None:
            continue
        if key in LIMITS:
            lo, hi = LIMITS[key]
            value = min(max(float(value), lo), hi)
            if key in ("min_seconds", "max_seconds"):
                value = int(value)
        elif key in ("sleep_start", "sleep_end"):
            value = _hhmm(str(value))
        else:
            value = bool(value)
        current[key] = value
    if current["min_seconds"] > current["max_seconds"]:
        current["min_seconds"] = current["max_seconds"]
    db.set_setting("reply_timing", json.dumps(current))
    return current


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def sleep_until(now: float, cfg: dict) -> float | None:
    """End of the sleep window if `now` is inside it (owner's timezone), else None."""
    if not cfg["sleep_enabled"]:
        return None
    start, end = _minutes(cfg["sleep_start"]), _minutes(cfg["sleep_end"])
    if start == end:
        return None
    local = now_local(now)
    minute = local.hour * 60 + local.minute
    inside = start <= minute < end if start < end else (minute >= start or minute < end)
    if not inside:
        return None
    wake = local.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
    if wake <= local:
        wake += datetime.timedelta(days=1)
    return wake.timestamp()


def plan(incoming: str, reply: str, emotion: str = "neutral", last_reply_at: float | None = None,
         now: float | None = None, cfg: dict | None = None, rng: random.Random | None = None,
         elapsed_seconds: float = 0.0) -> dict:
    """When to show "seen", start "typing..." and send. All values are absolute times (epoch seconds).

    send_at is at most MAX_WAIT_SECONDS after `now`, and at most that long after
    the message arrived once `elapsed_seconds` (decision time already spent) is
    counted: a decision that already took 30 s sends immediately.
    """
    cfg = _clamp({**DEFAULTS, **(cfg or settings())})
    rng = rng or random.Random()
    now = time.time() if now is None else now
    if not cfg["enabled"]:
        return {"seen_at": now, "typing_at": now, "send_at": now}

    read = 1.5 + len(incoming or "") / 25
    think = rng.uniform(2, 12) + min(len(incoming or ""), 400) / 40
    typing = len(reply or "") / cfg["typing_cps"]
    total = read + think + typing
    total *= QUICKER.get(emotion, 1.0)
    if last_reply_at and now - last_reply_at < ACTIVE_WINDOW:
        total *= 0.6
    elif rng.random() < cfg["busy_chance"]:
        total += rng.uniform(0.2, 0.6) * cfg["max_seconds"]
    total = min(max(total, cfg["min_seconds"]), cfg["max_seconds"])
    # Decision time already spent counts against the wait; sleep hours never
    # defer an auto-reply past the cap (they only defer proactive drafts).
    wait = min(max(total - max(elapsed_seconds, 0.0), 0.0), MAX_WAIT_SECONDS)
    send_at = now + wait
    typing = min(typing, max(wait - 1, 0))
    typing_at = send_at - typing
    seen_at = min(now + read, typing_at)
    return {"seen_at": seen_at, "typing_at": typing_at, "send_at": send_at}
