"""Memory 2.0 (roadmap Phase 2): structured facts, open loops, recall.

Flag `memory2_enabled` defaults off; these tests pin both sides — flag-off
parity with the old memory, and flag-on extraction/supersede/selection/
recall/scheduler behaviour with fake LLMs (no network).
"""
import datetime
import json
import os
import sqlite3
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import agent
import app as app_module
import db
import memory
import proactive
import timing

DHAKA = ZoneInfo("Asia/Dhaka")


@pytest.fixture(autouse=True)
def fresh_db():
    db.init(":memory:")
    yield


def _contact(sender="42", name="Rafi", relationship="friend"):
    c = db.touch_contact("facebook", sender, name)
    if relationship:
        db.update_contact(c["id"], relationship=relationship)
    return db.get_contact(c["id"])


def _event(sender="42", text="kal amar interview", reply="best of luck!", **kw):
    return db.insert_event(platform="facebook", channel="dm",
                           external_id=f"m{time.time_ns()}", sender_id=sender,
                           text=text, reply=reply, status=db.SENT, **kw)


def _enable():
    db.set_setting("memory2_enabled", "true")


def _fake_memory(monkeypatch, result, capture=None):
    def fake(system, content, schema, **kw):
        if capture is not None:
            capture.update(system=system, content=content, schema=schema)
        return result
    monkeypatch.setattr(agent, "ask_json", fake)


def _due_on(day_offset=0, hour=18):
    day = timing.today_local() + datetime.timedelta(days=day_offset)
    return datetime.datetime.combine(day, datetime.time(hour), DHAKA).timestamp(), day


# --- migration 0014 -----------------------------------------------------------

def test_migration_0014_upgrades_existing_facts(tmp_path):
    """A database at 0013 with fact rows upgrades in place: rows kept,
    structured columns defaulted (kind=fact, status=active, confidence=high)."""
    from alembic import command
    from alembic.config import Config
    import sqlalchemy as sa

    path = tmp_path / "old.db"
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(db.__file__).parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0013")
    engine.dispose()
    raw = sqlite3.connect(path)
    raw.execute("INSERT INTO contacts (platform, sender_id, name, first_seen, last_seen,"
                " message_count, updated_at) VALUES ('facebook','42','Rafi',1,1,1,1)")
    raw.execute("INSERT INTO facts (contact_id, text, created_at) VALUES (1, 'Likes cha', 1000)")
    raw.commit()
    raw.close()

    db.init(str(path))  # upgrades to head on startup, like production
    facts = db.list_facts(1)
    assert len(facts) == 1 and facts[0]["text"] == "Likes cha"
    assert facts[0]["kind"] == "fact" and facts[0]["status"] == "active"
    assert facts[0]["confidence"] == "high"
    assert facts[0]["event_date"] is None and facts[0]["due_at"] is None
    assert facts[0]["superseded_by"] is None
    head = sqlite3.connect(path).execute("SELECT version_num FROM alembic_version").fetchone()[0]
    assert head == "0015"  # Phase 3 critic columns stack on 0014


# --- flag-off parity ------------------------------------------------------------

def test_flag_off_context_is_the_old_format():
    c = _contact()
    db.add_facts(c["id"], ["Likes cha", "Ordered the blue shirt"])
    ctx = memory.context_for("facebook", "42", "dm", incoming_text="cha khaba?")
    assert "Facts:\n- Ordered the blue shirt (" in ctx
    assert "- Likes cha (" in ctx
    assert "Today:" not in ctx and "recalled_conversation" not in ctx
    assert memory.context_for("facebook", "42", "comment") == ""


def test_flag_off_extraction_uses_legacy_schema(monkeypatch):
    c = _contact()
    capture = {}
    _fake_memory(monkeypatch, memory.MemoryUpdate(
        summary="A friend.", new_facts=["Has an exam on 20 December"]), capture)
    memory.update_after(_event(text="20 tarikh amar exam"))
    assert capture["schema"] is memory.MemoryUpdate
    facts = db.list_facts(c["id"])
    assert [f["text"] for f in facts] == ["Has an exam on 20 December"]
    assert facts[0]["kind"] == "fact" and facts[0]["due_at"] is None
    assert proactive.draft_due_loops() == []  # scheduler is a no-op when off


# --- structured extraction -------------------------------------------------------

def test_structured_extraction_resolves_dates_and_due(monkeypatch):
    _enable()
    c = _contact()
    today = timing.today_local()
    exam = today + datetime.timedelta(days=3)
    follow = exam + datetime.timedelta(days=1)
    capture = {}
    _fake_memory(monkeypatch, memory.MemoryUpdateV2(summary="A friend.", new_facts=[
        memory.StructuredFact(text=f"Exam on {exam.isoformat()}", kind="event",
                              event_date=exam.isoformat(), follow_up_on=follow.isoformat(),
                              confidence="high"),
    ]), capture)
    # Transcript from a voice note (Phase 1 media_text) feeds extraction too.
    memory.update_after(_event(text="[voice message]", media_text="tin din por amar exam ache",
                               media_kind="audio", media_status="ok"))
    assert capture["schema"] is memory.MemoryUpdateV2
    assert "tin din por amar exam ache" in capture["content"]
    assert f"Today: {today.isoformat()}" in capture["content"]
    fact = db.list_facts(c["id"])[0]
    assert fact["kind"] == "event" and fact["event_date"] == exam.isoformat()
    expected_due = datetime.datetime.combine(follow, datetime.time(18), DHAKA).timestamp()
    assert fact["due_at"] == expected_due  # evening after, Asia/Dhaka


def test_undated_promise_gets_a_follow_up(monkeypatch):
    _enable()
    c = _contact()
    _fake_memory(monkeypatch, memory.MemoryUpdateV2(summary="s", new_facts=[
        memory.StructuredFact(text="Said they will report back about the job (janabo)",
                              kind="promise")]))
    memory.update_after(_event(text="job er bepare janabo"))
    fact = db.list_facts(c["id"])[0]
    expected, _ = _due_on(day_offset=2)
    assert fact["due_at"] == expected


def test_correction_supersedes_explicitly_and_by_contradiction(monkeypatch):
    _enable()
    c = _contact()
    today = timing.today_local()
    d20, d27 = today + datetime.timedelta(days=5), today + datetime.timedelta(days=12)
    old_id = db.add_facts(c["id"], [{"text": f"Exam on {d20.isoformat()}", "kind": "event",
                                     "event_date": d20.isoformat()}])[0]
    # Explicit supersedes_id from the model.
    _fake_memory(monkeypatch, memory.MemoryUpdateV2(summary="s", new_facts=[
        memory.StructuredFact(text=f"Exam rescheduled to {d27.isoformat()}", kind="event",
                              event_date=d27.isoformat(), supersedes_id=old_id)]))
    memory.update_after(_event(text="exam pichiye gelo"))
    old = db.get_fact(c["id"], old_id)
    assert old["status"] == "superseded" and old["superseded_by"] is not None
    assert db.list_facts(c["id"], status="active")[0]["event_date"] == d27.isoformat()

    # No supersedes_id, but same kind + similar text + different date.
    d30 = d27 + datetime.timedelta(days=3)
    _fake_memory(monkeypatch, memory.MemoryUpdateV2(summary="s", new_facts=[
        memory.StructuredFact(text=f"Exam on {d30.isoformat()} now", kind="event",
                              event_date=d30.isoformat())]))
    memory.update_after(_event(text="exam abar pichailo"))
    active = db.list_facts(c["id"], status="active")
    assert len(active) == 1 and active[0]["event_date"] == d30.isoformat()


def test_dedupe_sensitive_and_closed_loops(monkeypatch):
    _enable()
    c = _contact()
    loop_id = db.add_facts(c["id"], [{"text": "Interview result pending", "kind": "loop",
                                      "due_at": time.time() - 60}])[0]
    db.add_facts(c["id"], ["Likes cha without sugar every morning"])
    _fake_memory(monkeypatch, memory.MemoryUpdateV2(
        summary="s",
        new_facts=[
            memory.StructuredFact(text="Likes cha without sugar every morning", kind="preference"),
            memory.StructuredFact(text="Card number 1234 5678 9012 3456", kind="fact"),
            memory.StructuredFact(text="Maybe moving abroad someday", kind="fact",
                                  event_date="not-a-date", confidence="high"),
        ],
        closed_fact_ids=[loop_id, 99999]))
    memory.update_after(_event(text="interview valo hoise, result janailam"))
    texts = [f["text"] for f in db.list_facts(c["id"], status="active")]
    assert texts.count("Likes cha without sugar every morning") == 1  # deduped
    assert not any("1234" in t for t in texts)                        # sensitive dropped
    maybe = [f for f in db.list_facts(c["id"]) if "abroad" in f["text"]][0]
    assert maybe["event_date"] is None and maybe["confidence"] == "low"  # bad date downgraded
    assert db.get_fact(c["id"], loop_id)["status"] == "done"          # loop closed


# --- prompt selection + confidence gating ---------------------------------------

def test_selection_relevant_old_fact_and_pinning_and_low_confidence():
    _enable()
    c = _contact()
    db.add_facts(c["id"], [{"text": "Call them 'boss' — inside joke nickname", "kind": "nickname"}])
    db.add_facts(c["id"], [{"text": "Exam preparation for the BCS written test in December",
                            "kind": "event"}])
    db.add_facts(c["id"], [{"text": "Secretly engaged maybe", "kind": "fact", "confidence": "low"}])
    db.add_facts(c["id"], [{"text": "Probably likes biryani", "kind": "preference",
                            "confidence": "medium"}])
    for i in range(15):  # recent irrelevant facts would fill the old top-12
        db.add_facts(c["id"], [f"Random recent note number {i} about weather"])
    ctx = memory.context_for("facebook", "42", "dm",
                             incoming_text="BCS written exam er preparation kemon choltese? biryani khaba naki?")
    assert "boss" in ctx                       # nickname pinned
    assert "BCS written test" in ctx           # relevant old fact selected
    assert "engaged" not in ctx                # low confidence never asserted
    assert "unconfirmed" in ctx and "biryani" in ctx  # medium labelled
    assert ctx.count("\n- [") <= memory.MAX_FACTS_IN_PROMPT
    assert memory.context_for("facebook", "42", "comment", incoming_text="exam?") == ""


def test_due_soon_loop_is_pinned():
    _enable()
    c = _contact()
    db.add_facts(c["id"], [{"text": "Interview tomorrow at the bank", "kind": "event",
                            "due_at": time.time() + 86400}])
    for i in range(15):
        db.add_facts(c["id"], [f"Filler fact {i}"])
    ctx = memory.context_for("facebook", "42", "dm", incoming_text="ki khobor")
    assert "Interview tomorrow" in ctx and "follow up from" in ctx


# --- episodic recall --------------------------------------------------------------

def _seed_history(c, sender="42"):
    old = time.time() - 60 * 86400
    ev = db.insert_event(platform="facebook", channel="dm", external_id="old1",
                         sender_id=sender, text="December e Cox's Bazar jabo plan korechi bondhuder sathe",
                         reply="wah, amakeo niye jais!", status=db.SENT)
    db.update_event(ev["id"], created_at=old)
    for i in range(10):  # recent chatter pushes the old exchange out of history
        db.insert_event(platform="facebook", channel="dm", external_id=f"recent{i}",
                        sender_id=sender, text=f"ajker khobor {i}", reply="accha",
                        status=db.SENT)


def test_recall_past_reference_and_bounded():
    _enable()
    c = _contact()
    _seed_history(c)
    snippets = memory.recall(c, "ager bar bolchili Cox's Bazar jabi December e, plan ki ekhono ase?")
    assert snippets and "Cox's Bazar" in snippets[0]["them"]
    assert snippets[0]["date"] == timing.now_local(time.time() - 60 * 86400).date().isoformat()
    ctx = memory.context_for("facebook", "42", "dm",
                             incoming_text="ager bar bolchili Cox's Bazar jabi, plan ki ase?")
    assert "<recalled_conversation>" in ctx and "Cox's Bazar" in ctx
    plain = memory.context_for("facebook", "42", "dm", incoming_text="kemon acho?")
    assert "<recalled_conversation>" not in plain  # no token cost on ordinary chats


# --- follow-up scheduler ------------------------------------------------------------

def _due_loop(c, text="Exam was yesterday", confidence="high", due=None):
    return db.add_facts(c["id"], [{"text": text, "kind": "event", "confidence": confidence,
                                   "due_at": due if due is not None else time.time() - 3600}])[0]


def _fake_draft(monkeypatch, text="exam kemon hoilo re?"):
    monkeypatch.setattr(agent, "ask_json",
                        lambda *a, **k: proactive.FollowUpDraft(draft=text))


def test_due_loop_drafts_once_never_sends(monkeypatch):
    _enable()
    c = _contact()
    fact_id = _due_loop(c, confidence="low")
    _fake_draft(monkeypatch)
    created = proactive.draft_due_loops()
    assert len(created) == 1
    ev = created[0]
    assert ev["status"] == db.DRAFT and ev["reply"] == "exam kemon hoilo re?"
    assert ev["external_id"] == f"proactive:loop:{fact_id}"
    assert "check the date" in ev["reason"]  # low-confidence warning for the owner
    assert db.get_fact(c["id"], fact_id)["status"] == "done"
    assert proactive.draft_due_loops() == []  # never twice


def test_paused_sleep_and_open_draft_defer(monkeypatch):
    _enable()
    c = _contact()
    fact_id = _due_loop(c)
    _fake_draft(monkeypatch)
    db.update_contact(c["id"], paused_until=time.time() + 86400)
    assert proactive.draft_due_loops() == []
    assert db.get_fact(c["id"], fact_id)["status"] == "active"  # waits, not lost
    db.update_contact(c["id"], paused_until=None)
    # Sleep hours: 03:00 Dhaka inside a 01:00-08:00 window.
    db.set_setting("reply_timing", json.dumps(
        {"sleep_enabled": True, "sleep_start": "01:00", "sleep_end": "08:00"}))
    night = datetime.datetime.combine(timing.today_local(), datetime.time(3), DHAKA).timestamp()
    assert proactive.draft_due_loops(now=night) == []
    db.set_setting("reply_timing", json.dumps({"sleep_enabled": False}))
    # An unrelated open proactive draft defers the loop (one draft per person).
    proactive.accept(c["id"], "onno ekta draft")
    assert proactive.draft_due_loops() == []
    assert db.get_fact(c["id"], fact_id)["status"] == "active"


def test_stale_loop_expires_and_rate_limit(monkeypatch):
    _enable()
    c = _contact()
    stale = _due_loop(c, due=time.time() - 20 * 86400)
    _fake_draft(monkeypatch)
    assert proactive.draft_due_loops() == []
    assert db.get_fact(c["id"], stale)["status"] == "expired"

    for i in range(7):
        person = _contact(sender=f"s{i}", name=f"P{i}")
        _due_loop(person)
    created = proactive.draft_due_loops()
    assert len(created) == proactive.MAX_LOOP_DRAFTS_PER_RUN


def test_scheduler_respects_memory_toggle(monkeypatch):
    _enable()
    db.set_setting("memory_enabled", "false")
    c = _contact()
    _due_loop(c)
    _fake_draft(monkeypatch)
    assert proactive.draft_due_loops() == []


def test_suggest_puts_due_loops_first_and_dismiss_closes(monkeypatch):
    _enable()
    c = _contact()
    fact_id = _due_loop(c)
    capture = {}

    def fake(system, content, schema, **kw):
        capture["content"] = content
        return proactive.Suggestions(suggestions=[
            proactive.Suggestion(contact_id=c["id"], occasion="Exam follow-up due",
                                 draft="exam kemon hoilo?")])
    monkeypatch.setattr(agent, "ask_json", fake)
    out = proactive.suggest(refresh=True)
    assert "<due_follow_ups>" in capture["content"]
    assert out["suggestions"][0]["fact_id"] == fact_id
    proactive.dismiss(c["id"], fact_id)
    assert db.get_fact(c["id"], fact_id)["status"] == "done"


def test_due_epoch_uses_agent_timezone(monkeypatch):
    day = datetime.date(2026, 12, 21)
    dhaka = memory.due_epoch(day)  # default Asia/Dhaka = UTC+6 -> 12:00 UTC
    assert datetime.datetime.fromtimestamp(dhaka, datetime.timezone.utc).hour == 12
    monkeypatch.setenv("AGENT_TIMEZONE", "America/New_York")
    ny = memory.due_epoch(day)
    assert ny != dhaka
    assert datetime.datetime.fromtimestamp(ny, ZoneInfo("America/New_York")).hour == 18


# --- retention / forget --------------------------------------------------------------

def test_purge_and_forget_cover_structured_facts():
    stale = _contact(sender="old", name="Old")
    _due_loop(stale)
    db.update_contact(stale["id"], notes="")
    with db._tx() as conn:  # backdate last_seen beyond retention
        import sqlalchemy as sa
        conn.execute(sa.update(db.contacts).where(db.contacts.c.id == stale["id"])
                     .values(last_seen=time.time() - 90 * 86400))
    db.purge_older_than(30)
    assert db.get_contact(stale["id"]) is None
    assert db.list_facts(stale["id"]) == []

    c = _contact(sender="gone", name="Gone")
    a = db.add_facts(c["id"], ["Old exam date"])[0]
    b = db.add_facts(c["id"], ["New exam date"])[0]
    db.transition_fact(a, "active", status="superseded", superseded_by=b)
    assert db.delete_fact(c["id"], b)  # dangling superseded_by is cleared
    assert db.get_fact(c["id"], a)["superseded_by"] is None
    assert db.delete_contact(c["id"])
    assert db.list_facts(c["id"]) == []


# --- API: owner control ----------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    with TestClient(app_module.app) as cl:
        db.clear_all()
        yield cl


def test_api_fact_edit_dismiss_and_toggle(client):
    assert client.post("/api/login", json={"username": "admin",
                                           "password": "correct horse battery"}).status_code == 200
    c = _contact()
    fact_id = _due_loop(c)
    # Toggle defaults off, owner can turn Memory 2.0 on.
    assert client.get("/api/assistant").json()["memory2_enabled"] is False
    assert client.put("/api/assistant", json={"memory2_enabled": True}).json()["memory2_enabled"] is True
    # Edit structured fields; explicit null clears the follow-up.
    r = client.patch(f"/api/people/{c['id']}/facts/{fact_id}",
                     json={"kind": "loop", "event_date": "2026-12-20", "due_at": None,
                           "confidence": "medium"})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "loop" and r.json()["due_at"] is None
    assert client.patch(f"/api/people/{c['id']}/facts/{fact_id}",
                        json={"event_date": "20-12-2026"}).status_code == 400
    assert client.patch(f"/api/people/{c['id']}/facts/99999",
                        json={"text": "x"}).status_code == 404
    # Dismiss closes the loop; person detail carries structured fields.
    r = client.post(f"/api/people/{c['id']}/facts/{fact_id}/dismiss")
    assert r.json()["status"] == "done"
    detail = client.get(f"/api/people/{c['id']}").json()
    assert detail["facts"][0]["kind"] == "loop"
