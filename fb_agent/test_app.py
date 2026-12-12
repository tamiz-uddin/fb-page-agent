"""Offline tests: the LLM and the Graph API are replaced with fakes."""
import hashlib
import hmac
import json
import time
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
import fb_client as fb_client_module  # noqa: E402
import db  # noqa: E402
import agent  # noqa: E402
import jobs  # noqa: E402
import telegram_bot  # noqa: E402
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
    monkeypatch.setattr(s, "telegram_bot_token", "")  # never the real bot

    def no_network(method, **params):
        raise AssertionError(f"real Telegram call in a test: {method}")

    monkeypatch.setattr(telegram_bot, "call", no_network)

    def no_llm(*a, **k):
        raise agent.LLMError("no LLM in tests")

    monkeypatch.setattr(agent, "ask_json", no_llm)
    monkeypatch.setattr(fb_client_module, "user_profile", lambda psid: {})  # no Graph calls in tests
    monkeypatch.setattr(jobs, "inline", True)
    auth._failures.clear()
    with TestClient(app_module.app) as c:
        db.clear_all()
        db.set_setting("reply_timing", json.dumps({"enabled": False}))  # instant replies unless a test turns it on
        yield c


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    monkeypatch.setattr(facebook_connector, "send_message", lambda *a: recorded.append(("send", *a)))
    monkeypatch.setattr(facebook_connector, "reply_to_comment", lambda *a: recorded.append(("reply", *a)))
    monkeypatch.setattr(facebook_connector, "hide_comment", lambda *a: recorded.append(("hide", *a)))
    monkeypatch.setattr(facebook_connector, "sender_action", lambda *a: recorded.append(("action", *a)))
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
    assert secret not in (db.get_setting("totp_pending") or "")

    assert client.post("/api/security/2fa/enable", json={"code": "000000"}).status_code == 400
    codes = client.post("/api/security/2fa/enable", json={"code": _totp_now(secret)}).json()["recovery_codes"]
    assert len(codes) == 10 and security.enabled()
    assert secret not in db.get_setting("totp_secret")
    assert sum(map(len, auth._failures.values())) == 1  # the wrong setup code above counted
    auth._failures.clear()

    client.post("/api/logout")
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 401 and r.json()["detail"] == "two_factor_required"
    assert sum(map(len, auth._failures.values())) == 0
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery", "code": "123456"})
    assert r.status_code == 401 and sum(map(len, auth._failures.values())) == 1
    good = _totp_now(secret, 1)
    body = {"username": "admin", "password": "correct horse battery", "code": good}
    assert client.post("/api/login", json=body).status_code == 200
    client.post("/api/logout")
    assert client.post("/api/login", json=body).status_code == 401

    body["code"] = codes[0].upper()
    assert client.post("/api/login", json=body).status_code == 200
    assert client.get("/api/security").json()["recovery_codes_left"] == 9
    client.post("/api/logout")
    assert client.post("/api/login", json=body).status_code == 401

    body["code"] = codes[1]
    auth._failures.clear()
    assert client.post("/api/login", json=body).status_code == 200
    assert client.post("/api/security/2fa/disable", json={"code": "999999"}).status_code == 400
    assert client.post("/api/security/2fa/disable", json={"code": codes[2]}).status_code == 200
    assert not security.enabled()


def test_two_factor_endpoints_need_login(client):
    assert client.post("/api/security/2fa/setup").status_code == 401
    assert client.get("/api/security").status_code == 401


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
    telegram_bot.handle_update({"message": {"chat": {"id": 1, "type": "private"}, "from": {"id": 1},
                                            "text": f"/start {code}"}})
    assert telegram_bot.owner_chat_id() == OWNER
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


import autonomy  # noqa: E402
import insights  # noqa: E402
import memory  # noqa: E402
import studio  # noqa: E402
import voice  # noqa: E402


def _fake_llm(monkeypatch, result):
    seen = []

    def fake(system, content, schema, **k):
        seen.append(content)
        return schema.model_validate(result)

    monkeypatch.setattr(agent, "ask_json", fake)
    return seen


def test_owner_edit_keeps_agent_draft_and_becomes_voice_example(client, monkeypatch, calls):
    ev = _draft(client, monkeypatch, Decision(action="reply", reply="Hello, we open at 10.", reason="hours"))
    _login(client)
    client.post(f"/api/events/{ev['id']}/reply", json={"text": "Assalamualaikum bhai, 10ta theke khola!"})
    done = db.get_event(ev["id"])
    assert done["draft"] == "Hello, we open at 10." and done["reply"].startswith("Assalamualaikum")
    examples = client.get("/api/voice/examples").json()
    assert examples[0]["draft"] == "Hello, we open at 10."
    ctx = voice.context_for("apnara kokhon khola thake?", "dm")
    assert "<example_replies>" in ctx and "Assalamualaikum bhai" in ctx


def test_similarity_prefers_the_related_example():
    pool = [{"text": "delivery charge koto?", "reply": "60 taka"}, {"text": "apnara kokhon khola?", "reply": "10-8"}]
    assert voice.similar("kokhon khola thaken", pool, k=1)[0]["reply"] == "10-8"
    assert voice.similar("", pool) == []


def test_voice_learn_saves_profile(client, monkeypatch, calls):
    _login(client)
    assert client.post("/api/voice/learn").status_code == 400  # nothing to learn from yet
    db.set_setting("mode", "review")
    _decision(monkeypatch, Decision(action="reply", reply="x", reason="x"))
    for i in range(3):
        _post(client, _msg(mid=f"v{i}", text=f"question {i}"))
        client.post(f"/api/events/{db.list_events()[0]['id']}/reply", json={"text": f"answer {i} bhai"})
    _fake_llm(monkeypatch, {"profile": "- Calls people bhai\n- Short replies"})
    r = client.post("/api/voice/learn").json()
    assert r["profile"].startswith("- Calls people bhai") and r["examples"] == 3
    assert "<owner_voice>" in voice.context_for("hi", "dm")
    client.put("/api/voice", json={"enabled": False})
    assert voice.context_for("hi", "dm") == ""


def test_people_memory_and_forgetting(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="reply", reply="Ji, M size ache", reason="stock"))
    seen = _fake_llm(monkeypatch, {"summary": "Asks about shirts.", "new_facts": ["Wants the blue shirt in size M"]})
    _post(client, _msg(mid="p1", text="blue shirt M size ache?"))
    _login(client)
    [person] = client.get("/api/people").json()
    assert person["message_count"] == 1 and person["summary"] == "Asks about shirts."
    assert "blue shirt M size ache?" in seen[0]
    detail = client.get(f"/api/people/{person['id']}").json()
    assert detail["facts"][0]["text"] == "Wants the blue shirt in size M" and len(detail["events"]) == 1
    assert "Wants the blue shirt" in memory.context_for("facebook", "999", "dm")
    assert memory.context_for("facebook", "999", "comment") == ""
    r = client.patch(f"/api/people/{person['id']}", json={"tags": ["VIP", "vip", " wholesale "], "notes": "Pays on time"})
    assert r.json()["tags"] == "vip,wholesale"
    assert client.get("/api/people", params={"tag": "vip"}).json()[0]["id"] == person["id"]
    export = client.get(f"/api/people/{person['id']}/export").json()
    assert export["contact"]["notes"] == "Pays on time" and export["messages"]
    assert client.delete(f"/api/people/{person['id']}").json() == {"ok": True}
    assert client.get("/api/people").json() == [] and db.list_events() == []


def test_retention_forgets_quiet_people(client):
    db.touch_contact("facebook", "1", now=1_000)
    db.touch_contact("facebook", "2")
    db.purge_older_than(30)
    assert [c["sender_id"] for c in db.list_contacts()] == ["2"]


def test_trust_levels_and_confidence(client, monkeypatch, calls):
    _login(client)
    client.put("/api/assistant", json={"trust": {"complaint": "review"}})
    _decision(monkeypatch, Decision(action="reply", reply="Sorry!", reason="x", topic="complaint", confidence="high"))
    _post(client, _msg(mid="t1"))
    ev = db.list_events()[0]
    assert ev["status"] == db.DRAFT and "always ask you" in ev["reason"] and calls == []
    _decision(monkeypatch, Decision(action="reply", reply="Maybe", reason="x", topic="hours", confidence="low"))
    _post(client, _msg(mid="t2"))
    assert db.list_events()[0]["status"] == db.DRAFT
    db.set_setting("mode", "review")
    client.put("/api/assistant", json={"trust": {"complaint": "review", "hours": "auto"}})
    _decision(monkeypatch, Decision(action="reply", reply="10-8", reason="x", topic="hours", confidence="high"))
    _post(client, _msg(mid="t3"))
    assert db.list_events()[0]["status"] == db.SENT and calls == [("send", "999", "10-8")]
    assert client.get("/api/assistant").json()["trust"]["complaint"] == "review"


def test_hourly_limit_per_person(client, monkeypatch, calls):
    _login(client)
    client.put("/api/assistant", json={"rate_limit_per_hour": 2})
    _decision(monkeypatch, Decision(action="reply", reply="ok", reason="x", topic="greeting", confidence="high"))
    for i in range(3):
        _post(client, _msg(mid=f"r{i}"))
    statuses = [e["status"] for e in reversed(db.list_events())]
    assert statuses == [db.SENT, db.SENT, db.DRAFT] and len(calls) == 2


def test_circuit_breaker_switches_to_review(client, monkeypatch):
    import httpx

    def boom(*a):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(facebook_connector, "send_message", boom)
    _decision(monkeypatch, Decision(action="reply", reply="hi", reason="x", topic="greeting", confidence="high"))
    for i in range(3):
        _post(client, _msg(mid=f"b{i}"))
    assert app_module.current_mode() == "review"


def test_insights_and_knowledge_suggestions(client, monkeypatch, calls):
    _decision(monkeypatch, Decision(action="escalate", reply="", reason="x", topic="delivery"))
    _post(client, _msg(mid="k1", text="Sylhet e delivery koren?"))
    _login(client)
    data = client.get("/api/insights").json()
    assert data["total"] == 1 and data["by_topic"] == {"delivery": 1} and sum(data["by_hour"]) == 1
    _fake_llm(monkeypatch, {"gaps": [{"question": "Do you deliver to Sylhet?", "count": 1, "example": "Sylhet e?"}]})
    r = client.post("/api/knowledge/suggestions").json()
    assert r["suggestions"][0]["question"] == "Do you deliver to Sylhet?"
    r = client.post("/api/knowledge/add", json={"question": "Do you deliver to Sylhet?", "answer": "Yes, 2-3 days."})
    assert "- Q: Do you deliver to Sylhet?\n  A: Yes, 2-3 days." in r.json()["content"]
    assert client.get("/api/knowledge/suggestions").json()["suggestions"] == []
    assert "Daily summary" in insights.digest_text()


def test_studio_draft_approve_schedule_publish(client, monkeypatch, tg):
    published = []
    monkeypatch.setattr(fb_client_module, "publish_post", lambda text, link=None: published.append((text, link)) or "111_9")
    _pair(client, tg)
    _fake_llm(monkeypatch, {"drafts": ["Eid offer post", "Second idea", "Third"]})
    assert client.post("/api/posts/generate", json={"brief": "Eid offer"}).json()["drafts"][0] == "Eid offer post"
    assert client.post("/api/posts", json={"text": "x", "link": "javascript:alert(1)"}).status_code == 422
    import time as _t

    later = _t.time() + 3600
    post = client.post("/api/posts", json={"text": "Eid offer post", "scheduled_at": later}).json()
    assert post["status"] == db.POST_DRAFT
    tg.clear()
    assert client.post(f"/api/posts/{post['id']}/submit").json()["status"] == db.POST_PENDING
    approval = tg[-1][1]
    assert approval["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"pa:{post['id']}"
    _press(f"pa:{post['id']}")
    assert db.get_post(post["id"])["status"] == db.POST_SCHEDULED and published == []
    for due in db.claim_due_posts(later + 1):
        studio._publish(due)
    done = db.get_post(post["id"])
    assert done["status"] == db.POST_PUBLISHED and done["fb_post_id"] == "111_9" and published == [("Eid offer post", None)]
    assert client.patch(f"/api/posts/{post['id']}", json={"text": "edit"}).status_code == 409
    now_post = client.post("/api/posts", json={"text": "Now"}).json()
    assert client.post(f"/api/posts/{now_post['id']}/approve").json()["status"] == db.POST_PUBLISHED


def test_telegram_commands(client, tg):
    _pair(client, tg)
    db.set_setting("mode", "auto")
    telegram_bot.handle_update({"message": {"chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER},
                                            "text": "/pause"}})
    assert app_module.current_mode() == "review"
    telegram_bot.handle_update({"message": {"chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER},
                                            "text": "/status"}})
    assert "Review first" in tg[-1][1]["text"]
    telegram_bot.handle_update({"message": {"chat": {"id": 1, "type": "private"}, "from": {"id": 1},
                                            "text": "/resume"}})
    assert app_module.current_mode() == "review"  # strangers cannot


def test_new_endpoints_need_login(client):
    for method, path in (("get", "/api/voice"), ("post", "/api/voice/learn"), ("get", "/api/people"),
                         ("delete", "/api/people/1"), ("get", "/api/assistant"), ("put", "/api/assistant"),
                         ("get", "/api/insights"), ("post", "/api/knowledge/add"), ("get", "/api/posts"),
                         ("post", "/api/posts"), ("post", "/api/posts/1/approve")):
        assert getattr(client, method)(path).status_code == 401, path


def test_people_backfilled_from_earlier_messages(client):
    db.insert_event(platform="facebook", channel="dm", external_id="old1", sender_id="7", text="a", status=db.SENT)
    db.insert_event(platform="facebook", channel="dm", external_id="old2", sender_id="7", text="b", status=db.SENT)
    assert db.backfill_contacts() == 1
    [c] = db.list_contacts()
    assert c["sender_id"] == "7" and c["message_count"] == 2
    assert db.backfill_contacts() == 0  # only once


def test_threads_group_messages_per_person(client, monkeypatch, calls):
    db.set_setting("mode", "review")
    _decision(monkeypatch, Decision(action="reply", reply="Hi", reason="x"))
    _post(client, _msg(mid="a1", text="first from 999"))
    _post(client, _msg(mid="a2", text="second from 999"))
    _post(client, _msg(mid="b1", text="hello from 555", sender="555"))
    _login(client)
    threads = client.get("/api/threads").json()
    assert [t["sender_id"] for t in threads] == ["555", "999"]
    t999 = threads[1]
    assert t999["count"] == 2 and t999["pending"] == 2 and t999["last"]["text"] == "second from 999"
    client.post(f"/api/events/{t999['last']['id']}/approve")
    t999 = next(t for t in client.get("/api/threads").json() if t["sender_id"] == "999")
    assert t999["pending"] == 1
    assert [t["sender_id"] for t in client.get("/api/threads", params={"q": "hello"}).json()] == ["555"]
    client.post(f"/api/events/{db.list_events(sender_id='555')[0]['id']}/resolve")
    assert [t["sender_id"] for t in client.get("/api/threads", params={"needs": True}).json()] == ["999"]
    thread = client.get("/api/threads/facebook/999").json()
    assert [e["text"] for e in thread["events"]] == ["first from 999", "second from 999"]
    assert thread["contact"]["message_count"] == 2
    assert client.get("/api/threads/facebook/nobody").status_code == 404


def test_real_name_from_profile_and_avatar_proxy(client, monkeypatch, calls):
    import profiles

    monkeypatch.setattr(fb_client_module, "user_profile", lambda psid: {
        "first_name": "Rahim", "last_name": "Uddin", "name": "Rahim Uddin",
        "profile_pic": "https://platform-lookaside.fbsbx.com/platform/profilepic/?psid=999"})
    _decision(monkeypatch, Decision(action="escalate", reply="", reason="x"))
    _post(client, _msg(mid="n1"))
    _login(client)
    [person] = client.get("/api/people").json()
    assert person["name"] == "Rahim Uddin" and db.list_events()[0]["sender_name"] == "Rahim Uddin"
    assert client.get("/api/threads").json()[0]["name"] == "Rahim Uddin"

    class FakeResp:
        status_code = 200
        headers = {"content-type": "image/jpeg"}
        content = b"\xff\xd8jpeg"
        url = "https://scontent.xx.fbcdn.net/v/pic.jpg"

    monkeypatch.setattr(profiles._http, "get", lambda url: FakeResp())
    profiles._avatars.clear()
    r = client.get(f"/api/people/{person['id']}/avatar")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content == b"\xff\xd8jpeg"
    monkeypatch.setattr(fb_client_module, "user_profile", lambda psid: {"profile_pic": "https://evil.example/x.jpg"})
    profiles._avatars.clear()
    assert client.get(f"/api/people/{person['id']}/avatar").status_code == 404
    client.patch(f"/api/people/{person['id']}", json={"name": "Rahim bhai"})
    monkeypatch.setattr(fb_client_module, "user_profile", lambda psid: {"name": "Rahim Uddin"})
    assert profiles.ensure("facebook", "999")["name"] == "Rahim bhai"
    assert client.post(f"/api/people/{person['id']}/refresh").json()["name"] == "Rahim Uddin"


def test_holding_reply_then_owner_follow_up(client, monkeypatch, calls, tg):
    _pair(client, tg)
    _decision(monkeypatch, Decision(action="reply", reply="Ami check kore janacchi!", reason="no stock info",
                                    topic="availability", confidence="high", emotion="curious", follow_up=True))
    _post(client, _msg(mid="f1", text="Blue ta ki stock e ache?"))
    ev = db.list_events()[0]
    assert ev["status"] == db.FOLLOW_UP and ev["emotion"] == "curious"
    assert calls == [("send", "999", "Ami check kore janacchi!")]
    note = next(p for m, p in tg if m == "sendMessage" and p["text"].startswith(f"#{ev['id']}"))
    assert "please follow up" in note["text"] and "Agent's reply (sent)" in note["text"]
    _login(client)
    assert client.post(f"/api/events/{ev['id']}/approve").status_code == 409  # never re-sends the holding reply
    assert [t["pending"] for t in client.get("/api/threads").json()] == [1]
    r = client.post(f"/api/events/{ev['id']}/reply", json={"text": "Ji ache, 2ta!"})
    out = r.json()
    assert out["text"] is None and out["reply"] == "Ji ache, 2ta!" and out["status"] == db.SENT
    assert db.get_event(ev["id"])["status"] == db.RESOLVED and db.get_event(ev["id"])["reply"] == "Ami check kore janacchi!"
    assert calls[-1] == ("send", "999", "Ji ache, 2ta!")
    thread = client.get("/api/threads/facebook/999").json()["events"]
    assert [e["reply"] for e in thread] == ["Ami check kore janacchi!", "Ji ache, 2ta!"]
    assert client.get("/api/threads", params={"needs": True}).json() == []
    assert client.get("/api/stats").json()["total_24h"] == 1  # the outgoing message is not counted as incoming
    assert client.get("/api/insights").json()["by_emotion"] == {"curious": 1}


def test_conversation_history_and_training_reach_the_prompt(client, monkeypatch, calls):
    seen = []

    def fake_decide(*a, **k):
        seen.append(k)
        return Decision(action="reply", reply="Bhalo achi, apni?", reason="small talk", topic="greeting")

    monkeypatch.setattr(app_module, "decide", fake_decide)
    _login(client)
    client.put("/api/training", json={"scope": "conversation", "persona": "Warm older brother", "rules": ["Never promise discounts", " "]})
    assert client.get("/api/training").json() == {"scope": "conversation", "persona": "Warm older brother",
                                                   "rules": ["Never promise discounts"]}
    _post(client, _msg(mid="h1", text="Assalamualaikum"))
    _post(client, _msg(mid="h2", text="kemon achen?"))
    ctx = seen[-1]["context"]
    assert "<persona>\nWarm older brother" in ctx and "- Never promise discounts" in ctx
    assert "Customer: Assalamualaikum\nPage: Bhalo achi, apni?" in ctx and "kemon achen" not in ctx.split("<conversation_so_far>")[1]
    assert seen[-1]["scope"] == "conversation"
    client.put("/api/training", json={"scope": "business"})
    _post(client, _msg(mid="h3", text="price?"))
    assert seen[-1]["scope"] == "business"
    client.put("/api/training", json={"scope": "personal"})
    _post(client, _msg(mid="h4", text="ki korish?"))
    assert seen[-1]["scope"] == "personal"
    assert "Them: Assalamualaikum\nMe: Bhalo achi, apni?" in seen[-1]["context"]


def test_playground_conversation(client, monkeypatch):
    seen = []
    monkeypatch.setattr("api.decide", lambda *a: seen.append(a) or Decision(
        action="reply", reply="Congratulations!", reason="x", emotion="excited"))
    _login(client)
    r = client.post("/api/playground", json={"channel": "dm", "text": "I got the job!",
                                             "history": [{"role": "customer", "text": "hi"}, {"role": "page", "text": "Hello!"}]})
    assert r.json()["emotion"] == "excited" and "Customer: hi\nPage: Hello!" in seen[0][3]


def test_prompt_keeps_honesty_and_scope():
    import agent as agent_module

    full = agent_module.system_prompt("", "conversation")
    assert "Never claim to be human" in full and "Emotions first" in full and "{" not in full.split("<page_information>")[0][-5:]
    assert "business questions only" in agent_module.system_prompt("", "business")
    personal = agent_module.system_prompt("<persona>\nx\n</persona>", "personal")
    assert "AS the owner" in personal and "never deny being an AI" in personal and "How can I help you" in personal
    assert "Never commit the owner" in personal and "<about_the_owner>" in personal and "Emotions first" not in personal
    assert '"Me" lines are the owner' in personal and "{" not in personal.split("<about_the_owner>")[0][-5:]


def test_ai_provider_settings_api(client):
    import ai_provider

    _login(client)
    assert client.get("/api/ai").json()["source"] == ".env"
    r = client.put("/api/ai", json={"provider": "mistral", "model": "m-1", "api_key": "placeholder-key-9"})
    assert r.status_code == 200 and r.json()["has_key"] and "placeholder-key-9" not in r.text
    got = client.get("/api/ai")
    assert got.json()["provider"] == "mistral" and "placeholder-key-9" not in got.text
    assert client.get("/api/settings").json()["llm_model"] == "m-1"
    bad = client.put("/api/ai", json={"provider": "mistral", "model": "m-1", "base_url": "https://other.example.test/v1"})
    assert bad.status_code == 400 and "key" in bad.json()["detail"]
    assert client.put("/api/ai", json={"provider": "openai", "model": "x", "base_url": "http://example.test",
                                       "api_key": "k"}).status_code == 400
    assert client.post("/api/ai/reset").json()["source"] == ".env"
    client.delete("/api/ai/key/mistral")
    ai_provider._invalidate()


def test_timing_plan_is_human_shaped():
    import random

    import timing

    cfg = {**timing.DEFAULTS, "busy_chance": 0.0}
    now = 1_000_000.0
    calm = timing.plan("kemon acho?", "bhalo, tui?", "happy", None, now, cfg, random.Random(1))
    assert now < calm["seen_at"] <= calm["typing_at"] < calm["send_at"]
    assert cfg["min_seconds"] <= calm["send_at"] - now <= cfg["max_seconds"]
    long_reply = timing.plan("kemon acho?", "x" * 100, "happy", None, now, cfg, random.Random(1))
    assert long_reply["send_at"] > calm["send_at"]  # more to type, later
    upset = timing.plan("kemon acho?", "x" * 100, "angry", None, now, cfg, random.Random(1))
    assert upset["send_at"] < long_reply["send_at"]  # upset people get a quicker answer
    live = timing.plan("kemon acho?", "x" * 100, "happy", now - 30, now, cfg, random.Random(1))
    assert live["send_at"] < long_reply["send_at"]  # an active chat is quicker
    capped = timing.plan("x" * 3000, "x" * 3000, "neutral", None, now, {**cfg, "max_seconds": 3600}, random.Random(1))
    assert capped["send_at"] - now == 30  # hard cap, whatever max_seconds says
    off = timing.plan("hi", "hello", cfg=({**cfg, "enabled": False}), now=now)
    assert off["send_at"] == now


def test_timing_sleep_hours():
    import datetime

    import timing

    cfg = {**timing.DEFAULTS, "sleep_enabled": True, "sleep_start": "23:00", "sleep_end": "07:00"}
    tz = timing.agent_timezone()  # sleep hours are in the owner's timezone, not the server's
    night = datetime.datetime(2026, 12, 11, 2, 30, tzinfo=tz).timestamp()
    wake = timing.sleep_until(night, cfg)
    assert datetime.datetime.fromtimestamp(wake, tz).hour == 7
    p = timing.plan("hi", "hello", now=night, cfg=cfg)
    # Sleep hours no longer hold an auto-reply: out within the 30 s cap.
    assert p["send_at"] <= night + 30 and p["seen_at"] <= p["typing_at"] <= p["send_at"]
    assert timing.sleep_until(datetime.datetime(2026, 12, 11, 12, 0, tzinfo=tz).timestamp(), cfg) is None


def test_waiting_reply_goes_out_later_with_seen_and_typing(client, monkeypatch, calls):
    _login(client)
    client.put("/api/settings", json={"mode": "auto"})
    assert client.put("/api/timing", json={"enabled": True, "busy_chance": 0}).json()["enabled"] is True
    _decision(monkeypatch, Decision(action="reply", reply="Amra 10am-8pm khola", reason="hours", follow_up=True))
    _post(client, _msg())
    [ev] = db.list_events()
    assert ev["status"] == db.WAITING and ev["send_at"] > time.time() and calls == []  # not instantly

    sig = app_module._signals[ev["id"]]
    for action, at in (("mark_seen", sig["seen_at"]), ("typing_on", sig["typing_at"])):
        for e, a in app_module._signals_due(at + 0.01):
            app_module._signal(e, a)
    assert ("action", "999", "mark_seen") in calls and ("action", "999", "typing_on") in calls

    [due] = db.claim_due_replies(ev["send_at"] + 1)
    out = app_module.deliver(due)
    assert out["status"] == db.FOLLOW_UP and ("send", "999", "Amra 10am-8pm khola") in calls
    assert db.claim_due_replies(time.time() + 99999) == []


def test_quick_messages_are_answered_together(client, monkeypatch, calls):
    _login(client)
    client.put("/api/settings", json={"mode": "auto"})
    client.put("/api/timing", json={"enabled": True})
    seen = []

    def fake_decide(*a, **k):
        seen.append(k["context"])
        return Decision(action="reply", reply="bhalo, tui?", reason="chat")

    monkeypatch.setattr(app_module, "decide", fake_decide)
    _post(client, _msg(mid="b1", text="hey"))
    _post(client, _msg(mid="b2", text="kemon achis?"))
    first, second = sorted(db.list_events(), key=lambda e: e["id"])
    assert first["status"] == db.MERGED and second["status"] == db.WAITING
    assert "Customer: hey" in seen[-1]  # the second decision saw the whole burst
    assert [e["id"] for e in db.claim_due_replies(time.time() + 99999)] == [second["id"]]


def test_owner_can_send_now_or_hold_a_waiting_reply(client, monkeypatch, calls):
    _login(client)
    client.put("/api/settings", json={"mode": "auto"})
    client.put("/api/timing", json={"enabled": True, "combine": False})
    _decision(monkeypatch, Decision(action="reply", reply="Hello!", reason="hi"))
    _post(client, _msg(mid="w1", sender="1"))
    _post(client, _msg(mid="w2", sender="2"))
    a, b = sorted(db.list_events(), key=lambda e: e["id"])
    assert client.post(f"/api/events/{a['id']}/approve").json()["status"] == db.SENT  # send now
    assert ("send", "1", "Hello!") in calls
    assert client.post(f"/api/events/{b['id']}/hold").json()["status"] == db.DRAFT
    assert client.post(f"/api/events/{b['id']}/hold").status_code == 409
    assert db.claim_due_replies(time.time() + 99999) == []  # neither goes out again


def test_mode_change_holds_waiting_reply(client, monkeypatch, calls):
    _login(client)
    client.put("/api/settings", json={"mode": "auto"})
    client.put("/api/timing", json={"enabled": True})
    _decision(monkeypatch, Decision(action="reply", reply="Hello!", reason="hi"))
    _post(client, _msg())
    client.put("/api/settings", json={"mode": "review"})
    [due] = db.claim_due_replies(time.time() + 99999)
    assert app_module.deliver(due)["status"] == db.DRAFT and not [c for c in calls if c[0] == "send"]


def test_interrupted_send_is_never_repeated(client):
    ev = db.insert_event(platform="facebook", channel="dm", external_id="x1", sender_id="9", text="hi",
                         status=db.SENDING, reply="Hello", action="reply")
    assert db.release_stuck_sending() == 1
    assert db.get_event(ev["id"])["status"] == db.ERROR


def _signed(payload: dict, secret: str = "test-secret") -> str:
    import base64

    enc = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    body = enc(json.dumps(payload).encode())
    sig = enc(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
    return f"{sig}.{body}"


def test_public_legal_pages_need_no_login_and_escape_details(client):
    _login(client)
    client.put("/api/legal", json={"operator_name": "<b>Shop</b>", "contact_email": "owner@example.test"})
    client.post("/api/logout")
    for path in ("/privacy", "/terms", "/data-deletion"):
        r = client.get(path)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert "&lt;b&gt;Shop&lt;/b&gt;" in r.text and "<b>Shop</b>" not in r.text
    assert "owner@example.test" in client.get("/privacy").text
    assert client.put("/api/legal", json={"contact_email": "x"}).status_code in (401, 422)


def test_data_deletion_callback(client, monkeypatch):
    monkeypatch.setattr(app_module.settings, "app_secret", "test-secret")
    db.touch_contact("facebook", "4242", "Someone")
    db.insert_event(platform="facebook", channel="dm", external_id="d1", sender_id="4242", text="hi", status=db.SENT)
    r = client.post("/data-deletion/callback", data={"signed_request": _signed(
        {"algorithm": "HMAC-SHA256", "user_id": "4242", "issued_at": 1})})
    assert r.status_code == 200
    out = r.json()
    assert out["confirmation_code"] and out["url"].endswith(f"/data-deletion?code={out['confirmation_code']}")
    assert db.find_contact("facebook", "4242") is None and db.list_events() == []
    status = client.get(f"/data-deletion?code={out['confirmation_code']}").text
    assert "was deleted" in status and "4242" not in db.get_setting("deletion_requests")
    bad = client.post("/data-deletion/callback", data={"signed_request": _signed({"algorithm": "HMAC-SHA256"}, "wrong")})
    assert bad.status_code == 400


def test_delete_my_data_message_goes_to_the_owner(client, monkeypatch, calls):
    def never(*a, **k):
        raise AssertionError("the agent must not answer a deletion request")

    monkeypatch.setattr(app_module, "decide", never)
    _post(client, _msg(text="Please delete my data"))
    [ev] = db.list_events()
    assert ev["status"] == db.ESCALATED and "deletion" in ev["reason"] and calls == []


@pytest.fixture
def graph(monkeypatch):
    import page_control

    seen = []
    answers = {}

    def fake(method, path, params=None):
        seen.append((method, path, params or {}))
        for key, value in answers.items():
            if key == (method, path) or key == path:
                if isinstance(value, Exception):
                    raise value
                return value
        return {"success": True}

    monkeypatch.setattr(page_control, "page_call", fake)
    monkeypatch.setattr(page_control.settings, "page_id", "111")
    return seen, answers


def test_page_profile_rules(client, graph):
    seen, answers = graph
    answers["111"] = {"id": "111", "name": "Shop", "about": "Hi"}
    _login(client)
    assert client.get("/api/page/profile").json()["name"] == "Shop"
    assert client.patch("/api/page/profile", json={"about": "x" * 101}).status_code == 422
    assert client.patch("/api/page/profile", json={"website": "example.test"}).status_code == 400
    assert client.patch("/api/page/profile", json={"hours": {"mon_1_open": "9am"}}).status_code == 400
    ok = client.patch("/api/page/profile", json={"about": "Open daily", "hours": {"mon_1_open": "09:00", "mon_1_close": "18:00"}})
    assert ok.status_code == 200
    post = [s for s in seen if s[0] == "POST"][-1]
    assert post[2]["about"] == "Open daily" and json.loads(post[2]["hours"]) == {"mon_1_open": "09:00", "mon_1_close": "18:00"}


def test_posts_and_comments_only_for_this_page(client, graph):
    from fb_client import GraphError

    seen, answers = graph
    answers["111/published_posts"] = {"data": [{"id": "111_5", "message": "Sale", "comments": {"summary": {"total_count": 3}}}],
                                      "paging": {"cursors": {"after": "c1"}, "next": "https://x"}}
    answers["111_5/comments"] = {"data": [{"id": "5_9", "message": "price?", "from": {"id": "222", "name": "A"}, "can_hide": True}]}
    _login(client)
    r = client.get("/api/page/posts").json()
    assert r["posts"][0]["comments"] == 3 and r["next"] == "c1"
    assert client.get("/api/page/posts/111_5/comments").json()["comments"][0]["can_hide"] is True
    assert client.delete("/api/page/posts/999_5").status_code == 400  # another Page's post
    assert client.patch("/api/page/posts/111_5", json={"message": "New text"}).status_code == 200
    assert client.post("/api/page/comments/5_9/hidden", json={"hidden": True}).json()["hidden"] is True
    assert ("POST", "5_9", {"is_hidden": "true"}) in seen
    assert client.delete("/api/page/comments/5_9").status_code == 200
    answers[("POST", "111_5")] = GraphError(100, "An app can only update a Page post if the post was made using that app")
    bad = client.patch("/api/page/posts/111_5", json={"message": "x"})
    assert bad.status_code == 502 and "made using that app" in bad.json()["detail"]


def test_insights_skip_unavailable_metrics(client, graph):
    from fb_client import GraphError

    seen, answers = graph
    answers["111"] = {"followers_count": 40, "fan_count": 38}
    answers["111/insights"] = {"data": []}
    _login(client)
    r = client.get("/api/page/insights").json()
    assert r["available"] is False and "100 or more likes" in r["note"] and r["followers"] == 40
    answers["111/insights"] = GraphError(100, "The value must be a valid insights metric")
    assert client.get("/api/page/insights").status_code == 200


def test_image_proxy_only_fetches_facebook_hosts(client):
    _login(client)
    assert client.get("/api/page/image", params={"url": "https://evil.example.test/x.jpg"}).status_code == 404
    assert client.get("/api/page/image", params={"url": "http://scontent.xx.fbcdn.net/x.jpg"}).status_code == 404


@pytest.mark.parametrize("kind", ["USER", "SYSTEM_USER"])
def test_page_token_derived_from_user_tokens(monkeypatch, kind):
    fbc = fb_client_module
    monkeypatch.setattr(fbc, "_page_token", None)
    monkeypatch.setattr(fbc, "inspect_token", lambda t: {"is_valid": True, "type": kind, "expires_at": 0})
    monkeypatch.setattr(fbc, "_get", lambda path, token, params=None: {"access_token": "derived-page", "name": "P"})
    assert fbc.page_token() == "derived-page"
