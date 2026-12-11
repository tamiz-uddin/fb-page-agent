"""Database layer: migrations on new and pre-migration SQLite files, and PostgreSQL SQL.

A PostgreSQL server is not needed: the PostgreSQL-specific statements are
compiled with its dialect to catch mistakes. Run against a real server by
setting TEST_DATABASE_URL (see test_postgres_roundtrip).
"""
import os
import sqlite3
import time
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import db

LEGACY_SCHEMA = """
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
    channel TEXT NOT NULL, external_id TEXT NOT NULL UNIQUE, sender_id TEXT, sender_name TEXT,
    post_id TEXT, text TEXT, action TEXT, reply TEXT, reason TEXT, status TEXT NOT NULL,
    latency_ms INTEGER, error TEXT, handled_by TEXT
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@pytest.fixture(autouse=True)
def _restore():
    yield
    db.init(":memory:")


def _event(n: int, **extra) -> dict:
    return {"channel": "dm", "external_id": f"m{n}", "sender_id": "u1", "text": f"hello {n}",
            "status": db.THINKING, **extra}


def test_fresh_file_is_migrated(tmp_path):
    path = tmp_path / "new.db"
    db.init(str(path))
    head = sqlite3.connect(path).execute("SELECT version_num FROM alembic_version").fetchone()[0]
    assert head == sorted(p.name.split("_")[0] for p in (Path(db.__file__).parent / "migrations" / "versions").glob("0*.py"))[-1]
    assert db.insert_event(**_event(1))["id"] == 1


def test_pre_migration_database_keeps_its_rows(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript(LEGACY_SCHEMA)
    conn.execute(
        "INSERT INTO events (created_at, updated_at, channel, external_id, status) VALUES (?, ?, 'comment', 'c1', 'sent')",
        (time.time(), time.time()),
    )
    conn.execute(
        "INSERT INTO events (created_at, updated_at, channel, external_id, status) VALUES (?, ?, 'messenger', 'm1', 'sent')",
        (time.time() - 10, time.time()),
    )
    conn.execute("INSERT INTO settings VALUES ('mode', 'review')")
    conn.commit()
    conn.close()

    db.init(str(path))
    rows = {e["external_id"]: e for e in db.list_events()}
    assert rows["c1"]["platform"] == "facebook" and rows["c1"]["channel"] == "comment"
    assert rows["m1"]["channel"] == "dm"  # renamed by migration 0002
    assert db.get_setting("mode") == "review"
    db.init(str(path))  # second start: already at head, nothing to do
    assert len(db.list_events()) == 2


def test_duplicate_external_id_is_ignored():
    db.init(":memory:")
    assert db.insert_event(**_event(1)) is not None
    assert db.insert_event(**_event(1)) is None


def test_search_is_case_insensitive_and_treats_wildcards_literally():
    db.init(":memory:")
    db.insert_event(**_event(1, text="Delivery CHARGE?"))
    db.insert_event(**_event(2, text="100% cotton"))
    db.insert_event(**_event(3, text="1000 cotton"))
    assert [e["external_id"] for e in db.list_events(q="charge")] == ["m1"]
    assert [e["external_id"] for e in db.list_events(q="100%")] == ["m2"]


def test_hourly_buckets_and_ids_are_not_reused():
    db.init(":memory:")
    now = time.time()
    first = db.insert_event(**_event(1))
    db.update_event(first["id"], created_at=now - 30 * 60, status=db.SENT, latency_ms=900)
    db.insert_event(**_event(2, channel="comment"))
    s = db.stats(time.time())
    assert s["total_24h"] == 2
    assert sum(h["dm"] for h in s["hourly_24h"]) == 1
    assert s["hourly_24h"][23]["comment"] == 1
    db.purge_older_than(-1)  # no-op for days <= 0
    db.clear_all()
    assert db.insert_event(**_event(3))["id"] > first["id"]


def test_postgres_statements_compile():
    pg = postgresql.dialect()
    bucket = sa.cast(sa.func.floor((db.events.c.created_at - 1.0) / 3600), sa.Integer)
    sql = str(sa.select(bucket).compile(dialect=pg))
    assert "floor" in sql.lower()
    stmt = postgresql.insert(db.settings_table).values(key="k", value="v")
    upsert = stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value})
    assert "ON CONFLICT (key) DO UPDATE" in str(upsert.compile(dialect=pg))
    ddl = str(sa.schema.CreateTable(db.events).compile(dialect=pg))
    assert "DOUBLE PRECISION" in ddl and "SERIAL" in ddl


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to a throwaway PostgreSQL database")
def test_postgres_roundtrip(monkeypatch):
    monkeypatch.setattr(db.settings, "database_url", os.environ["TEST_DATABASE_URL"])
    db.init()
    db.clear_all()
    ev = db.insert_event(**_event(1))
    assert db.insert_event(**_event(1)) is None
    db.update_event(ev["id"], status=db.SENT, latency_ms=1200)
    db.set_setting("mode", "auto")
    db.set_setting("mode", "review")
    assert db.get_setting("mode") == "review"
    assert db.stats()["total_24h"] == 1
    assert db.list_events(q="HELLO")[0]["id"] == ev["id"]
    db.clear_all()
