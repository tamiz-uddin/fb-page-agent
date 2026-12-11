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
import connectors.facebook as facebook_connector  # noqa: E402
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
    monkeypatch.setattr(facebook_connector, "send_message", lambda *a: recorded.append(("send", *a)))
    monkeypatch.setattr(facebook_connector, "reply_to_comment", lambda *a: recorded.append(("reply", *a)))
    monkeypatch.setattr(facebook_connector, "hide_comment", lambda *a: recorded.append(("hide", *a)))
    return recorded


def _decision(monkeypatch, decision: Decision):
    monkeypatch.setattr(app_module, "decide", lambda *a, **k: decision)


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

    monkeypatch.setattr(facebook_connector, "hide_comment", boom)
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

    monkeypatch.setattr(api, "decide", lambda *a, **k: Decision(action="reply", reply="Hi", reason="g"))
    _login(client)
    r = client.post("/api/playground", json={"channel": "dm", "text": "hello"})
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


# ----------------------------------------------------------------------- two-step sign-in


def _totp_now(secret: str, steps_ahead: int = 0) -> str:
    import time

    import pyotp

    t = pyotp.TOTP(secret)
    return t.at(time.time() + steps_ahead * t.interval)


def test_two_factor_full_flow(client, monkeypatch):
    import security

    monkeypatch.setattr(security, "_last_step", None)
    _login(client)
    assert client.get("/api/security").json() == {"two_factor": False, "recovery_codes_left": 0}

    setup = client.post("/api/security/2fa/setup").json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/") and setup["qr_svg"].startswith("data:image/svg+xml")
    secret = setup["secret"]
    # stored encrypted, never in clear
    assert secret not in (db.get_setting("totp_pending") or "")

    assert client.post("/api/security/2fa/enable", json={"code": "000000"}).status_code == 400
    codes = client.post("/api/security/2fa/enable", json={"code": _totp_now(secret)}).json()["recovery_codes"]
    assert len(codes) == 10 and security.enabled()
    assert secret not in db.get_setting("totp_secret")
    assert sum(map(len, auth._failures.values())) == 1  # the wrong setup code above counted
    auth._failures.clear()

    client.post("/api/logout")
    # password alone is not enough, and that is not counted as a failure
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 401 and r.json()["detail"] == "two_factor_required"
    assert sum(map(len, auth._failures.values())) == 0
    # a wrong code is
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery", "code": "123456"})
    assert r.status_code == 401 and sum(map(len, auth._failures.values())) == 1
    # the next time step's code works once; replaying it fails
    good = _totp_now(secret, 1)
    body = {"username": "admin", "password": "correct horse battery", "code": good}
    assert client.post("/api/login", json=body).status_code == 200
    client.post("/api/logout")
    assert client.post("/api/login", json=body).status_code == 401

    # a recovery code works exactly once
    body["code"] = codes[0].upper()
    assert client.post("/api/login", json=body).status_code == 200
    assert client.get("/api/security").json()["recovery_codes_left"] == 9
    client.post("/api/logout")
    assert client.post("/api/login", json=body).status_code == 401

    # turning it off needs a valid code
    body["code"] = codes[1]
    auth._failures.clear()
    assert client.post("/api/login", json=body).status_code == 200
    assert client.post("/api/security/2fa/disable", json={"code": "999999"}).status_code == 400
    assert client.post("/api/security/2fa/disable", json={"code": codes[2]}).status_code == 200
    assert not security.enabled()


def test_two_factor_endpoints_need_login(client):
    assert client.post("/api/security/2fa/setup").status_code == 401
    assert client.get("/api/security").status_code == 401


# ----------------------------------------------------------------------- telegram approvals

import telegram_bot  # noqa: E402

OWNER = 4242


@pytest.fixture
def tg(client, monkeypatch):
    """Telegram turned on after the app started (so no real polling), with a fake Bot API."""
    sent = []

    def fake_call(method, **params):
        sent.append((method, params))
        return {"username": "test_bot"} if method == "getMe" else {"message_id": len(sent)}

    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "placeholder")
    monkeypatch.setattr(telegram_bot, "call", fake_call)
    monkeypatch.setattr(telegram_bot, "_bot", None)
    return sent


def _pair(client, tg, chat_id=OWNER):
    _login(client)
    link = client.post("/api/telegram/pair").json()["link"]
    assert link.startswith("https://t.me/test_bot?start=")
    code = link.split("start=", 1)[1]
    telegram_bot.handle_update({"message": {"chat": {"id": chat_id, "type": "private"},
                                            "from": {"id": chat_id}, "text": f"/start {code}"}})
    return code


def _press(data, chat_id=OWNER, message_id=7):
    telegram_bot.handle_update({"callback_query": {
        "id": "q1", "from": {"id": chat_id}, "data": data,
        "message": {"message_id": message_id, "chat": {"id": chat_id}}}})


def _draft(client, monkeypatch, decision):
    db.set_setting("mode", "review")
    _decision(monkeypatch, decision)
    _post(client, _msg())
    return db.list_events()[0]


def test_telegram_pairing_is_one_time_and_owner_only(client, tg):
    _login(client)
    assert client.get("/api/telegram").json()["connected"] is False
    code = _pair(client, tg)
    assert telegram_bot.owner_chat_id() == OWNER
    assert client.get("/api/telegram").json() == {
        "configured": True, "connected": True, "bot_username": "test_bot", "error": None}
    # the code is used up: a second chat cannot take over with it
    telegram_bot.handle_update({"message": {"chat": {"id": 1, "type": "private"}, "from": {"id": 1},
                                            "text": f"/start {code}"}})
    assert telegram_bot.owner_chat_id() == OWNER
    # wrong code from a stranger: ignored, nothing sent to them
    before = len(tg)
    client.post("/api/telegram/pair")
    telegram_bot.handle_update({"message": {"chat": {"id": 1, "type": "private"}, "from": {"id": 1},
                                            "text": "/start wrong"}})
    assert telegram_bot.owner_chat_id() == OWNER
    assert all(p.get("chat_id") != 1 for _, p in tg[before:])
    assert client.delete("/api/telegram").json()["connected"] is False


def test_telegram_endpoints_need_login(client):
    for method, path in (("get", "/api/telegram"), ("post", "/api/telegram/pair"),
                         ("post", "/api/telegram/test"), ("delete", "/api/telegram")):
        assert getattr(client, method)(path).status_code == 401


def test_telegram_pair_needs_token(client):
    _login(client)
    assert client.post("/api/telegram/pair").status_code == 400


def test_telegram_draft_notification_and_send_button(client, monkeypatch, calls, tg):
    _pair(client, tg)
    tg.clear()
    ev = _draft(client, monkeypatch, Decision(action="reply", reply="Hello <friend> & co", reason="greeting"))
    [(method, msg)] = tg
    assert method == "sendMessage" and msg["chat_id"] == OWNER and msg["parse_mode"] == "HTML"
    assert msg["text"].startswith(f"#{ev['id']} ·") and "Hello &lt;friend&gt; &amp; co" in msg["text"]
    labels = [b["text"] for b in msg["reply_markup"]["inline_keyboard"][0]]
    assert labels == ["Send", "Edit", "Skip"]

    _press(f"a:{ev['id']}")
    assert calls == [("send", "999", "Hello <friend> & co")]
    done = db.get_event(ev["id"])
    assert done["status"] == db.SENT and done["handled_by"] == "admin (Telegram)"
    edit = next(p for m, p in tg if m == "editMessageText")
    assert edit["reply_markup"] == {"inline_keyboard": []} and "Sent." in edit["text"]
    # pressing again does not send twice
    _press(f"a:{ev['id']}")
    assert len(calls) == 1


def test_telegram_ignores_strangers(client, monkeypatch, calls, tg):
    _pair(client, tg)
    ev = _draft(client, monkeypatch, Decision(action="reply", reply="Hi", reason="x"))
    tg.clear()
    _press(f"a:{ev['id']}", chat_id=1)
    telegram_bot.handle_update({"message": {"chat": {"id": 1, "type": "private"}, "from": {"id": 1},
                                            "text": "send it", "reply_to_message": {
                                                "from": {"is_bot": True}, "text": f"#{ev['id']} · x"}}})
    assert calls == [] and tg == [] and db.get_event(ev["id"])["status"] == db.DRAFT


def test_telegram_edit_reply_and_skip(client, monkeypatch, calls, tg):
    _pair(client, tg)
    ev = _draft(client, monkeypatch, Decision(action="escalate", reply="", reason="refund question"))
    labels = [b["text"] for b in tg[-1][1]["reply_markup"]["inline_keyboard"][0]]
    assert labels == ["Reply", "Resolve"]

    _press(f"e:{ev['id']}")
    prompt = tg[-2][1]  # sendMessage, then answerCallbackQuery
    assert prompt["reply_markup"]["force_reply"] is True
    telegram_bot.handle_update({"message": {"chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER},
                                            "text": "We will refund you today",
                                            "reply_to_message": {"from": {"is_bot": True}, "text": prompt["text"]}}})
    assert calls == [("send", "999", "We will refund you today")]
    assert db.get_event(ev["id"])["status"] == db.SENT

    _post(client, _msg(mid="m2"))
    second = db.list_events()[0]
    _press(f"s:{second['id']}")
    assert db.get_event(second["id"])["status"] == db.RESOLVED and len(calls) == 1


def test_telegram_failure_never_breaks_pipeline(client, monkeypatch, calls, tg):
    _pair(client, tg)

    def broken(method, **params):
        raise telegram_bot.TelegramError("Bad Gateway")

    monkeypatch.setattr(telegram_bot, "call", broken)
    ev = _draft(client, monkeypatch, Decision(action="reply", reply="Hi", reason="x"))
    assert ev["status"] == db.DRAFT


def test_telegram_errors_hide_the_token():
    import httpx

    assert telegram_bot._safe(httpx.ConnectError("https://api.telegram.org/botSECRET/getMe")) == "ConnectError"
