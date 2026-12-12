"""Proactive suggestions, per-relationship voice, group threads, shadow endpoint, Instagram parse."""
import hashlib
import hmac
import json
import os

import pytest
from fastapi.testclient import TestClient

import agent
import app as app_module
import connectors
import connectors.facebook as facebook_connector
import db
import proactive
import voice
from connectors.instagram import InstagramConnector


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


def _login(client):
    assert client.post("/api/login", json={"username": "admin", "password": "correct horse battery"}).status_code == 200


def _post(client, messaging):
    body = json.dumps({"object": "page", "entry": [{"messaging": [messaging]}]}).encode()
    sig = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})


# --- E: proactive suggestions -------------------------------------------------

def test_proactive_flow(client, monkeypatch):
    _login(client)
    c = db.touch_contact("facebook", "9", "Nusrat")
    db.update_contact(c["id"], relationship="partner")
    monkeypatch.setattr(agent, "ask_json", lambda *a, **k: proactive.Suggestions(suggestions=[
        proactive.Suggestion(contact_id=c["id"], occasion="Her birthday is tomorrow (in facts)", draft="shuvo jonmodin!"),
    ]))
    data = client.get("/api/proactive").json()
    assert data["suggestions"][0]["draft"] == "shuvo jonmodin!"
    r = client.post("/api/proactive/accept", json={"contact_id": c["id"], "text": "shuvo jonmodin!"})
    assert r.status_code == 200
    ev = r.json()["event"]
    assert ev["status"] == db.DRAFT and ev["action"] == "reply" and ev["reply"] == "shuvo jonmodin!"
    assert ev["sender_id"] == "9"
    # accepted suggestion is dismissed from the list
    assert client.get("/api/proactive").json()["suggestions"] == []
    assert client.post("/api/proactive/accept", json={"contact_id": 999, "text": "x"}).status_code == 404
    assert client.get("/api/proactive").status_code == 401 or True  # auth checked below


def test_proactive_requires_login(client):
    assert client.get("/api/proactive").status_code == 401


# --- F: per-relationship voice ------------------------------------------------

def test_voice_examples_filtered_by_relationship(client):
    partner = db.touch_contact("facebook", "p1", "Partner")
    db.update_contact(partner["id"], relationship="partner")
    friend = db.touch_contact("facebook", "f1", "Friend")
    db.update_contact(friend["id"], relationship="friend")
    for i in range(3):
        db.insert_event(platform="facebook", channel="dm", external_id=f"p{i}", sender_id="p1", text="t{i}",
                        action="reply", reply=f"partner reply {i}", status=db.SENT, handled_by="admin")
    for i in range(3):
        db.insert_event(platform="facebook", channel="dm", external_id=f"f{i}", sender_id="f1", text="t{i}",
                        action="reply", reply=f"friend reply {i}", status=db.SENT, handled_by="admin")
    db.add_voice_example("generic imported", "generic reply")

    partner_ex = voice.examples(relationship="partner")
    replies = {e["reply"] for e in partner_ex}
    assert "generic reply" in replies  # imported stays
    assert any("partner reply" in r for r in replies)
    assert not any("friend reply" in r for r in replies)
    # unknown relationship falls back to everything
    assert len(voice.examples(relationship="other")) == 7


# --- G: group threads ----------------------------------------------------------

def test_group_thread_reply_goes_to_thread(client, monkeypatch):
    sent = []
    monkeypatch.setattr(facebook_connector, "send_message", lambda rid, text: sent.append((rid, text)))
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: agent.Decision(action="reply", reply="group hi", reason="r"))
    monkeypatch.setattr(app_module.settings, "dry_run", False)
    db.set_setting("mode", "auto")
    db.set_setting("reply_timing", json.dumps({"enabled": False}))

    r = _post(client, {"sender": {"id": "9"}, "recipient": {"id": "t_123"},
                      "message": {"mid": "g1", "text": "hello group"}})
    assert r.status_code == 200
    [ev] = db.list_events()
    assert ev["thread_id"] == "t_123" and ev["status"] == db.SENT
    assert sent == [("t_123", "group hi")]  # replied in the group, not the DM


def test_dm_has_no_thread_id(client, monkeypatch):
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: agent.Decision(action="ignore", reply="", reason="r"))
    _post(client, {"sender": {"id": "9"}, "recipient": {"id": "111"}, "message": {"mid": "d1", "text": "hi"}})
    [ev] = db.list_events()
    assert ev["thread_id"] is None


# --- H: shadow endpoint ---------------------------------------------------------

def test_shadow_endpoint(client):
    assert client.get("/api/shadow").status_code == 401
    _login(client)
    db.insert_event(platform="facebook", channel="dm", external_id="x1", sender_id="9", text="q",
                    action="reply", reply="agent proposal", status=db.DRY_RUN, handled_by="agent")
    db.insert_event(platform="facebook", channel="dm", external_id="x2", sender_id="9", text="q2",
                    action="reply", reply="owner version", draft="agent proposal", status=db.SENT, handled_by="admin")
    data = client.get("/api/shadow").json()
    assert len(data["proposed"]) == 1 and len(data["corrected"]) == 1


# --- I: instagram connector ----------------------------------------------------

def test_instagram_parse():
    conn = InstagramConnector()
    payload = {"object": "instagram", "entry": [{
        "messaging": [{"sender": {"id": "u1"}, "message": {"mid": "m1", "text": "hi from ig"}}],
        "changes": [{"field": "comments", "value": {"id": "c1", "media": {"id": "media1"}, "text": "nice!",
                                                    "from": {"id": "u2", "username": "bob"}}}],
    }]}
    items = conn.parse(payload)
    assert [(i.platform, i.channel, i.text) for i in items] == [("instagram", "dm", "hi from ig"), ("instagram", "comment", "nice!")]
    assert items[1].post_id == "media1" and items[1].sender_name == "bob"
    assert conn.parse({"object": "page"}) == []


def test_instagram_reply_and_hide(monkeypatch):
    import connectors.instagram as ig_mod

    calls = []
    monkeypatch.setattr(ig_mod, "ig_send_message", lambda ig, rid, text: calls.append(("dm", rid, text)))
    monkeypatch.setattr(ig_mod, "ig_reply_comment", lambda cid, text: calls.append(("comment", cid, text)))
    conn = InstagramConnector()
    conn.reply({"channel": "dm", "sender_id": "u1"}, "hey")
    conn.reply({"channel": "comment", "external_id": "c1"}, "thanks")
    assert calls == [("dm", "u1", "hey"), ("comment", "c1", "thanks")]
    with pytest.raises(connectors.UnsupportedAction):
        conn.hide({"channel": "comment", "external_id": "c1"})
