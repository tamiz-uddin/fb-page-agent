"""Offline tests: the LLM and the Graph API are replaced with fakes."""
import hashlib
import hmac
import json
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.update(
    FB_APP_ID="222",
    FB_APP_SECRET="test-secret",
    FB_VERIFY_TOKEN="test-verify",
    FB_PAGE_ACCESS_TOKEN="test-page-token",
    FB_PAGE_ID="111",
    ANTHROPIC_API_KEY="test-placeholder",
    DRY_RUN="false",
    LLM_PROVIDER="anthropic",
    ADMIN_USERNAME="admin",
    SESSION_SECRET="test-session-secret",
    COOKIE_SECURE="false",
    DATABASE_PATH=":memory:",
    KNOWLEDGE_FILE=os.path.join(_tmp, "knowledge.md"),
    STATIC_DIR=os.path.join(_tmp, "no-dist"),
)
import auth  # noqa: E402

os.environ["ADMIN_PASSWORD_HASH"] = auth.hash_password("correct horse battery")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as app_module  # noqa: E402
import db  # noqa: E402
from agent import Decision  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    # config.settings is created once per test session, possibly by another test
    # module, so pin the values these tests depend on.
    s = app_module.settings
    monkeypatch.setattr(s, "admin_username", "admin")
    monkeypatch.setattr(s, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(s, "knowledge_file", os.path.join(_tmp, "knowledge.md"))
    monkeypatch.setattr(s, "database_path", ":memory:")
    monkeypatch.setattr(s, "database_url", "")
    monkeypatch.setattr(s, "dry_run", False)
    auth._failures.clear()
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    monkeypatch.setattr(app_module, "send_message", lambda *a: recorded.append(("send", *a)))
    monkeypatch.setattr(app_module, "reply_to_comment", lambda *a: recorded.append(("reply", *a)))
    monkeypatch.setattr(app_module, "hide_comment", lambda *a: recorded.append(("hide", *a)))
    return recorded


def _decision(monkeypatch, decision: Decision):
    monkeypatch.setattr(app_module, "decide", lambda channel, text: decision)


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()


def _post(client, payload: dict, signature: str | None = None):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-Hub-Signature-256": signature or _sign(body)}
    return client.post("/webhook", content=body, headers=headers)


def _msg(mid="m1", text="Apnara kokhon khola?", sender="999"):
    return {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": sender}, "message": {"mid": mid, "text": text}}]}]}


def _comment(cid="c1", text="free money http://x", author="555"):
    return {"object": "page", "entry": [{"changes": [{"field": "feed", "value": {
        "item": "comment", "verb": "add", "comment_id": cid, "post_id": "p1",
        "message": text, "from": {"id": author, "name": "Test User"}}}]}]}


def _login(client):
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 200


# ----------------------------------------------------------------------- webhook


def test_verify_handshake(client):
    ok = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "test-verify", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
    assert bad.status_code == 403


def test_rejects_bad_signature(client, calls):
    assert _post(client, {"object": "page", "entry": []}, signature="sha256=deadbeef").status_code == 403


def test_auto_mode_replies_and_dedupes(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="reply", reply="Amra 10am-8pm khola", reason="hours"))
    _post(client, _msg())
    _post(client, _msg())  # Meta retry
    assert calls == [("send", "999", "Amra 10am-8pm khola")]
    [ev] = db.list_events()
    assert ev["status"] == db.SENT and ev["handled_by"] == "agent" and ev["latency_ms"] is not None


def test_review_mode_makes_draft_then_approve(client, monkeypatch, calls):
    db.set_setting("mode", "review")
    _decision(monkeypatch, Decision(action="reply", reply="Hello!", reason="greeting"))
    _post(client, _msg())
    [ev] = db.list_events()
    assert ev["status"] == db.DRAFT and calls == []

    _login(client)
    r = client.post(f"/api/events/{ev['id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == db.SENT and r.json()["handled_by"] == "admin"
    assert calls == [("send", "999", "Hello!")]
    assert client.post(f"/api/events/{ev['id']}/approve").status_code == 409


def test_dry_run_mode_posts_nothing(client, monkeypatch, calls):
    db.set_setting("mode", "dry_run")
    _decision(monkeypatch, Decision(action="hide", reply="", reason="spam"))
    _post(client, _comment())
    assert calls == [] and db.list_events()[0]["status"] == db.DRY_RUN


def test_echo_and_own_comment_ignored(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="reply", reply="x", reason="x"))
    echo = {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": "111"}, "message": {"mid": "m2", "text": "hi", "is_echo": True}}]}]}
    _post(client, echo)
    _post(client, _comment(cid="c2", author="111"))
    assert calls == [] and db.list_events() == []


def test_facebook_error_is_recorded(client, monkeypatch):
    _decision(monkeypatch, Decision(action="hide", reply="", reason="spam"))

    def boom(*_):
        raise RuntimeError("Graph down")

    monkeypatch.setattr(app_module, "hide_comment", boom)
    _post(client, _comment())
    [ev] = db.list_events()
    assert ev["status"] == db.ERROR and "Graph down" in ev["error"]


# ----------------------------------------------------------------------- dashboard API


def test_api_requires_login(client):
    for path in ("/api/me", "/api/events", "/api/stats", "/api/settings", "/api/knowledge"):
        assert client.get(path).status_code == 401


def test_login_wrong_password_and_lockout(client):
    for _ in range(5):
        assert client.post("/api/login", json={"username": "admin", "password": "nope"}).status_code == 401
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 429


def test_session_cookie_flags(client):
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_human_reply_resolve_and_stats(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="escalate", reply="", reason="refund"))
    _post(client, _msg(text="refund chai"))
    _login(client)
    [ev] = client.get("/api/events", params={"status": "escalated"}).json()
    r = client.post(f"/api/events/{ev['id']}/reply", json={"text": "Amra dekhchi"})
    assert r.status_code == 200 and calls == [("send", "999", "Amra dekhchi")]
    assert client.post(f"/api/events/{ev['id']}/resolve").json()["status"] == db.RESOLVED
    s = client.get("/api/stats").json()
    assert s["total_24h"] == 1 and len(s["hourly_24h"]) == 24


def test_hide_only_for_comments(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="escalate", reply="", reason="x"))
    _post(client, _msg())
    _login(client)
    [ev] = client.get("/api/events").json()
    assert client.post(f"/api/events/{ev['id']}/hide").status_code == 400


def test_settings_and_knowledge(client):
    _login(client)
    assert client.put("/api/settings", json={"mode": "review"}).json()["mode"] == "review"
    assert client.put("/api/settings", json={"mode": "chaos"}).status_code == 422
    client.put("/api/knowledge", json={"content": "Open 10-8"})
    assert client.get("/api/knowledge").json()["content"] == "Open 10-8"


def test_playground_posts_nothing(client, monkeypatch, calls):
    import api

    monkeypatch.setattr(api, "decide", lambda channel, text: Decision(action="reply", reply="Hi", reason="g"))
    _login(client)
    r = client.post("/api/playground", json={"channel": "messenger", "text": "hello"})
    assert r.json()["action"] == "reply" and calls == [] and db.list_events() == []


def test_security_headers(client):
    r = client.get("/api/me")
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_healthz_is_public(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_access_log_redacts_verify_token():
    import logging

    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', (
        "1.2.3.4", "GET", "/webhook?hub.mode=subscribe&hub.verify_token=s3cret&hub_verify_token=s3cret&hub.challenge=1",
        "1.1", 200), None)
    app_module._RedactQuery().filter(record)
    assert "s3cret" not in record.getMessage()
    assert "hub.challenge=1" in record.getMessage()
