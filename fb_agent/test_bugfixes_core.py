"""Regression tests for the verified-review bugfixes (duplicate sends, pause
enforcement, Instagram hide, stuck work, follow-ups, rate limit, learn-from-
edits, proactive/planner edges, webhook hardening, timezone, migration 0012).
"""
import asyncio
import hashlib
import hmac
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

import agent
import app as app_module
import autonomy
import connectors.facebook as facebook_connector
import db
import fb_client
import jobs
import planner
import proactive
import studio
import timing
from agent import Decision
from connectors.instagram import InstagramConnector


@pytest.fixture
def client(monkeypatch):
    s = app_module.settings
    monkeypatch.setattr(s, "admin_username", "admin")
    monkeypatch.setattr(s, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(s, "telegram_bot_token", "")
    monkeypatch.setattr(s, "dry_run", False)
    monkeypatch.setattr(jobs, "inline", True)
    monkeypatch.setattr(app_module.memory, "schedule_update", lambda ev: None)
    with TestClient(app_module.app) as c:
        db.clear_all()
        db.set_setting("mode", "auto")
        db.set_setting("reply_timing", json.dumps({"enabled": False}))
        yield c


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    monkeypatch.setattr(facebook_connector, "send_message", lambda *a: recorded.append(("send", *a)))
    monkeypatch.setattr(facebook_connector, "reply_to_comment", lambda *a: recorded.append(("reply", *a)))
    monkeypatch.setattr(facebook_connector, "hide_comment", lambda *a: recorded.append(("hide", *a)))
    monkeypatch.setattr(facebook_connector, "sender_action", lambda *a: recorded.append(("action", *a)))
    return recorded


def _login(client):
    assert client.post("/api/login", json={"username": "admin",
                                           "password": "correct horse battery"}).status_code == 200


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()


def _post(client, payload):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return client.post("/webhook", content=body,
                       headers={"Content-Type": "application/json", "X-Hub-Signature-256": _sign(body)})


def _msg(mid="m1", text="ki khobor", sender="999"):
    return {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": sender}, "message": {"mid": mid, "text": text}}]}]}


def _comment(cid="c1", text="free money", author="555"):
    return {"object": "page", "entry": [{"changes": [{"field": "feed", "value": {
        "item": "comment", "verb": "add", "comment_id": cid, "post_id": "p1",
        "message": text, "from": {"id": author, "name": "Test User"}}}]}]}


def _event(**kw):
    fields = dict(platform="facebook", channel="dm", external_id=kw.pop("external_id", "e1"),
                  sender_id="999", text="hi", status=db.DRAFT, action="reply", reply="agent reply",
                  handled_by="agent")
    fields.update(kw)
    return db.insert_event(**fields)


def _backdate(table, row_id, seconds=10000):
    with db._tx() as conn:
        conn.execute(sa.update(table).where(table.c.id == row_id)
                     .values(updated_at=time.time() - seconds))


# --- HIGH1: duplicate sends / publishes, history preserved -------------------

def test_concurrent_act_sends_once(client, monkeypatch):
    ev = _event()
    entered, release, sends = threading.Event(), threading.Event(), []

    def slow_send(*a):
        sends.append(a)
        entered.set()
        release.wait(5)

    monkeypatch.setattr(facebook_connector, "send_message", slow_send)
    results = []

    def run():
        try:
            results.append(("ok", app_module.act(ev, "reply", "hello", "admin")["status"]))
        except app_module.AlreadySent:
            results.append(("already", None))

    first = threading.Thread(target=run)
    first.start()
    assert entered.wait(5)
    second = threading.Thread(target=run)
    second.start()
    second.join(5)
    release.set()
    first.join(5)
    assert sorted(r[0] for r in results) == ["already", "ok"]
    assert len(sends) == 1 and db.get_event(ev["id"])["status"] == db.SENT


def test_reply_to_sent_event_creates_new_outgoing_and_preserves_history(client, calls):
    _login(client)
    ev = _event(status=db.SENT, reply="first answer")
    r = client.post(f"/api/events/{ev['id']}/reply", json={"text": "second message"})
    assert r.status_code == 200
    out = r.json()
    assert out["id"] != ev["id"] and out["reply"] == "second message" and out["text"] is None
    original = db.get_event(ev["id"])
    assert original["status"] == db.SENT and original["reply"] == "first answer"  # history untouched
    assert calls == [("send", "999", "second message")]
    # Approving the finished event still refuses (no re-send of the proposal).
    assert client.post(f"/api/events/{ev['id']}/approve").status_code == 409
    assert len(calls) == 1


def test_studio_approve_claims_publishing_before_publish_and_only_once(client, monkeypatch):
    post = db.create_post(text="hello page", status=db.POST_DRAFT, created_by="admin")
    entered, release, published = threading.Event(), threading.Event(), []

    def slow_publish(text, link=None):
        # 'publishing' must already be persisted while the API call runs.
        assert db.get_post(post["id"])["status"] == db.POST_PUBLISHING
        published.append(text)
        entered.set()
        release.wait(5)
        return "111_42"

    monkeypatch.setattr(fb_client, "publish_post", slow_publish)
    results = []

    def run():
        try:
            results.append(studio.approve(post["id"])["status"])
        except ValueError:
            results.append("refused")

    first = threading.Thread(target=run)
    first.start()
    assert entered.wait(5)
    second = threading.Thread(target=run)
    second.start()
    second.join(5)
    release.set()
    first.join(5)
    assert sorted(results) == [db.POST_PUBLISHED, "refused"]
    assert published == ["hello page"]


def test_plan_step_runs_once_and_stale_step_does_not_rereply(client, calls):
    _login(client)
    ev = _event(status=db.ESCALATED, action="escalate", reply=None)
    plan = db.create_plan("answer", "admin")
    step = db.add_plan_step(plan["id"], 0, "reply", ev["id"], "plan reply", "r")
    r = client.post(f"/api/plans/{plan['id']}/steps/{step['id']}/run")
    assert r.status_code == 200 and calls == [("send", "999", "plan reply")]
    assert client.post(f"/api/plans/{plan['id']}/steps/{step['id']}/run").status_code == 409
    assert len(calls) == 1

    stale_ev = _event(external_id="e2", status=db.SENT, reply="already answered")
    plan2 = db.create_plan("answer again", "admin")
    step2 = db.add_plan_step(plan2["id"], 0, "reply", stale_ev["id"], "stale reply", "r")
    r = client.post(f"/api/plans/{plan2['id']}/steps/{step2['id']}/run")
    assert r.status_code == 409 and len(calls) == 1  # no re-reply
    assert db.get_plan_step(step2["id"])["status"] == "failed"


def test_deliver_twice_sends_once(client, calls):
    ev = _event(status=db.WAITING, send_at=time.time() - 1)
    [due] = db.claim_due_replies(time.time())
    assert app_module.deliver(due)["status"] == db.SENT
    assert app_module.deliver(due)["status"] == db.SENT  # second call: no-op
    assert calls == [("send", "999", "agent reply")]


# --- HIGH2: pause enforced everywhere ----------------------------------------

def test_pause_holds_queued_waiting_reply(client, calls):
    contact = db.touch_contact("facebook", "999", "Friend")
    db.update_contact(contact["id"], paused_until=time.time() + 3600)
    ev = _event(status=db.WAITING, send_at=time.time() - 1)
    [due] = db.claim_due_replies(time.time())
    out = app_module.deliver(due)
    assert out["status"] == db.DRAFT and "paused" in out["reason"] and calls == []


def test_pause_applies_to_comments(client, monkeypatch, calls):
    contact = db.touch_contact("facebook", "555", "Spammer")
    db.update_contact(contact["id"], paused_until=time.time() + 3600)
    decided = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: decided.append(1) or Decision(action="hide", reply="", reason="spam"))
    assert _post(client, _comment()).status_code == 200
    [ev] = db.list_events()
    assert ev["status"] == db.DRAFT and "paused" in ev["reason"]
    assert decided == [] and calls == []  # not auto-hidden, agent never decided


def test_pause_during_decision_stops_the_send(client, monkeypatch, calls):
    contact = db.touch_contact("facebook", "999", "Friend")

    def decide_and_pause(*a, **k):
        db.update_contact(contact["id"], paused_until=time.time() + 3600)
        return Decision(action="reply", reply="hi there", reason="greeting")

    monkeypatch.setattr(app_module, "decide", decide_and_pause)
    assert _post(client, _msg()).status_code == 200
    [ev] = db.list_events()
    assert ev["status"] == db.DRAFT and ev["reply"] == "hi there" and "paused" in ev["reason"]
    assert calls == []


# --- HIGH3: Instagram hide ----------------------------------------------------

def test_decide_escalates_instagram_hide(client, monkeypatch):
    monkeypatch.setattr(agent.ai_provider, "current", lambda: SimpleNamespace(openai_compatible=False))
    monkeypatch.setattr(agent, "_decide_anthropic",
                        lambda cfg, system, content: Decision(action="hide", reply="", reason="spam",
                                                              topic="spam"))
    d = agent.decide("comment", "free money", platform="instagram")
    assert d.action == "escalate" and d.topic == "spam" and "Instagram" in d.reason
    assert agent.hide_supported("facebook", "comment")
    assert not agent.hide_supported("instagram", "comment")
    assert not agent.hide_supported("facebook", "dm")


def test_instagram_hide_escalates_and_never_trips_breaker(client, monkeypatch, calls):
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: Decision(action="hide", reply="", reason="spam", topic="spam"))
    for i in range(3):
        ev = _event(external_id=f"ig{i}", platform="instagram", channel="comment", sender_id="u2",
                    text="free money", status=db.THINKING, action=None, reply=None)
        app_module._process(ev)
        assert db.get_event(ev["id"])["status"] == db.ESCALATED
    assert app_module.current_mode() == "auto"  # breaker not tripped
    assert db.errors_since(time.time() - 600) == 0


def test_manual_instagram_hide_is_clear_400_not_502(client, calls):
    _login(client)
    ev = _event(platform="instagram", channel="comment", sender_id="u2", status=db.ESCALATED,
                action="escalate", reply=None)
    r = client.post(f"/api/events/{ev['id']}/hide")
    assert r.status_code == 400 and "Instagram" in r.json()["detail"]


def test_errors_since_excludes_unsupported(client):
    _event(external_id="x1", status=db.ERROR, error="Unsupported: cannot hide")
    _event(external_id="x2", status=db.ERROR, error="Graph down")
    assert db.errors_since(time.time() - 600) == 1


# --- HIGH4: stuck work ---------------------------------------------------------

def test_decide_failure_escalates_instead_of_sticking_thinking(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(app_module, "decide", boom)
    assert _post(client, _msg()).status_code == 200
    [ev] = db.list_events()
    assert ev["status"] == db.ESCALATED and "went wrong" in ev["reason"]


def test_recover_stuck_thinking_publishing_plan_and_sending(client):
    thinking = _event(external_id="t1", status=db.THINKING, action=None, reply=None)
    fresh = _event(external_id="t2", status=db.THINKING, action=None, reply=None)
    sending = _event(external_id="t3", status=db.SENDING)
    post = db.create_post(text="stuck post", status=db.POST_PUBLISHING, created_by="admin")
    plan = db.create_plan("goal", "admin")
    step = db.add_plan_step(plan["id"], 0, "post", None, "text", "r")
    db.update_plan_step(step["id"], status="running")
    for table, row_id in ((db.events, thinking["id"]), (db.events, sending["id"]),
                          (db.posts, post["id"]), (db.plan_steps, step["id"])):
        _backdate(table, row_id)

    counts = db.recover_stuck(900)
    assert counts == {"thinking": 1, "publishing": 1, "plan_steps": 1, "sending": 1}
    assert db.get_event(thinking["id"])["status"] == db.ESCALATED
    assert db.get_event(fresh["id"])["status"] == db.THINKING  # in-flight work left alone
    assert db.get_event(sending["id"])["status"] == db.ERROR
    recovered_post = db.get_post(post["id"])
    assert recovered_post["status"] == db.POST_FAILED and "Check the Page" in recovered_post["error"]
    assert db.get_plan_step(step["id"])["status"] == "failed"
    # Startup recovery (age 0) unsticks the rest.
    assert db.recover_stuck(0)["thinking"] == 1


def test_purge_loop_survives_a_db_error(client, monkeypatch):
    monkeypatch.setattr(db, "purge_older_than", lambda days: (_ for _ in ()).throw(RuntimeError("db down")))

    async def run():
        task = asyncio.create_task(app_module._purge_loop())
        await asyncio.sleep(0.05)
        assert not task.done()  # still alive for the next cycle
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())


# --- HIGH5: follow-up path -----------------------------------------------------

def test_follow_up_approve_refused_but_reply_sends_new_message(client, calls):
    _login(client)
    ev = _event(status=db.FOLLOW_UP, reply="I'll confirm and get back to you")
    r = client.post(f"/api/events/{ev['id']}/approve")
    assert r.status_code == 409 and "follow-up" in r.json()["detail"] and calls == []
    r = client.post(f"/api/events/{ev['id']}/reply", json={"text": "Ji ache, 2ta!"})
    assert r.status_code == 200 and r.json()["reply"] == "Ji ache, 2ta!"
    original = db.get_event(ev["id"])
    assert original["status"] == db.RESOLVED
    assert original["reply"] == "I'll confirm and get back to you"  # holding reply preserved
    # A further message still works, as another new outgoing event.
    r = client.post(f"/api/events/{ev['id']}/reply", json={"text": "aro kichu lagbe?"})
    assert r.status_code == 200
    assert [c[2] for c in calls] == ["Ji ache, 2ta!", "aro kichu lagbe?"]


# --- MED7: rate limit counting -------------------------------------------------

def test_agent_replies_since_counts_follow_up_waiting_and_sending(client):
    for i, status in enumerate((db.SENT, db.HIDDEN, db.FOLLOW_UP, db.WAITING, db.SENDING, db.DRAFT)):
        _event(external_id=f"r{i}", status=status)
    assert db.agent_replies_since("facebook", "999", time.time() - 3600) == 5  # draft does not count


# --- MED8: learn from edits ----------------------------------------------------

def _drafted(topic, n_sent, n_rewritten, prefix):
    for i in range(n_sent):
        _event(external_id=f"{prefix}s{i}", status=db.SENT, topic=topic, handled_by="agent")
    for i in range(n_rewritten):
        _event(external_id=f"{prefix}e{i}", status=db.SENT, topic=topic, handled_by="admin",
               reply="owner version", draft="agent reply")


def test_learn_from_edits_rewriting_everything_flips(client):
    _drafted("prices", n_sent=0, n_rewritten=6, prefix="p")  # denominator must not vanish
    assert autonomy.learn_from_edits() == ["prices"]


def test_learn_from_edits_respects_manual_override(client):
    _drafted("prices", n_sent=0, n_rewritten=6, prefix="p")
    autonomy.save({"trust": {"prices": "auto"}})  # owner un-learns it by hand
    assert autonomy.learn_from_edits() == []
    assert autonomy.settings()["trust"]["prices"] == "auto"
    autonomy.save({"trust": {"prices": "default"}})  # hand it back to learning
    assert autonomy.learn_from_edits() == ["prices"]


def test_learn_from_edits_ignores_old_history(client):
    _drafted("prices", n_sent=0, n_rewritten=6, prefix="p")
    with db._tx() as conn:
        conn.execute(sa.update(db.events).values(updated_at=time.time() - 200 * 86400))
    assert autonomy.learn_from_edits() == []


# --- MED10: proactive + planner + IG post_id -----------------------------------

def test_proactive_payload_prefers_long_silent_and_is_bounded(client):
    now = time.time()
    silent = db.touch_contact("facebook", "silent", "Silent Friend", now=now - 90 * 86400)
    db.update_contact(silent["id"], relationship="friend", notes="x" * 2000)
    for i in range(60):  # many recent contacts must not cut the long-silent one
        db.touch_contact("facebook", f"recent{i}", f"Recent {i}", now=now - i * 60)
    payload = proactive._people_payload()
    assert len(payload) == proactive.MAX_PEOPLE
    assert payload[0]["id"] == silent["id"]
    assert len(payload[0]["notes"]) == proactive.MAX_NOTES_CHARS


def test_proactive_accept_guards(client):
    _login(client)
    dm = db.touch_contact("facebook", "9", "Nusrat")
    _event(external_id="dm1", sender_id="9", status=db.SENT)
    # Whitespace text is rejected.
    r = client.post("/api/proactive/accept", json={"contact_id": dm["id"], "text": "   "})
    assert r.status_code == 400
    # Double accept returns the same draft, never two.
    first = client.post("/api/proactive/accept", json={"contact_id": dm["id"], "text": "kemon acho?"})
    second = client.post("/api/proactive/accept", json={"contact_id": dm["id"], "text": "kemon acho?"})
    assert first.status_code == second.status_code == 200
    assert first.json()["event"]["id"] == second.json()["event"]["id"]
    assert len([e for e in db.list_events() if e["external_id"].startswith("proactive:")]) == 1
    # Comment-only contact: no DM draft that can never send.
    commenter = db.touch_contact("facebook", "555", "Commenter")
    _event(external_id="cm1", channel="comment", sender_id="555", status=db.ESCALATED,
           action="escalate", reply=None)
    r = client.post("/api/proactive/accept", json={"contact_id": commenter["id"], "text": "hi"})
    assert r.status_code == 400 and "only commented" in r.json()["detail"]


def test_planner_validation_drops_impossible_and_duplicate_steps(client):
    items = [
        {"id": 1, "channel": "dm", "platform": "facebook", "status": "escalated"},
        {"id": 2, "channel": "comment", "platform": "instagram", "status": "escalated"},
        {"id": 3, "channel": "comment", "platform": "facebook", "status": "draft"},
    ]
    raw = [
        planner.PlanStepOut(kind="hide", event_id=1),                       # DM: cannot hide
        planner.PlanStepOut(kind="hide", event_id=2),                       # IG: cannot hide
        planner.PlanStepOut(kind="reply", event_id=1, text="first"),
        planner.PlanStepOut(kind="reply", event_id=1, text="duplicate"),    # second reply dropped
        planner.PlanStepOut(kind="resolve", event_id=1),                    # resolve after reply kept
        planner.PlanStepOut(kind="hide", event_id=3),                       # FB comment: fine
        planner.PlanStepOut(kind="reply", event_id=99, text="ghost"),
    ]
    steps = planner.validate_steps(raw, items)
    assert [(s["kind"], s["event_id"]) for s in steps] == [("reply", 1), ("resolve", 1), ("hide", 3)]


def test_instagram_comment_post_id_from_media_and_malformed_payloads(client):
    conn = InstagramConnector()
    payload = {"object": "instagram", "entry": [{"changes": [
        {"field": "comments", "value": {"id": "c1", "media": {"id": "media9"}, "text": "nice",
                                        "from": {"id": "u2", "username": "bob"}}},
        {"field": "comments", "value": {"id": "c2", "media_id": "legacy1", "text": "old shape",
                                        "from": {"id": "u3", "username": "amy"}}},
    ]}]}
    items = conn.parse(payload)
    assert [i.post_id for i in items] == ["media9", "legacy1"]
    # Malformed shapes are ignored, never raised.
    for bad in (None, [], {"object": "instagram", "entry": "nope"},
                {"object": "instagram", "entry": [None, {"messaging": "x", "changes": [42]}]},
                {"object": "instagram", "entry": [{"changes": [{"field": "comments", "value": "x"}]}]}):
        assert conn.parse(bad) == []


# --- MED13: webhook size / malformed -------------------------------------------

def test_webhook_size_cap_and_malformed_bodies(client):
    big = b"x" * (app_module.MAX_WEBHOOK_BYTES + 1)
    assert _post(client, big).status_code == 413
    assert _post(client, b"not json").json() == {"status": "ignored"}
    assert _post(client, b"[1, 2, 3]").json() == {"status": "ignored"}
    assert _post(client, {"object": "page", "entry": "nope"}).json() == {"status": "ignored"}
    assert _post(client, {"object": "page", "entry": [{"messaging": [{"sender": "x"}]}]}).status_code == 200
    assert db.list_events() == []


# --- LOWER: timezone, sleep cap, external_id, purge ----------------------------

def test_timezone_helper_env_and_fallback(client, monkeypatch):
    monkeypatch.delenv("AGENT_TIMEZONE", raising=False)
    assert str(timing.agent_timezone()) == "Asia/Dhaka"
    monkeypatch.setenv("AGENT_TIMEZONE", "America/New_York")
    # 2026-01-15 12:00 UTC is 07:00 in New York, 18:00 in Dhaka.
    ts = 1768478400
    assert timing.now_local(ts).hour == 7
    monkeypatch.setenv("AGENT_TIMEZONE", "Not/AZone")
    assert str(timing.agent_timezone()) == "Asia/Dhaka"


def test_sleep_window_auto_reply_capped_at_30s(client, monkeypatch):
    monkeypatch.delenv("AGENT_TIMEZONE", raising=False)
    cfg = {**timing.DEFAULTS, "sleep_enabled": True, "sleep_start": "01:00", "sleep_end": "00:59"}
    tz = timing.agent_timezone()
    import datetime

    now = datetime.datetime(2026, 12, 11, 1, 5, tzinfo=tz).timestamp()  # just fell asleep, ~24h window
    plan = timing.plan("hi", "hello", now=now, cfg=cfg)
    assert plan["send_at"] <= now + 30 == now + timing.MAX_SEND_DELAY


def test_external_id_unique_per_platform(client):
    assert _event(external_id="same", platform="facebook") is not None
    assert _event(external_id="same", platform="instagram") is not None
    assert _event(external_id="same", platform="facebook") is None  # Meta retry deduped


def test_purge_preserves_notes_and_paused_contacts(client):
    old = time.time() - 100 * 86400
    noted = db.touch_contact("facebook", "noted", "Noted", now=old)
    db.update_contact(noted["id"], notes="owner's own note")
    paused = db.touch_contact("facebook", "paused", "Paused", now=old)
    db.update_contact(paused["id"], paused_until=time.time() + 86400)
    db.touch_contact("facebook", "forgotten", "Forgotten", now=old)
    db.purge_older_than(30)
    assert {c["sender_id"] for c in db.list_contacts()} == {"noted", "paused"}


def test_migration_0012_upgrades_0011_database(tmp_path):
    from alembic import command
    from alembic.config import Config

    engine = sa.create_engine(f"sqlite:///{tmp_path}/mig.db")
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0011")
        conn.execute(sa.text(
            "INSERT INTO events (created_at, updated_at, platform, channel, external_id, status, send_at) "
            "VALUES (1, 1, 'facebook', 'dm', 'same-id', 'sent', 1234567890.123)"))
        conn.execute(sa.text(
            "INSERT INTO contacts (id, platform, sender_id, first_seen, last_seen, updated_at, paused_until) "
            "VALUES (1, 'facebook', '9', 1, 1, 1, 1234567890.123)"))
        conn.execute(sa.text("INSERT INTO facts (contact_id, text, created_at) VALUES (1, 'likes tea', 1)"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        # Same external_id on another platform is now a different message.
        conn.execute(sa.text(
            "INSERT INTO events (created_at, updated_at, platform, channel, external_id, status) "
            "VALUES (2, 2, 'instagram', 'dm', 'same-id', 'sent')"))
        rows = conn.execute(sa.text("SELECT platform, send_at FROM events ORDER BY id")).all()
        assert [r[0] for r in rows] == ["facebook", "instagram"]
        assert rows[0][1] == pytest.approx(1234567890.123)
        insp = sa.inspect(conn)
        send_at = next(c for c in insp.get_columns("events") if c["name"] == "send_at")
        paused = next(c for c in insp.get_columns("contacts") if c["name"] == "paused_until")
        assert isinstance(send_at["type"], sa.Double)
        assert isinstance(paused["type"], sa.Double)
        assert conn.execute(sa.text("SELECT text FROM facts WHERE contact_id = 1")).scalar() == "likes tea"
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO events (created_at, updated_at, platform, channel, external_id, status) "
                "VALUES (3, 3, 'facebook', 'dm', 'same-id', 'sent')"))
    engine.dispose()


def test_proactive_refresh_is_throttled(client, monkeypatch):
    db.touch_contact("facebook", "9", "Nusrat")
    calls = []
    monkeypatch.setattr(agent, "ask_json",
                        lambda *a, **k: calls.append(k) or proactive.Suggestions(suggestions=[]))
    proactive.suggest(refresh=True)
    proactive.suggest(refresh=True)  # client retry / double refresh: cache, no second LLM call
    assert len(calls) == 1 and calls[0].get("max_retries") == 0


def test_paused_waiting_reply_shows_no_seen_or_typing(client, calls):
    contact = db.touch_contact("facebook", "999", "Friend")
    db.update_contact(contact["id"], paused_until=time.time() + 3600)
    ev = _event(status=db.WAITING, send_at=time.time() + 60)
    app_module._signals[ev["id"]] = {"seen_at": 0, "typing_at": 0, "seen": False}
    try:
        assert app_module._signals_due(time.time()) == []
    finally:
        app_module._signals.pop(ev["id"], None)


def test_non_ascii_login_and_verify_token_are_not_500(client):
    r = client.post("/api/login", json={"username": "অ্যাডমিন", "password": "nope"})
    assert r.status_code == 401
    r = client.get("/webhook", params={"hub.mode": "subscribe",
                                        "hub.verify_token": "টোকেন", "hub.challenge": "42"})
    assert r.status_code == 403


def test_editing_pending_post_returns_it_to_draft(client):
    _login(client)
    post = client.post("/api/posts", json={"text": "hello"}).json()
    assert client.post(f"/api/posts/{post['id']}/submit").json()["status"] == "pending"
    edited = client.patch(f"/api/posts/{post['id']}", json={"text": "hello v2"}).json()
    assert edited["status"] == "draft" and edited["text"] == "hello v2"


def test_telegram_stale_approve_button_cannot_publish_draft(client, monkeypatch):
    import telegram_bot
    published = []
    monkeypatch.setattr(fb_client, "publish_post", lambda *a: published.append(a) or "fb1")
    post = db.create_post(text="hi", status=db.POST_DRAFT, created_by="admin")
    answers = []
    telegram_bot._on_post_callback("pa", post["id"], {}, lambda *a, **k: answers.append(a))
    assert published == [] and answers and "no longer awaiting" in answers[0][0]
    # Discard is CAS-guarded too: a draft is already handled.
    answers.clear()
    telegram_bot._on_post_callback("pd", post["id"], {}, lambda *a, **k: answers.append(a))
    assert answers and "Already handled" in answers[0][0]
