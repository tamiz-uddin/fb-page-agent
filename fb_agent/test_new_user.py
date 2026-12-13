"""A brand-new user's first contact must be detected and answered.

Regression: Get Started postbacks, m.me referrals, opt-ins and standby
events (another app is primary receiver) parsed to zero items, so a new
user got silence and the dashboard showed nothing at all. Also, a plain
greeting held for low confidence left first-time senders unanswered.
"""
import json

import pytest

import app as app_module
import db
from agent import Decision
from connectors.facebook import FacebookConnector
from test_app import _decision, _msg, _post, calls, client  # noqa: F401  (fixtures/helpers)

FB = FacebookConnector()


def _payload(events, key="messaging"):
    return {"object": "page", "entry": [{"id": "111", key: events}]}


def _ev(sender, **part):
    return {"sender": {"id": sender}, "recipient": {"id": "111"}, "timestamp": 1700000000000, **part}


@pytest.mark.parametrize("event,text", [
    (_ev("9001", postback={"title": "Get Started", "payload": "GET_STARTED"}), "[get started]"),
    (_ev("9002", postback={"title": "Price list", "payload": "PRICES"}), "[button: Price list]"),
    (_ev("9003", referral={"ref": "ad1", "source": "SHORTLINK", "type": "OPEN_THREAD"}), "[referral]"),
    (_ev("9004", optin={"ref": "checkbox"}), "[optin]"),
])
def test_first_contact_events_parse(event, text):
    [item] = FB.parse(_payload([event]))
    assert item.channel == "dm" and item.text == text
    assert item.sender_id == event["sender"]["id"] and item.external_id


def test_standby_message_parses():
    [item] = FB.parse(_payload([_ev("9005", message={"mid": "m5", "text": "hi"})], key="standby"))
    assert item.text == "hi" and item.sender_id == "9005"


def test_delivery_receipt_still_ignored():
    assert FB.parse(_payload([_ev("9006", delivery={"mids": ["m1"]})])) == []
    assert FB.parse(_payload([_ev("9006", read={"watermark": 1})])) == []


def test_get_started_new_user_gets_reply_and_contact(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="reply", reply="Assalamu alaikum! Kemon achen?",
                                    reason="greeting", topic="greeting", confidence="low"))
    payload = _payload([_ev("9101", postback={"title": "Get Started", "payload": "GET_STARTED"})])
    assert _post(client, payload).json() == {"status": "ok"}
    _post(client, payload)  # Meta retry: deduped by synthetic external_id
    assert calls == [("send", "9101", "Assalamu alaikum! Kemon achen?")]
    [ev] = db.list_events()
    assert ev["status"] == db.SENT and ev["text"] == "[get started]"
    assert db.find_contact("facebook", "9101") is not None


def test_new_user_bangla_greeting_low_confidence_still_sends(client, monkeypatch, calls):
    # Default scope is "conversation" (no personal guarantee): a first
    # greeting must not be held just because the model is unsure.
    _decision(monkeypatch, Decision(action="reply", reply="Walaikum assalam! Bolun, ki help korte pari?",
                                    reason="greeting", topic="greeting", confidence="low"))
    _post(client, _msg(mid="m-new", text="আসসালামু আলাইকুম", sender="9102"))
    assert calls and calls[0][1] == "9102"
    assert db.list_events()[0]["status"] == db.SENT


def test_zero_item_webhook_is_recorded_for_health(client, calls):
    _post(client, _payload([_ev("9103", delivery={"mids": ["m1"]})]))
    diag = json.loads(db.get_setting("webhook_diag"))
    assert diag["items"] == 0 and diag["object"] == "page" and "delivery" in diag["kinds"]
    assert db.list_events() == []
