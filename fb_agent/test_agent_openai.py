"""Offline tests for the OpenAI-compatible provider (the client is faked)."""
import os
from types import SimpleNamespace

os.environ.update(
    FB_APP_SECRET="test-secret",
    FB_VERIFY_TOKEN="test-verify",
    FB_PAGE_ACCESS_TOKEN="test-page-token",
    FB_PAGE_ID="111",
    FB_APP_ID="222",
    ANTHROPIC_API_KEY="test-placeholder",
    DRY_RUN="false",
    LLM_PROVIDER="anthropic",
    ADMIN_USERNAME="admin",
    ADMIN_PASSWORD_HASH="scrypt:16384:8:1:AA==:AA==",
    SESSION_SECRET="test-session-secret",
    DATABASE_PATH=":memory:",
)

import httpx
import openai
import pytest

import agent
import ai_provider
import db


class _FakeCompletions:
    def __init__(self, content=None, error=None):
        self.content, self.error, self.kwargs = content, error, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        msg = SimpleNamespace(content=self.content, refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def _use(monkeypatch, **changes):
    base = dict(provider="openai", model="test-model", base_url="https://api.example.test/v1", json_mode=True,
                api_key="placeholder", source="test")
    monkeypatch.setattr(ai_provider, "current", lambda: ai_provider.LLMConfig(**{**base, **changes}))


@pytest.fixture
def fake(monkeypatch):
    _use(monkeypatch)

    def install(content=None, error=None):
        completions = _FakeCompletions(content, error)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        monkeypatch.setattr(ai_provider, "openai_client", lambda cfg: client)
        return completions

    return install


def test_valid_json_reply(fake):
    c = fake('{"action": "reply", "reply": "Amra 10am-8pm khola", "reason": "hours"}')
    d = agent.decide("dm", "kokhon khola?")
    assert d.action == "reply" and d.reply == "Amra 10am-8pm khola"
    assert c.kwargs["model"] == "test-model"
    assert c.kwargs["response_format"] == {"type": "json_object"}


def test_json_in_code_fence(fake):
    fake('```json\n{"action": "hide", "reply": "", "reason": "spam"}\n```')
    assert agent.decide("comment", "free money").action == "hide"


def test_garbage_output_escalates(fake):
    fake("Sure! I'll reply to them.")
    assert agent.decide("comment", "hello").action == "escalate"


def test_invalid_action_escalates(fake):
    fake('{"action": "delete", "reply": "", "reason": "x"}')
    assert agent.decide("comment", "hello").action == "escalate"


def test_hide_in_dm_escalates(fake):
    fake('{"action": "hide", "reply": "", "reason": "spam"}')
    assert agent.decide("dm", "spam").action == "escalate"


def test_api_error_escalates(fake):
    req = httpx.Request("POST", "http://test/v1/chat/completions")
    err = openai.APIConnectionError(request=req)
    fake(error=err)
    assert agent.decide("comment", "hello").action == "escalate"


def test_json_mode_off(fake, monkeypatch):
    _use(monkeypatch, json_mode=False)
    c = fake('{"action": "ignore", "reply": "", "reason": "ok"}')
    agent.decide("comment", "ok")
    assert "response_format" not in c.kwargs


def test_mistral_provider_config(monkeypatch):
    from config import Settings

    monkeypatch.setenv("LLM_PROVIDER", "mistral")
    monkeypatch.setenv("MISTRAL_API_KEY", "placeholder")
    monkeypatch.setenv("MISTRAL_MODEL", "some-model")
    monkeypatch.delenv("MISTRAL_BASE_URL", raising=False)
    s = Settings()
    assert s.openai_compatible and s.openai_model == "some-model"
    assert s.openai_base_url == "https://api.mistral.ai/v1"
    monkeypatch.setenv("MISTRAL_BASE_URL", "https://api.eu.mistral.ai/v1")
    assert Settings().openai_base_url == "https://api.eu.mistral.ai/v1"


@pytest.fixture
def store():
    db.init()
    db.clear_all()
    for k in ("llm_config", "llm_key_mistral", "llm_key_openai", "llm_key_anthropic"):
        db.set_setting(k, "")
    ai_provider._invalidate()
    yield
    for k in ("llm_config", "llm_key_mistral", "llm_key_openai", "llm_key_anthropic"):
        db.set_setting(k, "")
    ai_provider._invalidate()


def test_dashboard_config_overrides_env_and_keeps_key_secret(store):
    assert ai_provider.current().source == ".env"
    cfg = ai_provider.draft("mistral", "m-1", None, True, "placeholder-key-1")
    out = ai_provider.save(cfg, new_key=True)
    assert out["provider"] == "mistral" and out["has_key"] and "placeholder-key-1" not in str(out)
    assert "placeholder-key-1" not in (db.get_setting("llm_key_mistral") or "")  # encrypted at rest
    now = ai_provider.current()
    assert (now.source, now.model, now.base_url, now.api_key) == ("dashboard", "m-1", "https://api.mistral.ai/v1",
                                                                  "placeholder-key-1")
    # Same host without a key reuses the saved one; another host needs the key again.
    assert ai_provider.draft("mistral", "m-2", None, True, None).api_key == "placeholder-key-1"
    with pytest.raises(ai_provider.ConfigError):
        ai_provider.draft("mistral", "m-2", "https://evil.example.test/v1", True, None)
    assert ai_provider.reset_to_env()["source"] == ".env"


def test_base_url_rules(store):
    assert ai_provider.check_url("http://localhost:11434/v1/") == "http://localhost:11434/v1"
    for bad in ("http://example.test/v1", "ftp://x", "not a url"):
        with pytest.raises(ai_provider.ConfigError):
            ai_provider.check_url(bad)


def test_errors_are_explained_without_provider_text():
    class E(Exception):
        status_code = 401
    assert ai_provider._explain(E("sk-secret-looking")) == "The API key was rejected."
