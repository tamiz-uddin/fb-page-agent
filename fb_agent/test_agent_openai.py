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


class _FakeCompletions:
    def __init__(self, content=None, error=None):
        self.content, self.error, self.kwargs = content, error, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        msg = SimpleNamespace(content=self.content, refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(agent.settings, "llm_provider", "openai")
    monkeypatch.setattr(agent.settings, "openai_model", "test-model")
    monkeypatch.setattr(agent.settings, "openai_json_mode", True)

    def install(content=None, error=None):
        completions = _FakeCompletions(content, error)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        monkeypatch.setattr(agent, "_openai_client", lambda: client)
        return completions

    return install


def test_valid_json_reply(fake):
    c = fake('{"action": "reply", "reply": "Amra 10am-8pm khola", "reason": "hours"}')
    d = agent.decide("messenger", "kokhon khola?")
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


def test_hide_in_messenger_escalates(fake):
    fake('{"action": "hide", "reply": "", "reason": "spam"}')
    assert agent.decide("messenger", "spam").action == "escalate"


def test_api_error_escalates(fake):
    req = httpx.Request("POST", "http://test/v1/chat/completions")
    err = openai.APIConnectionError(request=req)
    fake(error=err)
    assert agent.decide("comment", "hello").action == "escalate"


def test_json_mode_off(fake, monkeypatch):
    monkeypatch.setattr(agent.settings, "openai_json_mode", False)
    c = fake('{"action": "ignore", "reply": "", "reason": "ok"}')
    agent.decide("comment", "ok")
    assert "response_format" not in c.kwargs
