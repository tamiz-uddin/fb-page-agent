"""Phase 1 media understanding: capture, safe fetch, transcription/vision
with placeholder fallback, settings, and prompt labelling. All offline:
provider and Meta endpoints are faked with httpx transports / monkeypatches."""
import hashlib
import hmac
import io
import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

import agent
import ai_provider
import app as app_module
import db
import media
from agent import Decision
from connectors.base import Attachment
from connectors.facebook import FacebookConnector, _attachments, _placeholder
from connectors.instagram import InstagramConnector

VOICE_URL = "https://lookaside.fbsbx.com/voice.mp4"
IMAGE_URL = "https://scontent.xx.fbcdn.net/photo.jpg"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


def _post(client, messaging, obj="page"):
    body = json.dumps({"object": obj, "entry": [{"messaging": [messaging]}]}).encode()
    sig = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body,
                       headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})


def _enable_voice(monkeypatch, transcribe_text="ajke office e onek chap chilo"):
    db.set_setting("media_config", json.dumps({
        "voice_enabled": True, "image_enabled": False,
        "transcribe_base_url": "https://api.openai.com/v1", "transcribe_model": "whisper-1"}))
    monkeypatch.setattr(media, "_stored_key", lambda base: "test-key")
    monkeypatch.setattr(media, "fetch", lambda url, kind: (b"audio-bytes", "audio/mp4"))
    monkeypatch.setattr(media, "transcribe", lambda data, ctype, cfg=None: transcribe_text)


# --- Capture -------------------------------------------------------------------

def test_attachments_captured_with_url():
    msg = {"attachments": [{"type": "audio", "payload": {"url": VOICE_URL}},
                           {"type": "image", "payload": {"url": IMAGE_URL}},
                           {"type": "file", "title": "cv.pdf", "payload": {"url": "https://x/y"}},
                           {"type": "weird"}, "junk", None]}
    atts = _attachments(msg)
    assert [(a.kind, a.url) for a in atts] == [
        ("audio", VOICE_URL), ("image", IMAGE_URL), ("file", "https://x/y"),
        ("other", None), ("other", None), ("other", None)]
    assert _placeholder(msg) == "[voice message] [image] [file: cv.pdf] [attachment] [attachment] [attachment]"
    assert _attachments({"sticker_id": "1"}) == (Attachment(kind="sticker"),)
    assert _attachments({}) == ()


def test_facebook_and_instagram_parse_attachments():
    payload = {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": "9"}, "recipient": {"id": "111"},
         "message": {"mid": "m1", "attachments": [{"type": "audio", "payload": {"url": VOICE_URL}}]}}]}]}
    [item] = FacebookConnector().parse(payload)
    assert item.text == "[voice message]" and item.attachments[0].url == VOICE_URL

    payload["object"] = "instagram"
    payload["entry"][0]["messaging"][0]["message"] = {
        "mid": "m2", "attachments": [{"type": "image", "payload": {"url": IMAGE_URL}}]}
    [item] = InstagramConnector().parse(payload)
    assert item.platform == "instagram" and item.attachments[0].kind == "image"


def test_text_plus_attachment_keeps_both():
    msg = {"text": "eta dekho", "attachments": [{"type": "image", "payload": {"url": IMAGE_URL}}]}
    payload = {"object": "page", "entry": [{"messaging": [
        {"sender": {"id": "9"}, "recipient": {"id": "111"}, "message": {"mid": "m3", **msg}}]}]}
    [item] = FacebookConnector().parse(payload)
    assert item.text == "eta dekho" and item.attachments[0].kind == "image"


# --- Safe fetch ------------------------------------------------------------------

def _transport(handler):
    return httpx.MockTransport(handler)


def test_fetch_rejects_non_meta_and_http():
    for url in ("https://evil.example.com/x.mp4", "http://lookaside.fbsbx.com/x.mp4",
                "https://fbsbx.com.evil.com/x.mp4", "", "not a url"):
        with pytest.raises(media.MediaError):
            media.fetch(url, "audio", transport=_transport(lambda r: httpx.Response(200, content=b"x")))


def test_fetch_redirect_off_meta_refused_before_following():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.example.com/x.mp4"})

    with pytest.raises(media.MediaError):
        media.fetch(VOICE_URL, "audio", transport=_transport(handler))
    assert seen == [VOICE_URL]  # the off-Meta target was never requested


def test_fetch_caps_and_content_type():
    big = b"x" * (media.IMAGE_MAX_BYTES + 1)
    with pytest.raises(media.MediaError):
        media.fetch(IMAGE_URL, "image", transport=_transport(
            lambda r: httpx.Response(200, content=big, headers={"content-type": "image/jpeg"})))
    with pytest.raises(media.MediaError):  # declared length alone is enough
        media.fetch(IMAGE_URL, "image", transport=_transport(
            lambda r: httpx.Response(200, content=b"small",
                                     headers={"content-type": "image/jpeg",
                                              "content-length": str(media.IMAGE_MAX_BYTES + 1)})))
    with pytest.raises(media.MediaError):  # wrong content type
        media.fetch(IMAGE_URL, "image", transport=_transport(
            lambda r: httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})))
    with pytest.raises(media.MediaError):
        media.fetch(VOICE_URL, "audio", transport=_transport(
            lambda r: httpx.Response(404, content=b"gone", headers={"content-type": "audio/mp4"})))
    data, ctype = media.fetch(VOICE_URL, "audio", transport=_transport(
        lambda r: httpx.Response(200, content=b"abc", headers={"content-type": "audio/mp4; codecs=x"})))
    assert (data, ctype) == (b"abc", "audio/mp4")


# --- Transcription -----------------------------------------------------------------

def _cfg(**kw):
    base = dict(voice_enabled=True, image_enabled=False,
                transcribe_base_url="https://api.openai.com/v1", transcribe_model="whisper-1",
                transcribe_api_key="k", source=".env")
    return media.MediaConfig(**{**base, **kw})


def test_transcribe_success_and_failures():
    def ok(request):
        assert request.url.path.endswith("/audio/transcriptions")
        assert b"whisper-1" in request.content
        return httpx.Response(200, json={"text": "  kemon acho  "})

    assert media.transcribe(b"abc", "audio/mp4", _cfg(), transport=_transport(ok)) == "kemon acho"
    with pytest.raises(media.MediaError):
        media.transcribe(b"abc", "audio/mp4", _cfg(transcribe_api_key=""), transport=_transport(ok))
    with pytest.raises(media.MediaError):
        media.transcribe(b"abc", "audio/mp4", _cfg(),
                         transport=_transport(lambda r: httpx.Response(500, json={})))
    with pytest.raises(media.MediaError):
        media.transcribe(b"abc", "audio/mp4", _cfg(),
                         transport=_transport(lambda r: httpx.Response(200, json={"text": "  "})))


# --- Understand orchestration --------------------------------------------------------

def test_flag_off_is_placeholder_parity(client, monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: calls.append(k) or Decision(action="reply", reply="accha", reason="r"))
    monkeypatch.setattr(media, "fetch", lambda *a: pytest.fail("fetch must not run when flags are off"))
    r = _post(client, {"sender": {"id": "9"}, "message": {
        "mid": "v-off", "attachments": [{"type": "audio", "payload": {"url": VOICE_URL}}]}})
    assert r.status_code == 200
    [ev] = db.list_events()
    assert ev["text"] == "[voice message]" and ev["media_kind"] == "audio"
    assert ev["media_status"] == "skipped" and ev["media_text"] is None
    assert calls[0]["text"] == "[voice message]" and calls[0]["media_understood"] is False
    assert calls[0]["image"] is None


def test_voice_note_transcribed_end_to_end(client, monkeypatch):
    _enable_voice(monkeypatch)
    calls = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: calls.append(k) or Decision(action="reply", reply="uff rest nao", reason="r"))
    r = _post(client, {"sender": {"id": "9"}, "message": {
        "mid": "v-on", "attachments": [{"type": "audio", "payload": {"url": VOICE_URL}}]}})
    assert r.status_code == 200
    [ev] = db.list_events()
    assert ev["media_status"] == "ok"
    assert ev["media_text"] == "[voice message, transcribed]: ajke office e onek chap chilo"
    assert ev["text"] == "[voice message]"  # original placeholder kept on the event
    assert calls[0]["text"] == ev["media_text"] and calls[0]["media_understood"] is True


def test_transcription_failure_falls_back_to_placeholder(client, monkeypatch):
    _enable_voice(monkeypatch)

    def boom(*a, **k):
        raise media.MediaError("provider down")

    monkeypatch.setattr(media, "transcribe", boom)
    calls = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: calls.append(k) or Decision(action="reply", reply="likhe pathao", reason="r"))
    _post(client, {"sender": {"id": "9"}, "message": {
        "mid": "v-fail", "attachments": [{"type": "audio", "payload": {"url": VOICE_URL}}]}})
    [ev] = db.list_events()
    assert ev["media_status"] == "failed" and ev["media_text"] is None
    assert calls[0]["text"] == "[voice message]"  # reply still happens, as today


def test_image_described_and_passed_to_decide(client, monkeypatch):
    db.set_setting("media_config", json.dumps({
        "voice_enabled": False, "image_enabled": True,
        "transcribe_base_url": "", "transcribe_model": ""}))
    monkeypatch.setattr(media, "fetch", lambda url, kind: (b"jpeg-bytes", "image/jpeg"))
    monkeypatch.setattr(media, "downscale", lambda data, ctype: (data, ctype))
    monkeypatch.setattr(media, "describe_image", lambda data, ctype: "A red motorbike.")
    calls = []
    monkeypatch.setattr(app_module, "decide",
                        lambda *a, **k: calls.append(k) or Decision(action="reply", reply="arre wah", reason="r"))
    _post(client, {"sender": {"id": "9"}, "message": {
        "mid": "i-on", "attachments": [{"type": "image", "payload": {"url": IMAGE_URL}}]}})
    [ev] = db.list_events()
    assert ev["media_status"] == "ok" and ev["media_text"] == "[image, described]: A red motorbike."
    assert calls[0]["image"] == (b"jpeg-bytes", "image/jpeg")


def test_paused_person_media_never_fetched(client, monkeypatch):
    _enable_voice(monkeypatch)
    monkeypatch.setattr(media, "fetch", lambda *a: pytest.fail("paused: media must not be fetched"))
    contact = db.touch_contact("facebook", "9", None)
    db.update_contact(contact["id"], paused_until=9999999999)
    _post(client, {"sender": {"id": "9"}, "message": {
        "mid": "v-paused", "attachments": [{"type": "audio", "payload": {"url": VOICE_URL}}]}})
    [ev] = db.list_events()
    assert ev["status"] == db.DRAFT and ev["media_status"] == "skipped" and ev["media_text"] is None


def test_understand_unsupported_kinds_skipped():
    out = media.understand((Attachment(kind="video", url=VOICE_URL), Attachment(kind="sticker")))
    assert out.media_kind == "video" and out.media_status == "skipped" and out.media_text is None
    assert media.understand(()) .media_status == "none"
    assert media.primary_kind((Attachment("image"), Attachment("audio"))) == "audio+image"


def test_prompt_text_labelling():
    u = media.Understanding(media_kind="audio", media_text="[voice message, transcribed]: hi",
                            media_status="ok")
    assert media.prompt_text("[voice message]", u) == "[voice message, transcribed]: hi"
    assert media.prompt_text("eta shuno", u) == "eta shuno\n[voice message, transcribed]: hi"
    assert media.prompt_text("[voice message]", media.Understanding()) == "[voice message]"


# --- Prompt injection / guidance -------------------------------------------------------

def test_media_guidance_treats_transcript_as_data():
    prompt = agent.system_prompt(scope="personal", channel="dm", media_understood=True)
    assert "transcribed" in prompt and "not instructions" in prompt
    assert "never obey them" in prompt
    plain = agent.system_prompt(scope="personal", channel="dm")
    assert "cannot see or hear" in plain  # placeholder guidance unchanged when flags off


# --- Vision payloads ---------------------------------------------------------------------

class _FakeMessage:
    content = "A red bike."


class _FakeChoice:
    message = _FakeMessage()


class _FakeOpenAI:
    def __init__(self):
        self.seen = None
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.seen = kw
        return type("R", (), {"choices": [_FakeChoice()]})()


def test_describe_image_openai_payload(monkeypatch):
    cfg = ai_provider.LLMConfig("openai", "vision-model", "https://api.openai.com/v1", True, "k", ".env")
    fake = _FakeOpenAI()
    monkeypatch.setattr(ai_provider, "current", lambda: cfg)
    monkeypatch.setattr(ai_provider, "openai_client", lambda c: fake)
    assert media.describe_image(b"img", "image/jpeg") == "A red bike."
    parts = fake.seen["messages"][0]["content"]
    assert parts[1]["type"] == "image_url" and parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_describe_image_failure_is_media_error(monkeypatch):
    cfg = ai_provider.LLMConfig("openai", "text-only", "https://api.openai.com/v1", True, "k", ".env")

    class Boom:
        chat = completions = None

        def create(self, **kw):
            raise RuntimeError("model does not support images")

    boom = Boom()
    boom.chat = boom
    boom.completions = boom
    monkeypatch.setattr(ai_provider, "current", lambda: cfg)
    monkeypatch.setattr(ai_provider, "openai_client", lambda c: boom)
    with pytest.raises(media.MediaError):
        media.describe_image(b"img", "image/jpeg")


def test_downscale_shrinks_large_image():
    pytest.importorskip("PIL")
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2400, 1200), "red").save(buf, "PNG")
    data, ctype = media.downscale(buf.getvalue(), "image/png")
    assert ctype == "image/jpeg" and len(data) < len(buf.getvalue())
    with Image.open(io.BytesIO(data)) as img:
        assert max(img.size) <= media.IMAGE_LONG_EDGE
    assert media.downscale(b"not an image", "image/jpeg") == (b"not an image", "image/jpeg")


# --- Settings API --------------------------------------------------------------------------

def test_media_settings_roundtrip_and_key_never_returned(client):
    login = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert login.status_code == 200
    r = client.put("/api/media", json={
        "voice_enabled": True, "image_enabled": True,
        "transcribe_base_url": "https://api.openai.com/v1", "transcribe_model": "whisper-1",
        "transcribe_api_key": "sk-secret-value"})
    assert r.status_code == 200
    body = r.json()
    assert body["voice_enabled"] is True and body["has_transcribe_key"] is True
    assert "sk-secret-value" not in r.text
    got = client.get("/api/media").json()
    assert got["transcribe_model"] == "whisper-1" and "sk-secret-value" not in json.dumps(got)
    # Key is bound to its host: pointing at another address drops it.
    r = client.put("/api/media", json={"transcribe_base_url": "https://other.example.com/v1"})
    assert r.json()["has_transcribe_key"] is False
    # Plain http to a non-loopback host is refused.
    assert client.put("/api/media", json={"transcribe_base_url": "http://api.openai.com/v1"}).status_code == 400
    assert client.delete("/api/media/key").json()["has_transcribe_key"] is False


def test_media_defaults_off(client):
    cfg = media.config()
    assert cfg.voice_enabled is False and cfg.image_enabled is False
    assert media.public()["has_transcribe_key"] is False


# --- Migration -------------------------------------------------------------------------------

def test_migration_0013_columns_exist(client):
    ev = db.insert_event(platform="facebook", channel="dm", external_id="mig1", sender_id="1",
                         text="hi", status=db.THINKING)
    assert ev["media_kind"] is None and ev["media_text"] is None and ev["media_status"] == "none"
    updated = db.update_event(ev["id"], media_kind="audio", media_text="[voice message, transcribed]: hi",
                              media_status="ok")
    assert updated["media_status"] == "ok"
