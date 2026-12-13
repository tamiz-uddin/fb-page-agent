"""Context accuracy: replies must answer the last message in its thread.

Covers the ranked causes of "unrelated reply": message-during-decision
race, queued-reply staleness, dropped owner echoes, history limit-before-
filter, irrelevant-fact filler, critic relatedness, parse salvage and
guarantee false positives.
"""
import threading
import time

import agent
import app as app_module
import critic
import db
import guarantee
import memory
import training
from agent import Decision
from connectors.base import Incoming
from test_app import calls, client  # noqa: F401  (fixtures)


def _ev(sender="999", text="hi", status=db.SENT, reply=None, channel="dm", ext=None, **kw):
    return db.insert_event(platform="facebook", channel=channel,
                           external_id=ext or f"e{time.time_ns()}", sender_id=sender,
                           text=text, status=status, reply=reply,
                           handled_by="agent" if reply else None, **kw)


def test_history_filters_before_limit(client):
    # 12 DM exchanges interleaved with comments: comments must not eat
    # history slots (limit-before-filter left near-empty history).
    for i in range(12):
        _ev(text=f"dm question {i}", reply=f"dm answer {i}")
        _ev(text=f"comment {i}", channel="comment")
    current = _ev(text="eta ki?", status=db.THINKING)
    history = training.history_for(current)
    assert "dm question 0" in history and "dm answer 11" in history
    assert "comment" not in history


def test_history_gap_marker_and_tail_clip():
    now = time.time()
    out = training.format_history(
        [("them", "exam kalke", now - 3 * 86400), ("me", "best of luck", now - 3 * 86400),
         ("them", "hi", now)], mode="personal")
    assert "days later" in out
    long = "x" * 600 + " ashol proshno eta?"
    assert "ashol proshno eta?" in training.format_history([("them", long)], mode="personal")


def test_owner_echo_recorded_agent_echo_deduped(client):
    _ev(text="kemon acho", reply="valo achi", status=db.SENT)
    # Agent's own echo: identical text just sent -> not a second Me turn.
    app_module.handle_incoming(Incoming(
        platform="facebook", channel="dm", external_id="echo1", sender_id="999",
        text="valo achi", outgoing=True))
    # Owner typed this himself in Messenger -> recorded.
    app_module.handle_incoming(Incoming(
        platform="facebook", channel="dm", external_id="echo2", sender_id="999",
        text="bashay asho kalke", outgoing=True))
    replies = [e["reply"] for e in db.list_events() if e.get("reply")]
    assert replies.count("valo achi") == 1
    assert "bashay asho kalke" in replies
    current = _ev(text="accha", status=db.THINKING)
    assert "Me: bashay asho kalke" in training.history_for(current) or \
        "bashay asho kalke" in training.history_for(current)


def test_deliver_superseded_by_newer_message(client, calls, monkeypatch):
    import json
    db.set_setting("reply_timing", json.dumps({"enabled": True, "combine": True}))
    old = _ev(text="kalke jabi?", status=db.WAITING, reply="ha jabo", send_at=time.time() - 1)
    _ev(text="na thak, bashay ai", status=db.THINKING)
    out = app_module.deliver(old)
    assert out["status"] == db.MERGED
    assert calls == []  # stale reply never sent


def test_message_during_decision_is_serialized(client, calls, monkeypatch):
    db.set_setting("mode", "auto")
    started, release = threading.Event(), threading.Event()
    contexts = []

    def fake_decide(*a, **k):
        contexts.append(k["context"])
        if len(contexts) == 1:
            started.set()
            release.wait(5)
            return Decision(action="reply", reply="ha kalke jabo", reason="chat")
        return Decision(action="reply", reply="accha bashay ashbo na, thak", reason="chat")

    monkeypatch.setattr(app_module, "decide", fake_decide)
    t1 = threading.Thread(target=app_module.handle_incoming, args=(Incoming(
        platform="facebook", channel="dm", external_id="r1", sender_id="999",
        text="kalke jabi?"),))
    t1.start()
    assert started.wait(5)
    t2 = threading.Thread(target=app_module.handle_incoming, args=(Incoming(
        platform="facebook", channel="dm", external_id="r2", sender_id="999",
        text="na thak, bashay ai"),))
    t2.start()
    time.sleep(0.3)
    # Second decision must not start while the first is in flight.
    assert len(contexts) == 1
    release.set()
    t1.join(5)
    t2.join(5)
    # Second decision saw the first exchange, so it can answer in context.
    assert "kalke jabi?" in contexts[1] and "ha kalke jabo" in contexts[1]


def test_critic_off_topic_and_script_flags():
    history = [("them", "charger ta table e rekhe gesi"), ("me", "accha thakuk")]
    flags = critic.deterministic_flags(
        "haha accha, ajke din kemon gelo, khaicho?", "eta kalke niye ashba?",
        history, scope="personal")
    assert "off_topic_suspect" in [f.code for f in flags]
    related = critic.deterministic_flags(
        "charger ta kalke niye ashar try kori", "eta kalke niye ashba?",
        history, scope="personal")
    assert "off_topic_suspect" not in [f.code for f in related]
    script = critic.deterministic_flags(
        "ami valo achi, tumi kemon acho", "আজকে অনেক কাজ ছিল, তুমি কেমন আছো",
        [], scope="personal")
    assert "script_mismatch" in [f.code for f in script]


def test_parse_salvage_keeps_reply():
    decision = agent._parse_json_decision(
        '{"action": "Reply", "reply": "charger ta kalke anbo", "reason": "x",'
        ' "topic": "personal", "emotion": "warm", "confidence": "sure"}')
    assert decision is not None
    assert decision.action == "reply" and decision.reply == "charger ta kalke anbo"
    assert decision.topic == "other" and decision.confidence == "medium"


def test_guarantee_false_positives():
    # "shorir kharap" is health, not sexual content.
    assert not guarantee.crosses_boundary("shorir kharap naki, rest nao", "friend")
    # Negated commitment is the safe answer.
    assert not guarantee.crosses_boundary("dekha korbo na kalke, pore janabo", "friend")
    assert guarantee.crosses_boundary("kalke dekha korbo pakka", "friend")
    # Substantive reply containing "pore bolbo" is not a deflection.
    assert not guarantee.is_deflection(
        "exam er bepar ta bujhlam, result ta pore bolbo, ekhon tension nio na, "
        "ami khobor niye janacchi tomake shondhay", "exam niye tension hocche", "friend")


def test_memory_no_irrelevant_filler(client):
    contact = db.touch_contact("facebook", "777", "Test")
    db.add_facts(contact["id"], [
        {"text": "Nickname is Rafi", "kind": "nickname", "confidence": "high"},
        {"text": "Exam on 20 December at college", "kind": "event", "confidence": "high"},
        {"text": "Likes biryani from Haji restaurant", "kind": "preference", "confidence": "high"},
        {"text": "Office in Gulshan, boss is Karim", "kind": "fact", "confidence": "high"},
    ])
    selected, _hits = memory.select_facts(contact["id"], "biryani khailam ajke")
    texts = [f["text"] for f in selected]
    assert any("biryani" in t for t in texts)
    assert not any("Exam" in t or "Office" in t for t in texts)


def test_context_focus_in_prompt():
    prompt = agent.system_prompt("ctx", scope="personal", channel="dm", always_reply=True)
    assert "Answer the LAST message" in prompt
    assert prompt.rstrip().endswith("not of the examples.")
    assert "Today:" in agent._user_content("dm", "eta kalke?")
