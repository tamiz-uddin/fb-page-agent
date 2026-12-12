"""Follow-ups endpoint and learning trust levels from the owner's edits."""
import json
import os

import pytest
from fastapi.testclient import TestClient

import app as app_module
import autonomy
import db


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


def _login(client):
    assert client.post("/api/login", json={"username": "admin", "password": "correct horse battery"}).status_code == 200


def test_learn_from_edits_marks_frequently_rewritten_topics(client):
    _login(client)
    # 6 agent-drafted replies on "prices", owner rewrote 4 of them -> review
    for i in range(2):
        db.insert_event(platform="facebook", channel="dm", external_id=f"a{i}", sender_id="9",
                        text="koto?", action="reply", reply="500 tk", topic="prices",
                        status=db.SENT, handled_by="agent")
    for i in range(4):
        db.insert_event(platform="facebook", channel="dm", external_id=f"e{i}", sender_id="9",
                        text="koto?", action="reply", reply="owner's version", draft="500 tk", topic="prices",
                        status=db.SENT, handled_by="admin")
    # 6 agent replies on "hours", never rewritten -> stays default
    for i in range(6):
        db.insert_event(platform="facebook", channel="dm", external_id=f"h{i}", sender_id="9",
                        text="kokhon?", action="reply", reply="10-8", topic="hours",
                        status=db.SENT, handled_by="agent")

    changed = autonomy.learn_from_edits()
    assert changed == ["prices"]
    trust = json.loads(db.get_setting("trust", "{}"))
    assert trust["prices"] == "review" and trust["hours"] == "default"
    # idempotent: nothing new on the second run
    assert autonomy.learn_from_edits() == []


def test_learn_from_edits_needs_enough_samples(client):
    db.insert_event(platform="facebook", channel="dm", external_id="a", sender_id="9", text="x",
                    action="reply", reply="r", draft="d", topic="prices", status=db.SENT, handled_by="admin")
    assert autonomy.learn_from_edits() == []  # too few agent-drafted replies to judge


def test_followups_endpoint(client):
    assert client.get("/api/followups").status_code == 401
    _login(client)
    db.touch_contact("facebook", "9", "Nusrat")
    db.insert_event(platform="facebook", channel="dm", external_id="f1", sender_id="9",
                    text="refund?", action="reply", reply="I'll confirm and get back to you",
                    status=db.FOLLOW_UP, handled_by="agent")
    db.insert_event(platform="facebook", channel="dm", external_id="s1", sender_id="9",
                    text="thanks", action="ignore", status=db.IGNORED, handled_by="agent")
    items = client.get("/api/followups").json()
    assert len(items) == 1 and items[0]["status"] == "follow_up"
    assert items[0]["contact"]["name"] == "Nusrat"
