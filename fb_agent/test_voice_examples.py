"""Imported voice examples: parser, storage, API and learning from them."""
import os

import pytest
from fastapi.testclient import TestClient

import agent
import app as app_module
import db
import importer
import voice


@pytest.fixture
def client(monkeypatch):
    # Pin the credentials like test_app does: another test module overwrites
    # ADMIN_PASSWORD_HASH in the environment at import time.
    monkeypatch.setattr(app_module.settings, "admin_username", "admin")
    monkeypatch.setattr(app_module.settings, "admin_password_hash", os.environ["ADMIN_PASSWORD_HASH"])
    monkeypatch.setattr(app_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(app_module.settings, "dry_run", True)
    with TestClient(app_module.app) as c:
        db.clear_all()
        yield c


def _login(client):
    r = client.post("/api/login", json={"username": "admin", "password": "correct horse battery"})
    assert r.status_code == 200


def test_parse_line_format():
    text = "them: hi\nme: hi, kemon acho?\nthem: valo\nthem: tumi?\nme: ei asi"
    examples, notes = importer.parse_examples(text)
    assert examples == [
        {"incoming": "hi", "reply": "hi, kemon acho?", "draft": None},
        {"incoming": "valo tumi?", "reply": "ei asi", "draft": None},
    ]
    assert notes == []


def test_parse_untagged_continuation_and_draft():
    text = "them: hi\nhow are you\ndraft: fine thanks\nme: valo achi, tui?"
    examples, _ = importer.parse_examples(text)
    assert examples == [{"incoming": "hi how are you", "reply": "valo achi, tui?", "draft": "fine thanks"}]


def test_parse_me_without_them_is_skipped():
    examples, notes = importer.parse_examples("me: hello\nthem: hi\nme: hey")
    assert examples == [{"incoming": "hi", "reply": "hey", "draft": None}]
    assert any("skipped" in n for n in notes)


def test_parse_json():
    examples, notes = importer.parse_examples('[{"incoming": "a", "reply": "b"}, {"incoming": "c"}]')
    assert examples == [{"incoming": "a", "reply": "b", "draft": None}]
    assert any("item 2" in n for n in notes)


def test_parse_strips_html():
    examples, _ = importer.parse_examples("them: <div>hello &amp; bye</div>\nme: <p>hi</p>")
    assert examples == [{"incoming": "hello & bye", "reply": "hi", "draft": None}]


def test_parse_cap():
    text = "\n".join(f"them: t{i}\nme: r{i}" for i in range(600))
    examples, notes = importer.parse_examples(text)
    assert len(examples) == importer.MAX_EXAMPLES_PER_IMPORT
    assert any("stopped" in n for n in notes)


def test_db_roundtrip(client):
    ex = db.add_voice_example("hi", "hello", "hey there")
    assert ex["incoming"] == "hi" and ex["reply"] == "hello" and ex["draft"] == "hey there"
    [row] = db.list_voice_examples()
    assert row["id"] == ex["id"]
    assert db.delete_voice_example(ex["id"])
    assert db.list_voice_examples() == []
    assert not db.delete_voice_example(999)


def test_import_and_list_via_api(client):
    _login(client)
    r = client.post("/api/voice/examples/import",
                    json={"text": "them: assalamualaikum\nme: wa alaikumussalam!\nthem: kemon acho\nme: valo, tui?"})
    assert r.status_code == 200 and r.json()["added"] == 2
    r = client.get("/api/voice/examples")
    items = r.json()
    assert len(items) == 2
    assert all(i["source"] == "import" for i in items)
    assert {i["text"] for i in items} == {"assalamualaikum", "kemon acho"}


def test_add_and_delete_example_via_api(client):
    _login(client)
    r = client.post("/api/voice/examples", json={"incoming": "yo", "reply": "yo back"})
    assert r.status_code == 200
    example_id = r.json()["id"]
    assert client.delete(f"/api/voice/examples/{example_id}").json() == {"ok": True}
    assert client.delete(f"/api/voice/examples/{example_id}").status_code == 404
    assert client.get("/api/voice/examples").json() == []


def test_examples_merges_live_replies(client):
    db.insert_event(platform="facebook", channel="dm", external_id="m1", sender_id="9",
                    text="hi", status=db.SENT, reply="hello there", handled_by="admin")
    db.add_voice_example("past chat", "old reply")
    sources = {e["source"] for e in voice.examples()}
    assert sources == {"live", "import"}
    live = next(e for e in voice.examples() if e["source"] == "live")
    assert live["text"] == "hi" and live["reply"] == "hello there"


def test_learn_needs_three_examples(client, monkeypatch):
    db.add_voice_example("a", "b")
    with pytest.raises(ValueError):
        voice.learn()
    monkeypatch.setattr(agent, "ask_json", lambda *a, **k: voice.VoiceProfile(profile="- short and warm"))
    db.add_voice_example("c", "d")
    db.add_voice_example("e", "f")
    status = voice.learn()
    assert status["profile"] == "- short and warm"
    assert status["examples"] == 3


def test_voice_api_requires_login(client):
    assert client.get("/api/voice/examples").status_code == 401
    assert client.post("/api/voice/examples/import", json={"text": "them: a\nme: b"}).status_code == 401
