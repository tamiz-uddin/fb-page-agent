"""Mistral for both: Voxtral transcription reusing the saved Mistral chat
key (host-bound), the one-click preset, and Mistral vision payloads.
All offline; provider endpoints are faked with httpx transports."""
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
import security


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    with TestClient(app_module.app) as c:
        db.clear_all()
        ai_provider._invalidate()
        yield c
        ai_provider._invalidate()


def _save_mistral_chat(key="mistral-secret", base="https://api.mistral.ai/v1",
                       model="magistral-small-latest"):
    db.set_setting("llm_key_mistral", security.encrypt_secret(
        json.dumps({"key": key, "host": media._host(base)})))
    db.set_setting("llm_config", json.dumps(
        {"provider": "mistral", "model": model, "base_url": base, "json_mode": True}))
    ai_provider._invalidate()


def _transport(handler):
    return httpx.MockTransport(handler)


# --- Preset + key reuse --------------------------------------------------------

def test_preset_uses_voxtral_and_saved_mistral_key(client):
    _save_mistral_chat()
    assert media.public()["mistral_available"] is True
    out = media.use_mistral_preset()
    assert out["voice_enabled"] is True and out["image_enabled"] is True
    assert out["transcribe_base_url"] == "https://api.mistral.ai/v1"
    assert out["transcribe_model"] == "voxtral-mini-latest"
    assert out["has_transcribe_key"] is True and out["using_mistral_key"] is True
    assert "mistral-secret" not in json.dumps(out)  # key never reaches the browser
    cfg = media.config()
    assert cfg.transcription_ready and cfg.transcribe_api_key == "mistral-secret"


def test_preset_keeps_chat_region(client):
    _save_mistral_chat(base="https://api.eu.mistral.ai/v1")
    out = media.use_mistral_preset()
    assert out["transcribe_base_url"] == "https://api.eu.mistral.ai/v1"
    assert out["using_mistral_key"] is True


def test_preset_without_mistral_key_is_a_clear_error(client):
    with pytest.raises(ai_provider.ConfigError, match="Save your Mistral API key"):
        media.use_mistral_preset()


def test_mistral_key_never_sent_to_another_host(client):
    _save_mistral_chat()
    media.use_mistral_preset()
    # Owner later points transcription elsewhere: the Mistral key must drop.
    out = media.save({"transcribe_base_url": "https://api.hcnsec.cn/v1",
                      "transcribe_model": "auto"})
    assert out["has_transcribe_key"] is False and out["using_mistral_key"] is False
    assert media.config().transcribe_api_key == ""


def test_own_transcription_key_still_wins_on_mistral_host(client):
    _save_mistral_chat()
    media.save({"voice_enabled": True, "transcribe_base_url": "https://api.mistral.ai/v1",
                "transcribe_model": "voxtral-mini-latest", "transcribe_api_key": "own-key"})
    cfg = media.config()
    assert cfg.transcribe_api_key == "own-key" and cfg.key_source == "transcription"


def test_preset_route(client):
    _save_mistral_chat()
    login = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert login.status_code == 200
    r = client.post("/api/media/preset/mistral")
    assert r.status_code == 200
    body = r.json()
    assert body["transcribe_model"] == "voxtral-mini-latest" and body["using_mistral_key"] is True
    assert "mistral-secret" not in r.text


# --- Voxtral request compatibility ----------------------------------------------

def _mistral_cfg(**kw):
    base = dict(voice_enabled=True, image_enabled=True,
                transcribe_base_url="https://api.mistral.ai/v1",
                transcribe_model="voxtral-mini-latest",
                transcribe_api_key="mistral-secret", source="dashboard", key_source="mistral")
    return media.MediaConfig(**{**base, **kw})


def test_voxtral_request_fields_and_auth():
    def handler(request):
        assert str(request.url) == "https://api.mistral.ai/v1/audio/transcriptions"
        assert request.headers["authorization"] == "Bearer mistral-secret"
        body = request.content
        assert b"voxtral-mini-latest" in body and b"voice.m4a" in body
        assert b"response_format" not in body  # OpenAI-only field, omitted for Mistral
        return httpx.Response(200, json={"text": "kemon acho", "language": "bn"})

    assert media.transcribe(b"abc", "audio/mp4", _mistral_cfg(),
                            transport=_transport(handler)) == "kemon acho"


def test_transcription_error_hints():
    for status, hint in ((401, "key was rejected"), (404, "model or address not found")):
        with pytest.raises(media.MediaError, match=hint):
            media.transcribe(b"abc", "audio/mp4", _mistral_cfg(),
                             transport=_transport(lambda r, s=status: httpx.Response(s, json={})))


def test_test_transcription_actually_transcribes(client):
    _save_mistral_chat()
    media.use_mistral_preset()
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        assert b"voxtral-mini-latest" in request.content
        assert b"RIFF" in request.content  # a real (tiny) WAV sample is sent
        return httpx.Response(200, json={"text": ""})  # tone: empty text still proves key+model

    out = media.test_transcription(transport=_transport(handler))
    assert out["ok"] is True
    assert seen["url"].endswith("/audio/transcriptions")
    assert seen["auth"] == "Bearer mistral-secret"
    bad = media.test_transcription(
        transport=_transport(lambda r: httpx.Response(401, json={})))
    assert bad["ok"] is False and "key was rejected" in bad["error"]


# --- Vision -----------------------------------------------------------------------

def test_magistral_is_known_vision_capable(client):
    _save_mistral_chat()
    out = media.public()
    assert out["chat_model"] == "magistral-small-latest" and out["vision_known"] is True
    assert media.vision_known("mistral", "mistral-small-latest") is True
    assert media.vision_known("mistral", "codestral-latest") is False
    assert media.vision_known("openai", "magistral-small-latest") is False


def test_mistral_vision_payload_is_image_url_data_uri(client, monkeypatch):
    _save_mistral_chat()
    captured = {}

    class FakeCompletions:
        def create(self, **kw):
            captured.update(kw)
            msg = type("M", (), {"content": "a red square"})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

    fake = type("Fake", (), {"chat": type("Chat", (), {"completions": FakeCompletions()})()})()
    monkeypatch.setattr(ai_provider, "openai_client", lambda cfg: fake)
    assert media.describe_image(media._TEST_PNG, "image/png") == "a red square"
    assert captured["model"] == "magistral-small-latest"
    parts = captured["messages"][0]["content"]
    image_part = next(p for p in parts if p["type"] == "image_url")
    assert image_part["image_url"]["url"].startswith("data:image/png;base64,")


def test_decision_image_block_for_mistral():
    content = agent._openai_content("eta dekho", (b"\x89PNG", "image/png"))
    assert content[0] == {"type": "text", "text": "eta dekho"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
