"""SQLite store for events (messages/comments and what happened to them) and runtime settings.

One connection guarded by a lock: webhook work runs in FastAPI's threadpool,
dashboard requests in the event loop, and volume is low.
"""
import sqlite3
import threading
import time
from pathlib import Path

from config import settings

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None

# Event statuses
THINKING = "thinking"      # LLM is deciding
SENT = "sent"              # agent replied
HIDDEN = "hidden"          # agent hid the comment
IGNORED = "ignored"        # nothing to do
ESCALATED = "escalated"    # needs a human
DRAFT = "draft"            # review mode: waiting for approval
DRY_RUN = "dry_run"        # dry-run mode: decided, nothing posted
ERROR = "error"            # posting or deciding failed
RESOLVED = "resolved"      # a human dealt with it
NEEDS_ATTENTION = (ESCALATED, DRAFT, ERROR)

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    channel TEXT NOT NULL,              -- messenger | comment
    external_id TEXT NOT NULL UNIQUE,   -- message mid or comment id
    sender_id TEXT,
    sender_name TEXT,
    post_id TEXT,
    text TEXT,
    action TEXT,                        -- reply | hide | escalate | ignore
    reply TEXT,
    reason TEXT,
    status TEXT NOT NULL,
    latency_ms INTEGER,
    error TEXT,
    handled_by TEXT                     -- agent | <admin username>
);
CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(status);
CREATE INDEX IF NOT EXISTS idx_events_sender ON events(sender_id);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

COLUMNS = (
    "id", "created_at", "updated_at", "channel", "external_id", "sender_id", "sender_name",
    "post_id", "text", "action", "reply", "reason", "status", "latency_ms", "error", "handled_by",
)


def init(path: str | None = None) -> None:
    global _conn
    path = path or settings.database_path
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(path, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.executescript(SCHEMA)
    _conn.commit()


def _row(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r else None


def insert_event(**fields) -> dict | None:
    """Insert a new event. Returns None if external_id was already seen (Meta retry)."""
    now = time.time()
    fields = {"created_at": now, "updated_at": now, **fields}
    keys = ",".join(fields)
    marks = ",".join("?" for _ in fields)
    with _lock:
        try:
            cur = _conn.execute(f"INSERT INTO events ({keys}) VALUES ({marks})", tuple(fields.values()))
        except sqlite3.IntegrityError:
            return None
        _conn.commit()
        return _row(_conn.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone())


def update_event(event_id: int, **fields) -> dict | None:
    fields["updated_at"] = time.time()
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"Unknown columns: {unknown}")
    sets = ",".join(f"{k}=?" for k in fields)
    with _lock:
        _conn.execute(f"UPDATE events SET {sets} WHERE id=?", (*fields.values(), event_id))
        _conn.commit()
        return _row(_conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone())


def get_event(event_id: int) -> dict | None:
    with _lock:
        return _row(_conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone())


def list_events(
    status: list[str] | None = None,
    channel: str | None = None,
    q: str | None = None,
    sender_id: str | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    where, args = [], []
    if status:
        where.append(f"status IN ({','.join('?' for _ in status)})")
        args += status
    if channel:
        where.append("channel=?")
        args.append(channel)
    if sender_id:
        where.append("sender_id=?")
        args.append(sender_id)
    if q:
        where.append("(text LIKE ? OR reply LIKE ? OR reason LIKE ? OR sender_name LIKE ?)")
        args += [f"%{q}%"] * 4
    if before_id:
        where.append("id<?")
        args.append(before_id)
    sql = "SELECT * FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(limit, 200)))
    with _lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def stats(now: float | None = None) -> dict:
    now = now or time.time()
    day_ago, week_ago = now - 86400, now - 7 * 86400
    with _lock:
        by_status_24h = {
            r["status"]: r["n"]
            for r in _conn.execute(
                "SELECT status, COUNT(*) n FROM events WHERE created_at>=? GROUP BY status", (day_ago,)
            )
        }
        by_channel_24h = {
            r["channel"]: r["n"]
            for r in _conn.execute(
                "SELECT channel, COUNT(*) n FROM events WHERE created_at>=? GROUP BY channel", (day_ago,)
            )
        }
        total_7d = _conn.execute("SELECT COUNT(*) FROM events WHERE created_at>=?", (week_ago,)).fetchone()[0]
        lat = _conn.execute(
            "SELECT AVG(latency_ms), MAX(latency_ms) FROM events WHERE created_at>=? AND latency_ms IS NOT NULL",
            (day_ago,),
        ).fetchone()
        attention = _conn.execute(
            f"SELECT COUNT(*) FROM events WHERE status IN ({','.join('?' for _ in NEEDS_ATTENTION)})",
            NEEDS_ATTENTION,
        ).fetchone()[0]
        hourly_rows = _conn.execute(
            "SELECT CAST((created_at-?)/3600 AS INTEGER) h, channel, COUNT(*) n "
            "FROM events WHERE created_at>=? GROUP BY h, channel",
            (day_ago, day_ago),
        ).fetchall()
    hourly = [{"hour_start": day_ago + i * 3600, "messenger": 0, "comment": 0} for i in range(24)]
    for r in hourly_rows:
        if 0 <= r["h"] < 24:
            hourly[r["h"]][r["channel"]] = r["n"]
    handled = sum(by_status_24h.get(s, 0) for s in (SENT, HIDDEN, IGNORED))
    total_24h = sum(by_status_24h.values())
    return {
        "total_24h": total_24h,
        "total_7d": total_7d,
        "by_status_24h": by_status_24h,
        "by_channel_24h": by_channel_24h,
        "needs_attention": attention,
        "auto_handled_rate_24h": round(handled / total_24h, 3) if total_24h else None,
        "avg_latency_ms_24h": int(lat[0]) if lat[0] is not None else None,
        "max_latency_ms_24h": lat[1],
        "hourly_24h": hourly,
    }


def purge_older_than(days: int) -> int:
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    with _lock:
        cur = _conn.execute("DELETE FROM events WHERE created_at<?", (cutoff,))
        _conn.commit()
        return cur.rowcount


def get_setting(key: str, default: str | None = None) -> str | None:
    with _lock:
        r = _conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key: str, value: str) -> None:
    with _lock:
        _conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        _conn.commit()
