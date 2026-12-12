"""Pretraining pack: injected into the personal prompt only, editable via the API."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import agent
import app as app_module
import db


@pytest.fixture
def client(monkeypatch, tmp_path):
    # Pin credentials like test_app does (another module overwrites the env hash at import).
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "pretraining_file", str(tmp_path / "pretraining.md"))
    monkeypatch.setattr(app_module.settings, "knowledge_file", str(tmp_path / "knowledge.md"))
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c, tmp_path


def test_personal_prompt_includes_pack(client, tmp_path):
    (tmp_path / "pretraining.md").write_text("MARKER_PLAYBOOK about girlfriend tone", encoding="utf-8")
    prompt = agent.system_prompt(scope="personal")
    assert "<pretraining>" in prompt
    assert "MARKER_PLAYBOOK" in prompt


def test_other_scopes_do_not_include_pack(client, tmp_path):
    (tmp_path / "pretraining.md").write_text("MARKER_PLAYBOOK", encoding="utf-8")
    for scope in ("business", "conversation"):
        assert "MARKER_PLAYBOOK" not in agent.system_prompt(scope=scope)
    # Personal scope, but a public comment: playbook is DM-only.
    assert "MARKER_PLAYBOOK" not in agent.system_prompt(scope="personal", channel="comment")


def test_missing_pack_is_fine(client):
    assert "<pretraining>" not in agent.system_prompt(scope="personal")


def test_shipped_pack_has_playbooks():
    pack = Path(__file__).parent / "pretraining.md"
    text = pack.read_text(encoding="utf-8")
    for section in ("The core loop: react, add, hook", "Language and script",
                      "Register (tui / tumi / apni)", "Relationship playbooks", "Girlfriend",
                      "Brother / sister", "Examples: dead end vs alive", "Hard rules"):
        assert section in text


def test_pretraining_api_roundtrip(client, tmp_path):
    c, _ = client
    assert c.get("/api/pretraining").status_code == 401
    r = c.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 200
    assert c.get("/api/pretraining").json()["content"] == ""
    r = c.put("/api/pretraining", json={"content": "# my pack\nMARKER_API"})
    assert r.status_code == 200
    assert c.get("/api/pretraining").json()["content"] == "# my pack\nMARKER_API"
    assert "MARKER_API" in (tmp_path / "pretraining.md").read_text(encoding="utf-8")
