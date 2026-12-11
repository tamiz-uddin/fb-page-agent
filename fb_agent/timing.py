"""Natural reply timing: when a reply goes out, and when "seen" and "typing..." show.

A person reads the message, thinks, then types. The delay is built the same way:
    read  = 1.5 s + incoming length / 25 characters per second
    think = a few seconds to half a minute, random, longer for long or serious messages
    type  = reply length / typing speed
then scaled by the situation:
- upset, anxious or sad people get a quicker answer (care, not speed-matching);
- an active back-and-forth (we replied in the last few minutes) is quicker;
- sometimes (busy_chance) the owner is "busy" and answers a bit later.
The result is kept between min_seconds and max_seconds. In sleep hours (optional),
replies wait until the sleep window ends, plus a few random minutes.

Every delay stays far inside Meta's 24-hour reply window (max_seconds is at most 1 hour,
sleep hours at most 12 hours).
"""
import datetime
import json
import random
import time

import db

DEFAULTS = {
    "enabled": True,
    "min_seconds": 8,
    "max_seconds": 240,
    "typing_cps": 5.0,        # characters per second; a fast phone typer is 4-6
    "busy_chance": 0.2,       # chance of answering later, as a busy person does
    "combine": True,          # several quick messages in a row get one reply
    "sleep_enabled": False,
    "sleep_start": "01:00",
    "sleep_end": "08:00",
}
LIMITS = {"min_seconds": (0, 600), "max_seconds": (5, 3600), "typing_cps": (1.0, 20.0), "busy_chance": (0.0, 1.0)}
QUICKER = {"angry": 0.5, "frustrated": 0.5, "anxious": 0.5, "sad": 0.6, "confused": 0.8}
ACTIVE_WINDOW = 300  # seconds: we replied this recently, so the chat is live
TYPING_REFRESH = 15  # Messenger hides "typing..." after 20 s


def settings() -> dict:
    stored = json.loads(db.get_setting("reply_timing", "{}") or "{}")
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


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
    """End of the sleep window if `now` is inside it (server local time), else None."""
    if not cfg["sleep_enabled"]:
        return None
    start, end = _minutes(cfg["sleep_start"]), _minutes(cfg["sleep_end"])
    if start == end:
        return None
    local = datetime.datetime.fromtimestamp(now)
    minute = local.hour * 60 + local.minute
    inside = start <= minute < end if start < end else (minute >= start or minute < end)
    if not inside:
        return None
    wake = local.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
    if wake <= local:
        wake += datetime.timedelta(days=1)
    return wake.timestamp()


def plan(incoming: str, reply: str, emotion: str = "neutral", last_reply_at: float | None = None,
         now: float | None = None, cfg: dict | None = None, rng: random.Random | None = None) -> dict:
    """When to show "seen", start "typing..." and send. All values are absolute times (epoch seconds)."""
    cfg = cfg or settings()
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

    send_at = now + total
    wake = sleep_until(now, cfg)
    if wake:
        send_at = wake + rng.uniform(3, 25) * 60
    typing = min(typing, max(send_at - now - 1, 0))
    typing_at = send_at - typing
    seen_at = min(now + read, typing_at)
    if wake:
        seen_at = typing_at  # asleep: not even "seen" until morning
    return {"seen_at": seen_at, "typing_at": typing_at, "send_at": send_at}
