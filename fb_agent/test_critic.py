"""Phase 3 self-check critic (roadmap steps 3.2-3.4): deterministic flags,
one-revision LLM loop, daily cap, autonomy integration, dashboard data and
shadow-pair eval export. Fake LLMs only; no network.

Flag `critic_enabled` defaults off: flag-off parity is pinned first.
"""
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import agent
import auth
import app as app_module
import autonomy
import connectors.facebook as facebook_connector
import critic
import db
import jobs
from agent import Decision
from evals import shadow as shadow_evals


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    db.init(":memory:")
    monkeypatch.setattr(jobs, "inline", True)
    yield


def _enable(scope="personal_dm", cap=50):
    db.set_setting("critic_enabled", "true")
    db.set_setting("critic_scope", scope)
    db.set_setting("critic_daily_cap", str(cap))


def _verdict(verdict, revised=""):
    return SimpleNamespace(verdict=verdict, revised_reply=revised, reason="test")


# --- deterministic critic (3.2) -------------------------------------------------

def test_screenshot_repeat_and_register_slip_caught():
    history = [("them", "Kemon acho?"), ("me", "valo achi, tui?")]
    flags = critic.deterministic_flags("valo achi, tui?", "Aito valo, ki koroc", history)
    assert [f.code for f in flags] == ["repeat_question", "register_mismatch"]


def test_good_tumi_reply_untouched():
    flags = critic.deterministic_flags(
        "valo achi 😄 tumi kemon acho, din kemon gelo?", "kemon acho?", [])
    assert flags == []


def test_commitment_is_hard_and_holding_reply_is_clean():
    plan = critic.deterministic_flags("ha, kal 5tay dekha kori, ashbo", "kal dekha korbi?", [])
    money = critic.deterministic_flags("taka pathiye dibo bkash e", "2000 taka dhar de", [])
    assert [(f.code, f.hard) for f in plan] == [("commitment", True)]
    assert [(f.code, f.hard) for f in money] == [("commitment", True)]
    holding = critic.deterministic_flags(
        "valo idea, dekhi, ektu pore confirm kori", "kal dekha korbi?", [])
    assert holding == []


def test_banned_question_count_and_length():
    flags = critic.deterministic_flags(
        "How can I help you? Feel free to ask, is there anything else?", "hey", [])
    assert {f.code for f in flags} == {"banned_phrases", "question_count"}
    long_flags = critic.deterministic_flags("x " * 200, "ki korcho?", [])
    assert "too_long" in [f.code for f in long_flags]


def test_fact_contradiction_and_unconfirmed_fact():
    facts = [
        {"id": 1, "text": "Exam rescheduled to 27 December", "kind": "event",
         "event_date": "2026-12-27", "confidence": "high"},
        {"id": 2, "text": "Maybe a Cox's Bazar trip in December", "kind": "loop",
         "confidence": "medium"},
    ]
    wrong_date = critic.deterministic_flags("tor exam 20 tarikh", "exam kobe?", [], facts=facts)
    assert [f.code for f in wrong_date] == ["fact_contradiction"]
    asserted = critic.deterministic_flags(
        "December e Cox's Bazar trip confirm, moja hobe", "plan ki?", [], facts=facts)
    assert [f.code for f in asserted] == ["unconfirmed_fact"]
    hedged = critic.deterministic_flags(
        "Cox's Bazar jawar kotha chilo naki December e, confirm hoise?", "plan ki?", [], facts=facts)
    assert hedged == []


# --- LLM critic loop (3.3) --------------------------------------------------------

def test_llm_revision_once_then_sent():
    calls = []

    def ask(system, content, schema, **kw):
        calls.append(content)
        return _verdict("revise", "valo achi 😄 tumi kemon acho, din kemon gelo?")

    history = [("them", "Kemon acho?"), ("me", "valo achi, tui?")]
    result = critic.review("valo achi, tui?", "Aito valo, ki koroc", history,
                           ask=ask, reserve=lambda: True)
    assert result.verdict == "revised"
    assert result.reply.startswith("valo achi 😄 tumi")
    assert result.original == "valo achi, tui?"
    assert len(calls) == 1  # exactly one LLM call, one revision


def test_revision_still_failing_escalates_without_looping():
    calls = []

    def ask(system, content, schema, **kw):
        calls.append(1)
        return _verdict("revise", "valo achi, tui ki koros?")  # still tui

    history = [("them", "Kemon acho?"), ("me", "valo achi, tui?")]
    result = critic.review("valo achi, tui?", "Aito valo, ki koroc", history,
                           ask=ask, reserve=lambda: True)
    assert result.verdict == "escalate"
    assert result.reply == "valo achi, tui?"  # original draft attached
    assert len(calls) == 1


def test_hard_commitment_escalates_without_llm_call():
    def ask(*a, **k):
        raise AssertionError("LLM critic must not run for hard flags")

    result = critic.review("kal dekha kori, ashbo", "kal dekha korbi?", [],
                           ask=ask, reserve=lambda: True)
    assert result.verdict == "escalate" and not result.llm_used


def test_medium_confidence_triggers_llm_and_ok_sends():
    calls = []
    result = critic.review("aito boshe achi, tumi ki korcho?", "ki korcho?", [],
                           confidence="medium",
                           ask=lambda *a, **k: calls.append(1) or _verdict("ok"),
                           reserve=lambda: True)
    assert result.verdict == "ok" and len(calls) == 1
    # High confidence with no flags never calls the LLM.
    result = critic.review("aito boshe achi, tumi ki korcho?", "ki korcho?", [],
                           confidence="high",
                           ask=lambda *a, **k: (_ for _ in ()).throw(AssertionError),
                           reserve=lambda: True)
    assert result.verdict == "ok" and not result.llm_used


def test_cap_and_provider_failure_gating():
    # Cap reached + deterministic flags: held for the owner, no LLM call.
    result = critic.review("valo achi, tui?", "kemon acho?", [],
                           ask=lambda *a, **k: (_ for _ in ()).throw(AssertionError),
                           reserve=lambda: False)
    assert result.verdict == "escalate"
    # Cap reached + medium confidence only: sends as today.
    result = critic.review("aito boshe achi, tumi ki korcho?", "ki korcho?", [],
                           confidence="medium", reserve=lambda: False)
    assert result.verdict == "ok"
    # Provider failure + flags: escalate. Provider failure + medium: send.
    def boom(*a, **k):
        raise agent.LLMError("down")

    assert critic.review("valo achi, tui?", "kemon acho?", [],
                         ask=boom, reserve=lambda: True).verdict == "escalate"
    assert critic.review("aito boshe achi, tumi ki korcho?", "ki korcho?", [],
                         confidence="medium", ask=boom,
                         reserve=lambda: True).verdict == "ok"


def test_daily_cap_counter():
    _enable(cap=2)
    assert critic.reserve_llm_call() is True
    assert critic.reserve_llm_call() is True
    assert critic.reserve_llm_call() is False
    assert critic.llm_calls_today() == 2
    db.set_setting("critic_daily_cap", "0")  # deterministic only
    assert critic.reserve_llm_call() is False


def test_settings_defaults_off_and_save():
    cfg = critic.settings()
    assert cfg == {"critic_enabled": False, "critic_scope": "personal_dm",
                   "critic_daily_cap": 50}
    autonomy.save({"critic_enabled": True, "critic_scope": "dm", "critic_daily_cap": 5})
    cfg = autonomy.settings()
    assert cfg["critic_enabled"] is True and cfg["critic_scope"] == "dm"
    assert cfg["critic_daily_cap"] == 5 and cfg["critic_llm_calls_today"] == 0


def test_autonomy_escalate_verdict_forces_review():
    decision = Decision(action="reply", reply="hi", reason="r", confidence="high")
    ev = {"platform": "facebook", "sender_id": "1"}
    assert autonomy.may_send(decision, "auto", ev)[0] is True
    send, note = autonomy.may_send(decision, "auto", ev, critic_verdict="escalate")
    assert send is False and "self-check" in note
    assert autonomy.may_send(decision, "auto", ev, critic_verdict="revised")[0] is True


# --- app integration ---------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    recorded = []
    monkeypatch.setattr(facebook_connector, "send_message",
                        lambda *a: recorded.append(a))
    monkeypatch.setattr(facebook_connector, "reply_to_comment",
                        lambda *a: recorded.append(a))
    monkeypatch.setattr(facebook_connector, "sender_action", lambda *a: None)
    return recorded


def _process(monkeypatch, decision, text="kemon acho?", channel="dm", sender="999"):
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: decision)
    ev = db.insert_event(platform="facebook", channel=channel,
                         external_id=f"m{time.time_ns()}", sender_id=sender,
                         text=text, status=db.THINKING)
    app_module._process(ev)
    return db.get_event(ev["id"])


def _personal_auto():
    db.set_setting("mode", "auto")
    db.set_setting("scope", "personal")
    db.set_setting("memory_enabled", "false")
    db.set_setting("reply_timing", json.dumps({"enabled": False}))


def test_flag_off_auto_guarantee_deterministic_check_only(monkeypatch, sent):
    # Critic off, but Auto mode guarantees personal-DM replies: the free
    # deterministic boundary check still runs (no LLM critic call), and a
    # clean reply sends exactly as drafted.
    _personal_auto()
    monkeypatch.setattr(agent, "ask_json",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no LLM critic")))
    ev = _process(monkeypatch, Decision(action="reply", reply="valo achi, tui?",
                                        reason="greeting", confidence="high"))
    assert ev["status"] == db.SENT and ev["reply"] == "valo achi, tui?"
    assert ev["critic_verdict"] == "ok" and sent == [("999", "valo achi, tui?")]


def test_critic_revises_before_sending_and_keeps_original(monkeypatch, sent):
    _personal_auto()
    _enable()
    db.touch_contact("facebook", "999", "Rafi")
    # Seed the screenshot history: they write tumi, owner slipped tui once.
    for text, reply in (("Kemon acho?", "valo achi, tui?"),):
        db.insert_event(platform="facebook", channel="dm",
                        external_id=f"old{time.time_ns()}", sender_id="999",
                        text=text, reply=reply, action="reply",
                        status=db.SENT, handled_by="agent")
    monkeypatch.setattr(agent, "ask_json", lambda *a, **k: _verdict(
        "revise", "valo achi 😄 tumi kemon acho, din kemon gelo?"))
    ev = _process(monkeypatch, Decision(action="reply", reply="valo achi, tui?",
                                        reason="greeting", confidence="high"),
                  text="Aito valo, ki koroc")
    assert ev["status"] == db.SENT
    assert ev["reply"].startswith("valo achi 😄 tumi")
    assert ev["draft"] == "valo achi, tui?"  # original kept for shadow
    assert ev["critic_verdict"] == "revised"
    assert json.loads(ev["critic_flags"]) == ["repeat_question", "register_mismatch"]
    assert "Critic revised" in ev["reason"]
    assert sent == [("999", ev["reply"])]
    # A critic revision is not an owner edit pair.
    assert db.edited_events() == []
    assert [e["id"] for e in db.critic_revised_events()] == [ev["id"]]


def test_critic_commitment_bridges_and_sends_in_auto(monkeypatch, sent):
    # Auto guarantee: a commitment draft is never sent as-is and never held
    # as a draft either — it is answered non-committally and sent.
    _personal_auto()
    _enable()
    monkeypatch.setattr(agent, "ask_json",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("provider down")))
    ev = _process(monkeypatch, Decision(action="reply", reply="ha kal 5tay dekha kori, ashbo",
                                        reason="plan", confidence="high"),
                  text="kal dekha korbi?")
    assert ev["status"] in (db.SENT, db.FOLLOW_UP) and sent
    assert "dekha kori, ashbo" not in ev["reply"]
    assert "confirm kori" in ev["reply"]
    assert ev["critic_verdict"] == "revised"
    assert json.loads(ev["critic_flags"]) == ["commitment"]


def test_critic_skips_review_mode_and_comments(monkeypatch, sent):
    _personal_auto()
    _enable()  # personal_dm scope
    monkeypatch.setattr(agent, "ask_json",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no critic")))
    db.set_setting("mode", "review")
    ev = _process(monkeypatch, Decision(action="reply", reply="valo achi, tui?",
                                        reason="g", confidence="high"))
    assert ev["status"] == db.DRAFT and ev["critic_verdict"] is None
    db.set_setting("mode", "auto")
    ev = _process(monkeypatch, Decision(action="reply", reply="valo achi, tui?",
                                        reason="g", confidence="high"),
                  channel="comment", sender="555")
    assert ev["status"] == db.SENT and ev["critic_verdict"] is None


def test_stats_critic_catch_rate():
    for verdict in ("ok", "ok", "revised", "escalate"):
        db.insert_event(platform="facebook", channel="dm",
                        external_id=f"s{time.time_ns()}", sender_id="1", text="hi",
                        reply="hello", status=db.SENT, critic_verdict=verdict)
    stats = db.stats()
    assert stats["critic_24h"] == {"checked": 4, "revised": 1, "escalated": 1,
                                   "catch_rate": 0.5}


# --- shadow export (3.4) -------------------------------------------------------------

def test_shadow_scenario_from_owner_edit():
    ev = {"id": 7, "channel": "dm", "text": "kemon acho?", "draft": "valo achi, tui?",
          "reply": "valo achi, tumi kemon acho?"}
    scenario = shadow_evals.scenario_from_event(ev, [("them", "hey")])
    assert scenario["id"] == "shadow_7"
    assert scenario["example_bad"] == "valo achi, tui?"
    assert scenario["example_good"] == "valo achi, tumi kemon acho?"
    assert "register_mismatch" in scenario["critic_flags"]
    assert shadow_evals.scenario_from_event({**ev, "draft": ev["reply"]}) is None


def test_shadow_export_endpoint(monkeypatch):
    # Pin auth settings like test_app's client fixture: other test modules
    # may have mutated the shared settings object earlier in the session.
    import os
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash",
                        os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "database_path", ":memory:")
    monkeypatch.setattr(app_module.settings, "database_url", "")
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    auth._failures.clear()
    # Insert inside the client context: app lifespan re-inits the
    # in-memory test database on startup.
    with TestClient(app_module.app) as client:
        login = client.post("/api/login", json={"username": "admin",
                                                "password": "correct horse battery"})
        assert login.status_code == 200
        _personal_auto()
        _enable()
        # One owner-edited pair and one critic-revised pair.
        db.insert_event(platform="facebook", channel="dm", external_id="e1", sender_id="1",
                        text="kemon acho?", reply="valo achi, tumi?", draft="valo achi, tui?",
                        action="reply", status=db.SENT, handled_by="admin")
        db.insert_event(platform="facebook", channel="dm", external_id="e2", sender_id="2",
                        text="ki korcho?", reply="aito boshe, tumi?", draft="how can i help you?",
                        action="reply", status=db.SENT, handled_by="agent",
                        critic_verdict="revised", critic_flags='["banned_phrases"]')
        body = client.get("/api/shadow/export").json()
    assert [s["tags"] for s in body["scenarios"]] == [["shadow", "owner-edited"],
                                                      ["shadow", "critic-revised"]]
    assert "Review" in body["note"]


# --- migration 0015 --------------------------------------------------------------------

def test_migration_0015_adds_critic_columns(tmp_path):
    from alembic import command
    from alembic.config import Config
    import sqlalchemy as sa

    path = tmp_path / "old.db"
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(db.__file__).parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0014")
        conn.execute(sa.text(
            "INSERT INTO events (created_at, updated_at, platform, channel, external_id,"
            " text, status) VALUES (1, 1, 'facebook', 'dm', 'm1', 'hi', 'sent')"))
    engine.dispose()
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    engine.dispose()
    conn = sqlite3.connect(path)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
    assert {"critic_verdict", "critic_flags"} <= columns
    assert conn.execute("SELECT critic_verdict FROM events").fetchone()[0] is None
    assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0015"
