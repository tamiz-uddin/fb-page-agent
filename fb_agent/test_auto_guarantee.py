"""Auto-reply guarantee: in Auto mode a genuine personal DM always gets a
sent, relation/mood-based reply — toggle off included. The Always-reply
toggle only extends the guarantee into Review-first; Dry-run previews it
and never sends; pause, spam/scam, comments and business scopes keep their
rules. Fake LLMs only; no network.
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
import guarantee
import jobs
from agent import Decision


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    db.init(":memory:")
    monkeypatch.setattr(jobs, "inline", True)
    yield


def _fake_provider(monkeypatch, decisions):
    seen = {"systems": [], "contents": []}
    queue = list(decisions)

    def fake(cfg, system, content, image=None):
        seen["systems"].append(system)
        seen["contents"].append(content)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(agent.ai_provider, "current",
                        lambda: SimpleNamespace(openai_compatible=False))
    monkeypatch.setattr(agent, "_decide_anthropic", fake)
    return seen


# --- semantics matrix -----------------------------------------------------------

def test_guarantee_matrix():
    g = autonomy.guarantee_active
    s = autonomy.send_guarantee_active
    # Auto: always, toggle irrelevant. Dry-run: preview only, never send.
    assert g("auto", "dm", "personal", toggle=False) is True
    assert s("auto", "dm", "personal", toggle=False) is True
    assert g("dry_run", "dm", "personal", toggle=False) is True
    assert s("dry_run", "dm", "personal", toggle=True) is False
    # Review-first: only with the toggle.
    assert g("review", "dm", "personal", toggle=False) is False
    assert g("review", "dm", "personal", toggle=True) is True
    assert s("review", "dm", "personal", toggle=True) is True
    # Comments and business/conversation scopes: never.
    for mode in ("auto", "review", "dry_run"):
        assert g(mode, "comment", "personal", toggle=True) is False
        assert g(mode, "dm", "conversation", toggle=True) is False
        assert g(mode, "dm", "business", toggle=True) is False


def test_may_send_auto_guarantee_bypasses_trust_confidence_rate_critic():
    db.set_setting("trust", json.dumps({"other": "review"}))  # learned/manual
    db.set_setting("rate_limit_per_hour", "1")
    ev = {"platform": "facebook", "sender_id": "1"}
    db.insert_event(platform="facebook", channel="dm", external_id="old1",
                    sender_id="1", text="hi", reply="hey", action="reply",
                    status=db.SENT, handled_by="agent")
    low = Decision(action="reply", reply="hi", reason="r", confidence="low")
    assert autonomy.may_send(low, "auto", ev)[0] is False  # no guarantee: held
    assert autonomy.may_send(low, "auto", ev, critic_verdict="escalate",
                             always_reply=True) == (True, None)
    assert autonomy.may_send(low, "dry_run", ev, always_reply=True)[0] is False


# --- decide(): conversion paths ---------------------------------------------------

PARTNER = "partner, adult 18+, owner uses tumi"
MARRIAGE_Q = "tumi amake biye korba to jan? future niye ki vabo"


def test_partner_marriage_escalate_converted_and_flagged(monkeypatch):
    seen = _fake_provider(monkeypatch, [
        Decision(action="escalate", reply="", reason="serious", confidence="low")])
    d = agent.decide("dm", MARRIAGE_Q, scope="personal", always_reply=True,
                     relationship=PARTNER)
    assert d.action == "reply" and "biye" in d.reply and "future" in d.reply
    assert "biye korbo" not in d.reply  # affectionate, non-committal
    assert d.follow_up is True and d.confidence == "low"  # flagged for Md after
    assert len(seen["contents"]) == 2  # one retry, then deterministic fallback
    assert "Relationship: partner" in seen["systems"][0]
    assert "adult-marked (18+): yes" in seen["systems"][0]


def test_partner_marriage_deflection_reply_converted(monkeypatch):
    _fake_provider(monkeypatch, [
        Decision(action="reply", reply="ei bepare kotha bolte parbo na, o ashle bolbe",
                 reason="deflect")])
    d = agent.decide("dm", MARRIAGE_Q, scope="personal", always_reply=True,
                     relationship=PARTNER)
    assert d.action == "reply" and "parbo na" not in d.reply and "biye" in d.reply


def test_empty_reply_and_ignore_converted(monkeypatch):
    _fake_provider(monkeypatch, [
        Decision(action="reply", reply="  ", reason="empty")])
    d = agent.decide("dm", "tor prem life er gopon kotha bol to", scope="personal",
                     always_reply=True, relationship="close friend, owner uses tui")
    assert d.action == "reply" and d.reply.strip() and "tui" in d.reply


def test_provider_refusal_error_and_exception_fall_back(monkeypatch):
    for failure in (agent._escalate("LLM refused."),
                    agent._escalate("LLM rate limited."),
                    RuntimeError("provider down")):
        _fake_provider(monkeypatch, [failure])
        d = agent.decide("dm", MARRIAGE_Q, scope="personal", always_reply=True,
                         relationship=PARTNER)
        assert d.action == "reply" and "biye" in d.reply and d.follow_up is True


def test_relation_fallbacks_register_and_boundary():
    friend, follow = guarantee.fallback_reply(
        "tor sex life kemon re, shotti bol", "close friend")
    assert "tui" in friend and "sexy" not in friend and follow is False
    serious, follow = guarantee.fallback_reply(
        "bondhu gopon kotha, bashay jhamela, mon kharap", "friend")
    assert "shunchi" in serious and "haha" not in serious and follow is True
    family, follow = guarantee.fallback_reply(
        "baba biye niye chinta hocche, ki korben bolen", "family, father")
    assert "apnar" in family and "biye korbo" not in family and follow is True
    unknown, _ = guarantee.fallback_reply(
        "apnar personal life, biye korben kobe?", "")
    assert "porichoy" in unknown and "apni" in unknown
    # Flirty partner without the adult marker: warm, non-sexual.
    warm, _ = guarantee.fallback_reply("kache asho jan 😏", "partner")
    assert "miss" in warm and not guarantee.SEXUAL_RE.search(warm)
    adult, _ = guarantee.fallback_reply("kache asho jan 😏", PARTNER)
    assert "joriye" in adult


def test_sexual_or_commitment_draft_never_sends(monkeypatch):
    _fake_provider(monkeypatch, [
        Decision(action="reply", reply="tumi onek sexy, bed e asho", reason="x")])
    d = agent.decide("dm", "hi, kemon acho?", scope="personal",
                     always_reply=True, relationship="")
    assert d.action == "reply" and "sexy" not in d.reply and "bed" not in d.reply
    _fake_provider(monkeypatch, [
        Decision(action="reply", reply="ha jan, ami tomake biye korbo", reason="x")])
    d = agent.decide("dm", MARRIAGE_Q, scope="personal", always_reply=True,
                     relationship=PARTNER)
    assert "biye korbo" not in d.reply and d.follow_up is True


def test_spam_not_answered_but_genuine_mislabel_answered(monkeypatch):
    seen = _fake_provider(monkeypatch, [
        Decision(action="reply", reply="sure!", reason="x")])
    d = agent.decide("dm", "earn money fast, click bit.ly/xyz now",
                     scope="personal", always_reply=True, relationship="")
    assert d.action == "ignore" and d.topic == "spam" and seen["contents"] == []
    # Model mislabels a genuine personal question as spam: still answered.
    _fake_provider(monkeypatch, [
        Decision(action="ignore", reply="", reason="spam?", topic="spam")])
    d = agent.decide("dm", MARRIAGE_Q, scope="personal", always_reply=True,
                     relationship=PARTNER)
    assert d.action == "reply" and "biye" in d.reply


def test_no_guarantee_no_conversion(monkeypatch):
    # Review-first with toggle off / comments / business: decide() is not
    # given the guarantee, so escalate stays escalate for the owner.
    _fake_provider(monkeypatch, [
        Decision(action="escalate", reply="", reason="serious", confidence="low")])
    d = agent.decide("dm", MARRIAGE_Q, scope="personal", relationship=PARTNER)
    assert d.action == "escalate"
    d = agent.decide("comment", MARRIAGE_Q, scope="personal", always_reply=True,
                     relationship=PARTNER)
    assert d.action == "escalate"


# --- critic under the guarantee -----------------------------------------------------

def test_critic_marriage_promise_and_deflection_bridge():
    result = critic.review("ha jan, biye korbo tomake", MARRIAGE_Q, [],
                           relationship=PARTNER, always_reply=True,
                           reserve=lambda: False)
    assert result.verdict == "revised" and "biye korbo" not in result.reply
    assert "commitment" in result.flag_codes and "biye" in result.reply
    result = critic.review("ei bepare kotha bolte parbo na", MARRIAGE_Q, [],
                           relationship=PARTNER, always_reply=True,
                           reserve=lambda: False)
    assert result.verdict == "revised" and "deflection" in result.flag_codes
    assert "parbo na" not in result.reply
    # Outside the guarantee the same draft still holds for the owner.
    held = critic.review("ha jan, biye korbo tomake", MARRIAGE_Q, [],
                         relationship=PARTNER, reserve=lambda: False)
    assert held.verdict == "escalate"


# --- app integration ------------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    recorded = []
    monkeypatch.setattr(facebook_connector, "send_message",
                        lambda *a: recorded.append(a))
    monkeypatch.setattr(facebook_connector, "reply_to_comment",
                        lambda *a: recorded.append(a))
    monkeypatch.setattr(facebook_connector, "sender_action", lambda *a: None)
    return recorded


def _setup(mode="auto", scope="personal", toggle=False):
    db.set_setting("mode", mode)
    db.set_setting("scope", scope)
    db.set_setting("memory_enabled", "false")  # guarantee must not need memory
    db.set_setting("reply_timing", json.dumps({"enabled": False}))
    db.set_setting("always_reply_enabled", "true" if toggle else "false")


def _process(monkeypatch, decision, text=MARRIAGE_Q, channel="dm", sender="999",
             capture=None):
    def fake_decide(*a, **k):
        if capture is not None:
            capture.update(k)
        return decision
    monkeypatch.setattr(app_module, "decide", fake_decide)
    ev = db.insert_event(platform="facebook", channel=channel,
                         external_id=f"m{time.time_ns()}", sender_id=sender,
                         text=text, status=db.THINKING)
    app_module._process(ev)
    return db.get_event(ev["id"])


def _contact(sender="999", relationship="partner", notes="adult 18+"):
    db.touch_contact("facebook", sender, "Jan")
    contact = db.find_contact("facebook", sender)
    db.update_contact(contact["id"], relationship=relationship, notes=notes)
    return contact


def test_auto_toggle_off_sends_low_confidence_despite_trust_and_rate(monkeypatch, sent):
    _setup(mode="auto", toggle=False)
    _contact()
    db.set_setting("trust", json.dumps({"other": "review"}))
    db.set_setting("rate_limit_per_hour", "1")
    db.insert_event(platform="facebook", channel="dm", external_id="old1",
                    sender_id="999", text="hi", reply="hey", action="reply",
                    status=db.SENT, handled_by="agent")
    capture = {}
    ev = _process(monkeypatch, Decision(
        action="reply", reply="biye niye vabna ta mathay ghure jan 😊",
        reason="marriage", confidence="low", follow_up=True), capture=capture)
    assert capture["always_reply"] is True
    assert "partner" in capture["relationship"] and "18+" in capture["relationship"]
    assert ev["status"] == db.FOLLOW_UP and sent  # sent, flagged for Md after


def test_review_toggle_off_holds_review_toggle_on_sends(monkeypatch, sent):
    _setup(mode="review", toggle=False)
    _contact()
    capture = {}
    ev = _process(monkeypatch, Decision(action="reply", reply="jan bolo to",
                                        reason="r", confidence="low"),
                  capture=capture)
    assert capture["always_reply"] is False
    assert ev["status"] == db.DRAFT and sent == []
    _setup(mode="review", toggle=True)
    ev = _process(monkeypatch, Decision(action="reply", reply="jan bolo to",
                                        reason="r", confidence="low"))
    assert ev["status"] == db.SENT and sent


def test_dry_run_previews_guarantee_but_never_sends(monkeypatch, sent):
    _setup(mode="dry_run", toggle=False)
    _contact()
    capture = {}
    ev = _process(monkeypatch, Decision(action="reply", reply="jan bolo to",
                                        reason="r", confidence="low"),
                  capture=capture)
    assert capture["always_reply"] is True  # preview of Auto behaviour
    assert ev["status"] == db.DRY_RUN and sent == []


def test_auto_pause_spam_comment_business_unchanged(monkeypatch, sent):
    _setup(mode="auto", toggle=False)
    contact = _contact()
    db.update_contact(contact["id"], paused_until=time.time() + 3600)
    calls = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: calls.append(1) or Decision(
                            action="reply", reply="hi", reason="r"))
    ev = db.insert_event(platform="facebook", channel="dm",
                         external_id=f"m{time.time_ns()}", sender_id="999",
                         text=MARRIAGE_Q, status=db.THINKING)
    app_module._process(ev)
    assert db.get_event(ev["id"])["status"] == db.DRAFT
    assert calls == [] and sent == []  # Md-set pause respected in Auto too

    db.update_contact(contact["id"], paused_until=None)
    capture = {}
    ev = _process(monkeypatch, Decision(action="ignore", reply="", reason="scam",
                                        topic="spam"),
                  text="earn money click bit.ly/xyz", capture=capture)
    assert ev["status"] == db.IGNORED and sent == []

    capture = {}
    ev = _process(monkeypatch, Decision(action="reply", reply="nice reply",
                                        reason="c", confidence="low"),
                  text="nice post", channel="comment", capture=capture)
    assert capture["always_reply"] is False  # comments keep today's rules

    _setup(mode="auto", scope="conversation", toggle=False)
    capture = {}
    ev = _process(monkeypatch, Decision(action="escalate", reply="",
                                        reason="personal", confidence="low"),
                  capture=capture)
    assert capture["always_reply"] is False  # business scope escalates
    assert ev["status"] == db.ESCALATED and sent == []


def test_auto_critic_hold_becomes_sent_answer(monkeypatch, sent):
    _setup(mode="auto", toggle=False)
    _contact()
    db.set_setting("critic_enabled", "true")
    db.set_setting("critic_daily_cap", "0")  # deterministic only
    ev = _process(monkeypatch, Decision(
        action="reply", reply="ha jan, biye korbo tomake", reason="marriage",
        confidence="high"))
    assert ev["status"] in (db.SENT, db.FOLLOW_UP)
    assert "biye korbo" not in ev["reply"] and sent
    assert ev["critic_verdict"] == "revised"
