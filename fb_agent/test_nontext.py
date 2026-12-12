"""Non-text messages (voice notes, images, stickers) become placeholder events, not silence."""
import hashlib
import hmac
import json
import os

import pytest
from fastapi.testclient import TestClient

import app as app_module
import db
from agent import Decision
from connectors.facebook import _placeholder


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


def _post(client, messaging):
    body = json.dumps({"object": "page", "entry": [{"messaging": [messaging]}]}).encode()
    sig = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})


def test_placeholder_kinds():
    assert _placeholder({"sticker_id": "1"}) == "[sticker]"
    assert _placeholder({"attachments": [{"type": "image"}]}) == "[image]"
    assert _placeholder({"attachments": [{"type": "audio"}]}) == "[voice message]"
    assert _placeholder({"attachments": [{"type": "file", "title": "cv.pdf"}]}) == "[file: cv.pdf]"
    assert _placeholder({"attachments": [{"type": "image"}, {"type": "voice"}]}) == "[image] [voice message]"
    assert _placeholder({}) is None


def test_voice_note_becomes_event(client, monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: calls.append(k.get("text") or a[1] if len(a) > 1 else None) or Decision(action="reply", reply="likhe pathao", reason="voice note"))
    r = _post(client, {"sender": {"id": "9"}, "message": {"mid": "v1", "attachments": [{"type": "audio", "title": "voice"}]}})
    assert r.status_code == 200
    [ev] = db.list_events()
    assert ev["text"] == "[voice message]" and ev["status"] == db.DRY_RUN
    assert calls  # the agent was asked, not skipped


def test_sticker_and_empty_message(client, monkeypatch):
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: Decision(action="ignore", reply="", reason="r"))
    assert _post(client, {"sender": {"id": "9"}, "message": {"mid": "s1", "sticker_id": "123"}}).status_code == 200
    assert _post(client, {"sender": {"id": "9"}, "message": {"mid": "x1"}}).status_code == 200  # nothing at all
    texts = [e["text"] for e in db.list_events()]
    assert texts == ["[sticker]"]  # the empty message was still dropped
