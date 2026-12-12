"""Plans: the LLM drafts steps for a goal; the owner runs/skips each one manually."""
import os

import pytest
from fastapi.testclient import TestClient

import agent
import app as app_module
import db
import planner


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


def _open_event(**kw):
    fields = dict(platform="facebook", channel="dm", external_id=kw.pop("external_id", "m1"),
                  sender_id="9", text="bhai, ki khobor?", status=db.ESCALATED, action="escalate")
    fields.update(kw)
    return db.insert_event(**fields)


def _fake_plan(monkeypatch, steps):
    monkeypatch.setattr(agent, "ask_json", lambda *a, **k: planner.PlanOut(steps=steps))


def test_create_plan_validates_event_ids(client, monkeypatch):
    _login(client)
    ev = _open_event()
    _fake_plan(monkeypatch, [
        planner.PlanStepOut(kind="reply", event_id=ev["id"], text="valo achi, tui?", reason="answer him"),
        planner.PlanStepOut(kind="reply", event_id=99999, text="ghost", reason="unknown id must be dropped"),
        planner.PlanStepOut(kind="post", text="ajke match!", reason="draft a post"),
        planner.PlanStepOut(kind="reply", event_id=ev["id"], text="", reason="empty reply dropped"),
    ])
    r = client.post("/api/plans", json={"goal": "answer my friend and draft a post"})
    assert r.status_code == 200
    plan = r.json()
    assert plan["status"] == "active" and plan["created_by"] == "admin"
    kinds = [(s["kind"], s["event_id"]) for s in plan["steps"]]
    assert kinds == [("reply", ev["id"]), ("post", None)]


def test_empty_plan_rejected(client, monkeypatch):
    _login(client)
    _open_event()
    _fake_plan(monkeypatch, [])
    r = client.post("/api/plans", json={"goal": "do something impossible"})
    assert r.status_code == 400


def test_run_and_skip_steps(client, monkeypatch):
    _login(client)
    ev = _open_event()
    _fake_plan(monkeypatch, [
        planner.PlanStepOut(kind="reply", event_id=ev["id"], text="valo, tui?", reason="r1"),
        planner.PlanStepOut(kind="resolve", event_id=ev["id"], text="", reason="then close"),
    ])
    plan = client.post("/api/plans", json={"goal": "handle it"}).json()

    calls = []
    monkeypatch.setattr(app_module, "act", lambda e, action, text, by: calls.append((e["id"], action, text, by)) or {**e, "status": db.SENT})

    s1, s2 = plan["steps"]
    r = client.post(f"/api/plans/{plan['id']}/steps/{s1['id']}/run", json={"text": "edited reply"})
    assert r.status_code == 200
    assert calls == [(ev["id"], "reply", "edited reply", "admin")]
    assert r.json()["step"]["status"] == "done"
    assert r.json()["plan"]["status"] == "active"  # second step still pending

    r = client.post(f"/api/plans/{plan['id']}/steps/{s1['id']}/run")
    assert r.status_code == 409  # already ran

    r = client.post(f"/api/plans/{plan['id']}/steps/{s2['id']}/run")
    assert r.status_code == 200 and r.json()["step"]["status"] == "done"
    assert r.json()["plan"]["status"] == "done"  # all steps finished

    ev2 = _open_event(external_id="m2")
    _fake_plan(monkeypatch, [planner.PlanStepOut(kind="reply", event_id=ev2["id"], text="hey", reason="r")])
    s3_plan = client.post("/api/plans", json={"goal": "again"}).json()
    r = client.post(f"/api/plans/{s3_plan['id']}/steps/{s3_plan['steps'][0]['id']}/skip")
    assert r.status_code == 200 and r.json()["step"]["status"] == "skipped"


def test_post_step_creates_draft_only(client, monkeypatch):
    _login(client)
    _open_event()
    _fake_plan(monkeypatch, [planner.PlanStepOut(kind="post", text="tonight 8pm!", reason="post")])
    plan = client.post("/api/plans", json={"goal": "announce"}).json()
    r = client.post(f"/api/plans/{plan['id']}/steps/{plan['steps'][0]['id']}/run")
    assert r.status_code == 200
    [post] = db.list_posts()
    assert post["status"] == db.POST_DRAFT and post["text"] == "tonight 8pm!"  # never auto-published


def test_run_step_act_failure_marks_failed(client, monkeypatch):
    _login(client)
    ev = _open_event()
    _fake_plan(monkeypatch, [planner.PlanStepOut(kind="reply", event_id=ev["id"], text="hi", reason="r")])
    plan = client.post("/api/plans", json={"goal": "handle the open item"}).json()

    def boom(*a, **k):
        raise RuntimeError("graph down")

    monkeypatch.setattr(app_module, "act", boom)
    r = client.post(f"/api/plans/{plan['id']}/steps/{plan['steps'][0]['id']}/run")
    assert r.status_code == 502
    assert db.get_plan_step(plan["steps"][0]["id"])["status"] == "failed"


def test_run_step_with_too_short_goal_rejected(client, monkeypatch):
    _login(client)
    _open_event()
    _fake_plan(monkeypatch, [planner.PlanStepOut(kind="resolve", event_id=1)])
    assert client.post("/api/plans", json={"goal": "g"}).status_code == 422


def test_plans_require_login(client):
    assert client.get("/api/plans").status_code == 401
    assert client.post("/api/plans", json={"goal": "x"}).status_code == 401
