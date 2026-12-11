"""Offline tests: Claude and the Graph API are replaced with fakes."""
import hashlib
import hmac
import json
import os

os.environ.update(
    FB_APP_SECRET="test-secret",
    FB_VERIFY_TOKEN="test-verify",
    FB_PAGE_ACCESS_TOKEN="test-page-token",
    FB_PAGE_ID="111",
    FB_APP_ID="222",
    ANTHROPIC_API_KEY="test-placeholder",
    DRY_RUN="false",
    LLM_PROVIDER="anthropic",
)

import pytest
from fastapi.testclient import TestClient

import app as app_module
from agent import Decision

client = TestClient(app_module.app)


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()


def _post(payload: dict, signature: str | None = None):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-Hub-Signature-256": signature or _sign(body)}
    return client.post("/webhook", content=body, headers=headers)


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    monkeypatch.setattr(app_module, "send_message", lambda *a: recorded.append(("send", *a)))
    monkeypatch.setattr(app_module, "reply_to_comment", lambda *a: recorded.append(("reply", *a)))
    monkeypatch.setattr(app_module, "hide_comment", lambda *a: recorded.append(("hide", *a)))
    app_module.seen = app_module._SeenIds()
    return recorded


def _fake_decision(monkeypatch, decision: Decision):
    monkeypatch.setattr(app_module, "decide", lambda channel, text: decision)


def test_verify_handshake():
    ok = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "test-verify", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
    assert bad.status_code == 403


def test_rejects_bad_signature(calls):
    resp = _post({"object": "page", "entry": []}, signature="sha256=deadbeef")
    assert resp.status_code == 403


def test_messenger_reply(monkeypatch, calls):
    _fake_decision(monkeypatch, Decision(action="reply", reply="Amra 10am-8pm khola", reason="hours"))
    payload = {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": "999"}, "message": {"mid": "m1", "text": "Apnara kokhon khola?"}}]}]}
    assert _post(payload).status_code == 200
    assert calls == [("send", "999", "Amra 10am-8pm khola")]
    _post(payload)  # Meta retry of the same message
    assert len(calls) == 1


def test_echo_ignored(monkeypatch, calls):
    _fake_decision(monkeypatch, Decision(action="reply", reply="x", reason="x"))
    payload = {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": "111"}, "message": {"mid": "m2", "text": "hi", "is_echo": True}}]}]}
    _post(payload)
    assert calls == []


def test_comment_hide_and_own_comment_skipped(monkeypatch, calls):
    _fake_decision(monkeypatch, Decision(action="hide", reply="", reason="spam link"))
    spam = {"object": "page", "entry": [{"changes": [{"field": "feed", "value": {
        "item": "comment", "verb": "add", "comment_id": "c1", "message": "free money http://x", "from": {"id": "555"}}}]}]}
    own = {"object": "page", "entry": [{"changes": [{"field": "feed", "value": {
        "item": "comment", "verb": "add", "comment_id": "c2", "message": "Thanks!", "from": {"id": "111"}}}]}]}
    _post(spam)
    _post(own)
    assert calls == [("hide", "c1")]


def test_dry_run_posts_nothing(monkeypatch, calls):
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    _fake_decision(monkeypatch, Decision(action="reply", reply="hello", reason="greeting"))
    payload = {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": "999"}, "message": {"mid": "m3", "text": "hello"}}]}]}
    _post(payload)
    assert calls == []
