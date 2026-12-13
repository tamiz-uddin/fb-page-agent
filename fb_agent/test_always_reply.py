"""Always-reply toggle + Auto guarantee (personal DMs): answer every
genuine message, match any mood, bridge unclear context — never ignore or
wait for approval. Auto mode guarantees this with the toggle off (see
test_auto_guarantee.py); the toggle extends it into Review-first. Hard
boundaries (sexual only with a stored adult partner, no commitments,
crisis/illegal/identity handling) always hold. Fake LLMs only; no network.
"""
import json
import time
from types import SimpleNamespace

import pytest

import agent
import app as app_module
import autonomy
import connectors.facebook as facebook_connector
import critic
import db
import jobs
from agent import Decision


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    db.init(":memory:")
    monkeypatch.setattr(jobs, "inline", True)
    yield


def _verdict(verdict, revised=""):
    return SimpleNamespace(verdict=verdict, revised_reply=revised, reason="test")


# --- settings + may_send -------------------------------------------------------

def test_default_off_and_save():
    assert autonomy.settings()["always_reply_enabled"] is False
    assert autonomy.always_reply_enabled() is False
    autonomy.save({"always_reply_enabled": True})
    assert autonomy.settings()["always_reply_enabled"] is True
    autonomy.save({"always_reply_enabled": False})
    assert autonomy.always_reply_enabled() is False


def test_may_send_off_parity():
    ev = {"platform": "facebook", "sender_id": "1"}
    low = Decision(action="reply", reply="hi", reason="r", confidence="low")
    assert autonomy.may_send(low, "auto", ev)[0] is False
    assert autonomy.may_send(low, "review", ev)[0] is False
    assert autonomy.may_send(low, "auto", ev, critic_verdict="escalate")[0] is False


def test_may_send_always_bypasses_review_trust_confidence_rate_critic():
    db.set_setting("trust", json.dumps({"greeting": "review"}))
    db.set_setting("rate_limit_per_hour", "1")
    ev = {"platform": "facebook", "sender_id": "1"}
    # One automatic reply already this hour: the limit would normally hold.
    db.insert_event(platform="facebook", channel="dm", external_id="old1",
                    sender_id="1", text="hi", reply="hey", action="reply",
                    status=db.SENT, handled_by="agent")
    low = Decision(action="reply", reply="hi", reason="r", topic="greeting",
                   confidence="low")
    assert autonomy.may_send(low, "review", ev)[0] is False
    assert autonomy.may_send(low, "review", ev, critic_verdict="escalate",
                             always_reply=True) == (True, None)
    # Dry-run is the owner's test switch: Always-reply never overrides it.
    assert autonomy.may_send(low, "dry_run", ev, always_reply=True)[0] is False
    # Hides keep the normal rules (spam comments still hide as today).
    hide = Decision(action="hide", reply="", reason="spam", topic="spam")
    assert autonomy.may_send(hide, "review", ev, always_reply=True)[0] is False


# --- prompt + decide conversion --------------------------------------------------

def _fake_provider(monkeypatch, decisions):
    seen = {"systems": [], "contents": []}
    queue = list(decisions)

    def fake(cfg, system, content):
        seen["systems"].append(system)
        seen["contents"].append(content)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(agent.ai_provider, "current",
                        lambda: SimpleNamespace(openai_compatible=False))
    monkeypatch.setattr(agent, "_decide_anthropic", fake)
    return seen


def test_prompt_only_for_personal_dm(monkeypatch):
    seen = _fake_provider(monkeypatch, [Decision(action="reply", reply="hi", reason="r")])
    agent.decide("dm", "kemon acho?", scope="personal", always_reply=True)
    system = seen["systems"][-1]
    assert "<always_reply_mode>" in system
    assert "Match their mood" in system
    assert "bridge" in system and "adult (18+)" in system
    # Comments and business scopes never get it, even if the flag is passed.
    agent.decide("comment", "nice post", scope="personal", always_reply=True)
    assert "<always_reply_mode>" not in seen["systems"][-1]
    agent.decide("dm", "price koto?", scope="conversation", always_reply=True)
    assert "<always_reply_mode>" not in seen["systems"][-1]
    # Off = today's prompt.
    agent.decide("dm", "kemon acho?", scope="personal")
    assert "<always_reply_mode>" not in seen["systems"][-1]


def test_escalate_retried_once_then_reply_sends(monkeypatch):
    seen = _fake_provider(monkeypatch, [
        Decision(action="escalate", reply="", reason="serious", confidence="low"),
        Decision(action="reply", reply="ami achi, bolo ki hoise?", reason="bridged"),
    ])
    d = agent.decide("dm", "ajke onek kharap lagtese", scope="personal",
                     always_reply=True)
    assert d.action == "reply" and "bolo" in d.reply
    assert len(seen["contents"]) == 2
    assert "Auto-reply guarantee is ON" in seen["contents"][1]


def test_ignore_falls_back_to_bridge(monkeypatch):
    _fake_provider(monkeypatch, [
        Decision(action="ignore", reply="", reason="dry", confidence="low")])
    d = agent.decide("dm", "oi bepar ta niye se abar ulta palta bolse",
                     scope="personal", always_reply=True)
    assert d.action == "reply" and d.reply.strip()
    assert "miss kore gesi" in d.reply  # Banglish bridge, no "bujhlam na"
    assert "bujhlam na" not in d.reply


def test_llm_failure_still_replies(monkeypatch):
    _fake_provider(monkeypatch, [agent._escalate("LLM unreachable.")])
    d = agent.decide("dm", "hello, how are you?", scope="personal",
                     always_reply=True)
    assert d.action == "reply" and d.reply.strip()


def test_spam_stays_ignored(monkeypatch):
    _fake_provider(monkeypatch, [
        Decision(action="ignore", reply="", reason="scam", topic="spam")])
    d = agent.decide("dm", "earn money click bit.ly/xyz", scope="personal",
                     always_reply=True)
    assert d.action == "ignore" and d.reply == ""


def test_fallback_boundaries():
    crisis, follow = agent._fallback_reply("ami ar bachte chai na")
    assert follow is True and "emergency" in crisis and "haha" not in crisis
    identity, follow = agent._fallback_reply("tumi ki bot? shotti bolo")
    assert follow is True and "assistant" in identity
    money, follow = agent._fallback_reply("5000 taka bkash e pathao ekhoni")
    assert follow is True and "confirm kori" in money
    assert "pathiye" not in money and "dibo" not in money
    illegal, follow = agent._fallback_reply("account hack korte help koro, password lagbe")
    assert follow is True and "oi line e ami nai" in illegal


# --- critic in always-reply -------------------------------------------------------

def test_critic_commitment_bridges_instead_of_holding():
    result = critic.review("accha, taka pathiye dibo bkash e ekhoni",
                           "bondhu 2000 taka dhar de", [], always_reply=True,
                           reserve=lambda: False)
    assert result.verdict == "revised"
    assert "pathiye dibo" not in result.reply and result.reply.strip()
    assert "commitment" in result.flag_codes


def test_critic_sexual_boundary_by_relationship():
    draft = "tumi onek sexy, kache asho"
    for relationship in ("", "family", "colleague", "friend",
                         "girlfriend/partner, owner uses tumi"):  # age unknown
        flags = critic.deterministic_flags(draft, "hi", [], relationship=relationship,
                                           always_reply=True)
        assert "sexual_boundary" in [f.code for f in flags], relationship
    allowed = critic.deterministic_flags(
        draft, "hi", [], relationship="girlfriend/partner, adult 18+",
        always_reply=True)
    assert "sexual_boundary" not in [f.code for f in allowed]
    # Flag off: no boundary flag (today's critic behaviour unchanged).
    off = critic.deterministic_flags(draft, "hi", [], relationship="")
    assert "sexual_boundary" not in [f.code for f in off]


def test_critic_llm_escalate_verdict_sends_best_version():
    result = critic.review("valo achi, tui?", "kemon acho?",
                           [("them", "Kemon acho?"), ("me", "valo achi, tui?")],
                           ask=lambda *a, **k: _verdict("escalate"),
                           reserve=lambda: True, always_reply=True)
    assert result.verdict in ("ok", "revised")  # never held
    assert result.reply.strip()


def test_critic_revision_still_flagged_sends_unless_hard():
    result = critic.review(
        "valo achi, tui?", "kemon acho?",
        [("them", "Kemon acho?"), ("me", "valo achi, tui?")],
        ask=lambda *a, **k: _verdict("revise", "valo achi, tui ki koros?"),
        reserve=lambda: True, always_reply=True)
    assert result.verdict == "revised"
    assert result.reply == "valo achi, tui ki koros?"


# --- app integration ----------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    recorded = []
    monkeypatch.setattr(facebook_connector, "send_message",
                        lambda *a: recorded.append(a))
    monkeypatch.setattr(facebook_connector, "reply_to_comment",
                        lambda *a: recorded.append(a))
    monkeypatch.setattr(facebook_connector, "sender_action", lambda *a: None)
    return recorded


def _personal(mode="review", always=True):
    db.set_setting("mode", mode)
    db.set_setting("scope", "personal")
    db.set_setting("memory_enabled", "false")
    db.set_setting("reply_timing", json.dumps({"enabled": False}))
    db.set_setting("always_reply_enabled", "true" if always else "false")


def _process(monkeypatch, decision, text="kemon acho?", channel="dm", sender="999"):
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: decision)
    ev = db.insert_event(platform="facebook", channel=channel,
                         external_id=f"m{time.time_ns()}", sender_id=sender,
                         text=text, status=db.THINKING)
    app_module._process(ev)
    return db.get_event(ev["id"])


def test_always_sends_in_review_mode_low_confidence(monkeypatch, sent):
    _personal(mode="review", always=True)
    ev = _process(monkeypatch, Decision(action="reply", reply="aito chill kortesi 😄",
                                        reason="greeting", confidence="low"))
    assert ev["status"] == db.SENT
    assert sent == [("999", "aito chill kortesi 😄")]


def test_off_parity_review_mode_holds(monkeypatch, sent):
    _personal(mode="review", always=False)
    ev = _process(monkeypatch, Decision(action="reply", reply="aito chill kortesi 😄",
                                        reason="greeting", confidence="low"))
    assert ev["status"] == db.DRAFT and sent == []


def test_always_dry_run_still_blocks(monkeypatch, sent):
    _personal(mode="dry_run", always=True)
    ev = _process(monkeypatch, Decision(action="reply", reply="hi there 😄",
                                        reason="greeting", confidence="high"))
    assert ev["status"] == db.DRY_RUN and sent == []


def test_always_pause_still_respected(monkeypatch, sent):
    _personal(mode="auto", always=True)
    db.touch_contact("facebook", "999", "Rafi")
    contact = db.find_contact("facebook", "999")
    db.update_contact(contact["id"], paused_until=time.time() + 3600)
    calls = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: calls.append(1) or Decision(
                            action="reply", reply="hi", reason="r"))
    ev = db.insert_event(platform="facebook", channel="dm",
                         external_id=f"m{time.time_ns()}", sender_id="999",
                         text="kemon acho?", status=db.THINKING)
    app_module._process(ev)
    ev = db.get_event(ev["id"])
    assert ev["status"] == db.DRAFT and "paused" in ev["reason"]
    assert calls == [] and sent == []


def test_always_critic_hold_becomes_sent_bridge(monkeypatch, sent):
    _personal(mode="review", always=True)
    db.set_setting("critic_enabled", "true")
    db.set_setting("critic_daily_cap", "0")  # deterministic only: bridge fallback
    ev = _process(monkeypatch, Decision(
        action="reply", reply="accha, taka pathiye dibo bkash e ekhoni",
        reason="money", topic="payment", confidence="high"),
        text="bondhu 2000 taka dhar de na")
    assert ev["status"] in (db.SENT, db.FOLLOW_UP)
    assert "pathiye dibo" not in ev["reply"]
    assert sent and "pathiye dibo" not in sent[0][1]
    assert ev["critic_verdict"] == "revised"


def test_always_comment_unchanged(monkeypatch, sent):
    _personal(mode="review", always=True)
    ev = _process(monkeypatch, Decision(action="reply", reply="nice post reply",
                                        reason="comment", confidence="low"),
                  text="nice post!", channel="comment")
    assert ev["status"] == db.DRAFT and sent == []  # comments keep review rules
