"""Relationship marker on people + pretraining file used directly (no env var)."""
import os

import pytest
from fastapi.testclient import TestClient

import app as app_module
import db
import memory


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


def _login(client):
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 200


def test_pretraining_file_is_a_plain_default():
    # No new env var: the pack sits next to the knowledge file (repo root in dev,
    # the writable /data volume in Docker, so the dashboard can save it there).
    from pathlib import Path

    assert app_module.settings.pretraining_file == str(Path(app_module.settings.knowledge_file).with_name("pretraining.md"))
    assert "PRETRAINING_FILE" not in os.environ


def test_relationship_defaults_empty(client):
    c = db.touch_contact("facebook", "42", "Alice")
    assert c["relationship"] == ""


def test_relationship_api(client):
    _login(client)
    c = db.touch_contact("facebook", "42", "Alice")
    r = client.patch(f"/api/people/{c['id']}", json={"relationship": "family"})
    assert r.status_code == 200 and r.json()["relationship"] == "family"
    assert db.get_contact(c["id"])["relationship"] == "family"
    r = client.patch(f"/api/people/{c['id']}", json={"relationship": "girlfriend"})
    assert r.status_code == 422  # not one of the allowed values
    r = client.patch(f"/api/people/{c['id']}", json={"relationship": ""})  # clear
    assert r.status_code == 200 and r.json()["relationship"] == ""


def test_relationship_in_agent_context(client):
    c = db.touch_contact("facebook", "42", "Alice")
    db.update_contact(c["id"], relationship="friend")
    ctx = memory.context_for("facebook", "42", "dm")
    assert "Relationship to the owner: friend" in ctx
    # never in public comment threads
    assert memory.context_for("facebook", "42", "comment") == ""
