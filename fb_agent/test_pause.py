"""Per-person pause: while paused, the owner handles that person (messages become drafts)."""
import hashlib
import hmac
import json
import os
import time

import pytest
from fastapi.testclient import TestClient

import app as app_module
import db
from agent import Decision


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


def _post_msg(client, mid, sender="9"):
    body = json.dumps({"object": "page", "entry": [{"messaging": [
        {"sender": {"id": sender}, "message": {"mid": mid, "text": "ki khobor"}}]}]}).encode()
    sig = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})


def test_pause_makes_messages_drafts(client, monkeypatch):
    _login(client)
    calls = []
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: calls.append(1) or Decision(action="reply", reply="hi", reason="r"))
    db.touch_contact("facebook", "9", "Friend")
    cid = db.find_contact("facebook", "9")["id"]

    r = client.post(f"/api/people/{cid}/pause", json={"hours": 8})
    assert r.status_code == 200 and r.json()["paused_until"] > time.time()

    assert _post_msg(client, "m1").status_code == 200
    [ev] = db.list_events()
    assert ev["status"] == db.DRAFT and "paused" in ev["reason"] and not calls  # agent did not decide

    r = client.post(f"/api/people/{cid}/resume")
    assert r.json()["paused_until"] is None
    assert _post_msg(client, "m2").status_code == 200
    evs = db.list_events()
    assert calls and evs[0]["status"] == db.DRY_RUN  # agent decides again


def test_pause_expires(client, monkeypatch):
    _login(client)
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: Decision(action="ignore", reply="", reason="r"))
    db.touch_contact("facebook", "9", "Friend")
    cid = db.find_contact("facebook", "9")["id"]
    db.update_contact(cid, paused_until=time.time() - 1)  # already expired
    assert _post_msg(client, "m1").status_code == 200
    [ev] = db.list_events()
    assert ev["status"] == db.IGNORED  # processed normally


def test_pause_validation(client):
    assert client.post("/api/people/1/pause", json={"hours": 1}).status_code == 401  # before login
    _login(client)
    db.touch_contact("facebook", "9", "Friend")
    cid = db.find_contact("facebook", "9")["id"]
    assert client.post(f"/api/people/{cid}/pause", json={"hours": 0}).status_code == 422
    assert client.post(f"/api/people/{cid}/pause", json={"hours": 9999}).status_code == 422
    assert client.post("/api/people/999/pause", json={"hours": 1}).status_code == 404
    assert client.post(f"/api/people/{cid}/pause", json={"hours": 1}).status_code == 200
