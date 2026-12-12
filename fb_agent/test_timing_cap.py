"""Auto-reply waiting time is capped at 30 seconds, whatever the settings say."""
import datetime
import json
import random
import time

import pytest

import db
import timing


@pytest.fixture(autouse=True)
def fresh_db():
    db.init(":memory:")
    yield


def test_plan_never_waits_over_30s_across_seeds_and_configs():
    now = 1_000_000.0
    configs = [
        dict(timing.DEFAULTS),
        {**timing.DEFAULTS, "min_seconds": 600, "max_seconds": 3600, "busy_chance": 1.0},
        {**timing.DEFAULTS, "min_seconds": 45, "max_seconds": 20},  # min > max edge
        {**timing.DEFAULTS, "min_seconds": 0, "max_seconds": 5, "busy_chance": 1.0},
        {**timing.DEFAULTS, "sleep_enabled": True, "sleep_start": "00:00", "sleep_end": "23:59"},
    ]
    for cfg in configs:
        for seed in range(50):
            p = timing.plan("x" * 500, "y" * 500, "neutral", None, now, cfg, random.Random(seed))
            assert now <= p["seen_at"] <= p["typing_at"] <= p["send_at"] <= now + 30


def test_sleep_hours_do_not_defer_auto_reply():
    cfg = {**timing.DEFAULTS, "sleep_enabled": True, "sleep_start": "23:00", "sleep_end": "07:00"}
    tz = timing.agent_timezone()
    night = datetime.datetime(2026, 12, 11, 2, 30, tzinfo=tz).timestamp()
    assert timing.sleep_until(night, cfg) is not None  # still defers proactive drafts
    p = timing.plan("hi", "hello", now=night, cfg=cfg, rng=random.Random(1))
    assert p["send_at"] <= night + 30
    assert p["seen_at"] <= p["typing_at"] <= p["send_at"]


def test_decision_time_counts_against_the_cap():
    now = 1_000_000.0
    cfg = {**timing.DEFAULTS, "min_seconds": 30, "max_seconds": 30}
    p = timing.plan("hi", "hello", now=now, cfg=cfg, rng=random.Random(1), elapsed_seconds=25)
    assert p["send_at"] == now + 5
    p = timing.plan("hi", "hello", now=now, cfg=cfg, rng=random.Random(1), elapsed_seconds=45)
    assert p["send_at"] == now  # decision already took over 30 s: send at once
    assert p["seen_at"] <= p["typing_at"] <= p["send_at"]


def test_legacy_stored_settings_are_clamped_at_runtime():
    db.set_setting("reply_timing", json.dumps({"min_seconds": 120, "max_seconds": 3600}))
    cfg = timing.settings()
    assert cfg["max_seconds"] == 30 and cfg["min_seconds"] == 30
    saved = timing.save({"min_seconds": 600, "max_seconds": 3600})
    assert saved["min_seconds"] == 30 and saved["max_seconds"] == 30
    saved = timing.save({"min_seconds": 20, "max_seconds": 10})
    assert saved["min_seconds"] == 10 and saved["max_seconds"] == 10


def test_api_rejects_timing_over_30s():
    from pydantic import ValidationError

    from api import TimingBody

    assert TimingBody(min_seconds=30, max_seconds=30).max_seconds == 30
    with pytest.raises(ValidationError):
        TimingBody(max_seconds=31)
    with pytest.raises(ValidationError):
        TimingBody(min_seconds=31)


def test_legacy_queued_reply_is_due_30s_after_scheduling():
    ev = db.insert_event(channel="dm", external_id="cap-1", sender_id="u1",
                         sender_name="U", text="hi", status=db.THINKING)
    db.update_event(ev["id"], status=db.WAITING, send_at=time.time() + 3600)  # queued far out, pre-cap style
    scheduled_at = db.get_event(ev["id"])["updated_at"]
    assert db.claim_due_replies(scheduled_at + 29) == []
    [claimed] = db.claim_due_replies(scheduled_at + 30)
    assert claimed["id"] == ev["id"] and claimed["status"] == db.SENDING
