"""Regression tests for the misc bugfix pass (auth/proxy, 500s, memory,
voice, importer, Graph token invalidation, streamed image caps)."""
import asyncio
import base64
import functools
import hashlib
import hmac
import json
import sys
import threading
import time
import types
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import auth
import bus
import config
import db
import fb_client
import importer
import jobs
import legal
import memory
import profiles
import security
import telegram_bot
import training
import voice
from config import settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def clean_db():
    db.init(":memory:")
    db.clear_all()
    yield
    db.clear_all()


# --- HIGH6: login lockout / X-Forwarded-For ---------------------------------

def test_client_ip_ignores_spoofed_forwarded_for_header():
    request = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.9"),
        headers={"x-forwarded-for": "198.51.100.1"},
    )
    assert auth.client_ip(request) == "203.0.113.9"


def test_uvicorn_proxy_headers_only_trust_private_proxy_and_read_chain_from_right():
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    trusted = "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

    async def run(peer, xff):
        seen = {}

        async def app(scope, receive, send):
            seen["client"] = scope["client"]

        middleware = ProxyHeadersMiddleware(app, trusted_hosts=trusted)
        scope = {"type": "http", "client": (peer, 1234),
                 "headers": [(b"x-forwarded-for", xff.encode())]}
        await middleware(scope, None, None)
        return seen["client"][0]

    # Behind the Docker bridge / Caddy (private peer), an appending proxy
    # produces "spoofed, real": the real address must win.
    assert asyncio.run(run("172.18.0.1", "198.51.100.1, 203.0.113.9")) == "203.0.113.9"
    # A public peer talking to the app directly cannot spoof at all.
    assert asyncio.run(run("203.0.113.9", "198.51.100.1")) == "203.0.113.9"
    # Overwritten header from the proxy: just the real client.
    assert asyncio.run(run("127.0.0.1", "203.0.113.9")) == "203.0.113.9"


def test_deploy_files_do_not_trust_all_forwarded_ips():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "--forwarded-allow-ips='*'" not in dockerfile
    assert '--forwarded-allow-ips="*"' not in dockerfile
    assert "172.16.0.0/12" in dockerfile
    caddyfile = (ROOT / "Caddyfile").read_text()
    assert "header_up X-Forwarded-For {remote_host}" in caddyfile
    deploy = (ROOT / "DEPLOY.md").read_text()
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in deploy
    assert "AGENT_TIMEZONE=Asia/Dhaka" in deploy
    assert "AGENT_TIMEZONE=Asia/Dhaka" in (ROOT / "fb_agent" / ".env.example").read_text()


def test_login_lockout_still_trips_and_prunes():
    auth._failures.clear()
    for _ in range(auth.MAX_FAILURES):
        auth.record_failure("203.0.113.9")
    assert auth.too_many_failures("203.0.113.9")
    assert not auth.too_many_failures("203.0.113.10")
    auth.clear_failures("203.0.113.9")
    assert not auth.too_many_failures("203.0.113.9")
    auth._failures.clear()


# --- HIGH6b: non-ASCII / malformed input must not 500 ------------------------

def test_constant_time_equals_handles_non_ascii():
    # Login username and hub.verify_token comparisons use this helper.
    assert auth.constant_time_equals("ঢাকা", "ঢাকা")
    assert not auth.constant_time_equals("ঢাকা", "admin")
    assert not auth.constant_time_equals("admin", "ঢাকা")
    assert not auth.constant_time_equals(None, "admin")
    assert not auth.constant_time_equals("admin", None)
    assert auth.constant_time_equals(settings.verify_token, settings.verify_token)
    assert not auth.constant_time_equals("ঢাকা-verify", settings.verify_token)


def _signed(payload_bytes: bytes) -> str:
    # parse_signed_request verifies over the payload segment exactly as sent.
    segment = base64.urlsafe_b64encode(payload_bytes).decode().rstrip("=")
    sig = hmac.new(settings.app_secret.encode(), segment.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode().rstrip("=") + "." + segment


@pytest.mark.parametrize("payload", [b"[1, 2]", b'"hello"', b"42", b"null", b"true"])
def test_signed_request_non_object_payload_rejected_not_500(payload):
    with pytest.raises(legal.SignedRequestError):
        legal.parse_signed_request(_signed(payload))


def test_signed_request_valid_object_still_parses():
    payload = json.dumps({"algorithm": "HMAC-SHA256", "user_id": "123"}).encode()
    assert legal.parse_signed_request(_signed(payload))["user_id"] == "123"
    with pytest.raises(legal.SignedRequestError):
        legal.parse_signed_request("not-a-signed-request")
    with pytest.raises(legal.SignedRequestError):
        legal.parse_signed_request(None)  # type: ignore[arg-type]


def test_deletion_status_non_ascii_code_not_500(clean_db):
    assert "Request not found" in legal.deletion_html("ঢাকা")


def test_totp_non_ascii_digits_not_500():
    assert security._check_totp("JBSWY3DPEHPK3PXP", "١٢٣٤٥٦") is False


# --- config timezone ----------------------------------------------------------

def test_agent_timezone_default_valid_and_fallback(monkeypatch):
    monkeypatch.delenv("AGENT_TIMEZONE", raising=False)
    assert config.Settings().timezone == "Asia/Dhaka"
    monkeypatch.setenv("AGENT_TIMEZONE", "Europe/London")
    s = config.Settings()
    assert s.timezone == "Europe/London" and str(s.tzinfo) == "Europe/London"
    monkeypatch.setenv("AGENT_TIMEZONE", "Not/AZone")
    s = config.Settings()
    assert s.timezone == "Asia/Dhaka" and str(s.tzinfo) == "Asia/Dhaka"


# --- MED12: history / memory / voice -----------------------------------------

def test_history_excludes_unsent_resolved_reply(clean_db):
    def ev(external_id, **kw):
        return db.insert_event(platform="facebook", channel="dm", external_id=external_id,
                               sender_id="42", **kw)

    ev("h1", text="price?", status=db.RESOLVED, reply="UNSENT SUGGESTION", handled_by="admin", action="reply")
    ev("h2", text="thanks", status=db.SENT, reply="sent reply", handled_by="agent", action="reply")
    ev("h3", text="stock?", status=db.FOLLOW_UP, reply="holding reply", handled_by="agent", action="reply")
    current = ev("h4", text="hello again", status=db.THINKING)
    history = training.history_for(current)
    assert "UNSENT SUGGESTION" not in history
    assert "sent reply" in history
    assert "holding reply" in history


def _memory_event(clean_db, status=db.FOLLOW_UP):
    contact = db.touch_contact("facebook", "42", "Rahim")
    event = db.insert_event(platform="facebook", channel="dm", external_id="m1", sender_id="42",
                            text="blue shirt M ache?", status=status,
                            reply="check kore janacchi", handled_by="agent", action="reply")
    return contact, event


def test_memory_includes_follow_up_and_dedupes_facts(clean_db, monkeypatch):
    import agent

    contact, event = _memory_event(clean_db)
    db.add_facts(contact["id"], ["Wants the blue shirt in size M"], event["id"])
    seen = []

    def fake_ask_json(system, content, schema, **kw):
        seen.append(content)
        return schema.model_validate({
            "summary": "Asks about shirts.",
            "new_facts": ["wants the blue shirt in size M.",  # duplicate of saved
                          "Prefers cash on delivery",
                          "Prefers cash on delivery",        # duplicate in batch
                          "  "],
        })

    monkeypatch.setattr(agent, "ask_json", fake_ask_json)
    memory.update_after(event)
    assert "check kore janacchi" in seen[0]  # FOLLOW_UP holding reply was sent
    facts = [f["text"] for f in db.list_facts(contact["id"])]
    assert facts.count("Wants the blue shirt in size M") == 1
    assert facts.count("Prefers cash on delivery") == 1
    assert len(facts) == 2
    assert db.get_contact(contact["id"])["summary"] == "Asks about shirts."


def test_memory_updates_for_same_person_do_not_run_concurrently(clean_db, monkeypatch):
    import agent

    contact, event = _memory_event(clean_db, status=db.SENT)
    active = {"now": 0, "max": 0}
    guard = threading.Lock()

    def fake_ask_json(system, content, schema, **kw):
        with guard:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.05)
        with guard:
            active["now"] -= 1
        return schema.model_validate({"summary": "S", "new_facts": ["Same fact"]})

    monkeypatch.setattr(agent, "ask_json", fake_ask_json)
    threads = [threading.Thread(target=memory.update_after, args=(event,)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert active["max"] == 1
    assert [f["text"] for f in db.list_facts(contact["id"])] == ["Same fact"]


def _voice_pool(n=1000):
    return [{"id": i, "source": "live", "created_at": float(n - i),
             "text": f"q{i}", "reply": f"a{i}", "draft": None,
             "channel": "dm", "platform": "facebook"} for i in range(n)]


def test_voice_relearn_past_1000_example_cap(clean_db, monkeypatch):
    pool = _voice_pool()
    submitted = []
    monkeypatch.setattr(voice, "examples", lambda limit=1000, relationship=None: pool[:limit])
    monkeypatch.setattr(voice.jobs, "submit", lambda fn, *a, **k: submitted.append(fn))

    # Learned from the newest example 15 replies ago, count already at cap.
    db.set_setting("voice_learned_from", "1000")
    db.set_setting("voice_learned_marker", voice._marker(pool[15]))
    voice.maybe_relearn()
    assert submitted == [voice.learn]

    # Only 5 new since the marker: no relearn.
    submitted.clear()
    db.set_setting("voice_learned_marker", voice._marker(pool[5]))
    voice.maybe_relearn()
    assert submitted == []

    # Legacy profile (count at cap, no marker): relearn once to set a marker.
    db.set_setting("voice_learned_from", "1000")
    db.delete_setting("voice_learned_marker")
    voice.maybe_relearn()
    assert submitted == [voice.learn]
    assert db.get_setting("voice_learned_marker") == voice._marker(pool[0])


# --- MED13: derived Page token invalidation -----------------------------------

class _FakeGraphClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _next(self, method, url, **kw):
        self.calls.append((method, url, kw))
        status, payload = self.responses.pop(0)
        request = httpx.Request(method, url)
        return httpx.Response(status, json=payload, request=request)

    def get(self, url, **kw):
        return self._next("GET", url, **kw)

    def post(self, url, **kw):
        return self._next("POST", url, **kw)

    def request(self, method, url, **kw):
        return self._next(method, url, **kw)


_AUTH_ERROR = {"error": {"code": 190, "type": "OAuthException", "message": "token revoked"}}


def _fresh_token_derivation(monkeypatch):
    monkeypatch.setattr(fb_client, "_page_token", "stale-token")
    monkeypatch.setattr(fb_client, "inspect_token",
                        lambda token: {"is_valid": True, "type": "USER", "expires_at": 0})
    monkeypatch.setattr(fb_client, "_get",
                        lambda path, token, params=None: {"access_token": "fresh-token", "name": "Page"})


def test_page_call_invalidates_and_rederives_token_on_auth_error(monkeypatch):
    _fresh_token_derivation(monkeypatch)
    fake = _FakeGraphClient([(401, _AUTH_ERROR), (200, {"id": "111"})])
    monkeypatch.setattr(fb_client, "_client", fake)
    assert fb_client.page_call("GET", "111") == {"id": "111"}
    assert [c[2]["headers"]["Authorization"] for c in fake.calls] == ["Bearer stale-token", "Bearer fresh-token"]
    assert fb_client._page_token == "fresh-token"


def test_post_invalidates_and_rederives_token_on_auth_error(monkeypatch):
    _fresh_token_derivation(monkeypatch)
    fake = _FakeGraphClient([(401, _AUTH_ERROR), (200, {"message_id": "m1"})])
    monkeypatch.setattr(fb_client, "_client", fake)
    assert fb_client.send_message("42", "hi") == {"message_id": "m1"}
    assert [c[2]["data"]["access_token"] for c in fake.calls] == ["stale-token", "fresh-token"]


def test_page_call_does_not_retry_non_auth_errors(monkeypatch):
    _fresh_token_derivation(monkeypatch)
    fake = _FakeGraphClient([(400, {"error": {"code": 100, "message": "bad field"}})])
    monkeypatch.setattr(fb_client, "_client", fake)
    with pytest.raises(fb_client.GraphError) as exc:
        fb_client.page_call("GET", "111")
    assert exc.value.code == 100
    assert len(fake.calls) == 1
    assert fb_client._page_token == "stale-token"


def test_page_call_retries_auth_error_only_once(monkeypatch):
    _fresh_token_derivation(monkeypatch)
    fake = _FakeGraphClient([(401, _AUTH_ERROR), (401, _AUTH_ERROR)])
    monkeypatch.setattr(fb_client, "_client", fake)
    with pytest.raises(fb_client.GraphError):
        fb_client.page_call("GET", "111")
    assert len(fake.calls) == 2


# --- importer -----------------------------------------------------------------

def test_importer_joins_consecutive_me_lines():
    examples, notes = importer.parse_examples(
        "them: hi\nthem: price koto?\nme: assalamualaikum\nme: 500 taka\nthem: ok\nme: order korben?")
    assert examples == [
        {"incoming": "hi price koto?", "reply": "assalamualaikum 500 taka", "draft": None},
        {"incoming": "ok", "reply": "order korben?", "draft": None},
    ]
    assert notes == []
    # Untagged lines continue the previous speaker, including the owner.
    examples, _ = importer.parse_examples("them: hi\nme: hello\nkemon acho?")
    assert examples[0]["reply"] == "hello kemon acho?"


def test_importer_reimport_dedupes(clean_db):
    text = "them: hi\nme: hello\nthem: price?\nme: 500"
    assert importer.import_text(text)["added"] == 2
    again = importer.import_text(text)
    assert again["added"] == 0
    assert any("duplicate" in note for note in again["notes"])
    assert len(db.list_voice_examples()) == 2
    # Duplicates inside one paste are also skipped.
    assert importer.import_text("them: a\nme: b\nthem: a\nme: b")["added"] == 1


# --- streamed image caps --------------------------------------------------------

def test_capped_client_aborts_oversized_download():
    def handler(request):
        return httpx.Response(200, headers={"content-type": "image/jpeg"},
                              content=b"x" * 100_000)

    client = profiles._CappedClient(transport=httpx.MockTransport(handler), trust_env=False)
    with pytest.raises(profiles._TooLarge):
        client.get("https://scontent.xx.fbcdn.net/x.jpg", max_bytes=1000)


def test_capped_client_refuses_redirect_off_meta():
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.example/x.jpg"})

    client = profiles._CappedClient(transport=httpx.MockTransport(handler), trust_env=False,
                                    follow_redirects=True,
                                    event_hooks={"response": [profiles._check_redirect]})
    with pytest.raises(profiles._Blocked):
        client.get("https://scontent.xx.fbcdn.net/x.jpg", max_bytes=1000)
    assert len(requests) == 1  # the redirect target was never requested


def test_fetch_image_enforces_cap_while_streaming(monkeypatch):
    profiles._images.clear()

    def handler(request):
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"x" * 5000)

    monkeypatch.setattr(profiles, "_image_http",
                        profiles._CappedClient(transport=httpx.MockTransport(handler), trust_env=False))
    monkeypatch.setattr(profiles, "IMAGE_MAX_BYTES", 100)
    assert profiles.fetch_image("https://scontent.xx.fbcdn.net/big.png") is None
    profiles._images.clear()


# --- telegram duplicate approve / background safety -----------------------------

def test_telegram_duplicate_approve_sends_once(clean_db, monkeypatch):
    event = db.insert_event(platform="facebook", channel="dm", external_id="t1", sender_id="42",
                            text="hi", status=db.DRAFT, reply="hello", action="reply",
                            handled_by="agent")
    calls = []

    def fake_act(ev, action, text, by):
        calls.append(ev["id"])
        time.sleep(0.05)
        return db.update_event(ev["id"], status=db.SENT, handled_by=by)

    fake_app = types.ModuleType("app")
    fake_app.AlreadySent = type("AlreadySent", (Exception,), {})
    fake_app.act = fake_act
    fake_app.graph_error_text = lambda exc: str(exc)
    monkeypatch.setitem(sys.modules, "app", fake_app)

    results = []
    threads = [threading.Thread(
        target=lambda: results.append(telegram_bot._carry_out(event["id"], "approve")))
        for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == [event["id"]]
    assert sorted(result for _, result in results) == ["Already handled.", "Sent."]


def test_background_helpers_do_not_raise_on_bad_input(monkeypatch):
    bus.publish("event", {"bad": object()})  # unserialisable: dropped, not raised
    monkeypatch.setattr(jobs, "inline", True)
    jobs.submit(functools.partial(lambda: 1 / 0))  # partial has no __name__
