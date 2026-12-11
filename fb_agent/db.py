"""Store for events (messages/comments and what happened to them) and runtime settings.

PostgreSQL in production (DATABASE_URL), SQLite for local development and tests
(DATABASE_PATH). The schema lives in `metadata` below and is created and
upgraded by the Alembic migrations in ./migrations, which run on startup.

Webhook work runs in FastAPI's threadpool and dashboard requests in the event
loop. PostgreSQL handles that concurrency itself; SQLite writes are serialised
with a lock, as before.
"""
import contextlib
import threading
import time
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from config import settings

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

metadata = sa.MetaData()

events = sa.Table(
    "events",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Column("updated_at", sa.Double, nullable=False),
    sa.Column("platform", sa.String(20), nullable=False, server_default="facebook"),  # facebook | instagram
    sa.Column("channel", sa.String(20), nullable=False),          # dm | comment
    sa.Column("external_id", sa.String(255), nullable=False, unique=True),  # message mid or comment id
    sa.Column("sender_id", sa.String(64)),
    sa.Column("sender_name", sa.String(255)),
    sa.Column("post_id", sa.String(128)),
    sa.Column("text", sa.Text),
    sa.Column("action", sa.String(20)),                           # reply | hide | escalate | ignore
    sa.Column("reply", sa.Text),
    sa.Column("reason", sa.Text),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("latency_ms", sa.Integer),
    sa.Column("error", sa.Text),
    sa.Column("handled_by", sa.String(100)),                      # agent | <admin username>
    sa.Index("idx_events_created", "created_at"),
    sa.Index("idx_events_status", "status"),
    sa.Index("idx_events_sender", "sender_id"),
    sa.Index("idx_events_platform", "platform"),
    sqlite_autoincrement=True,  # never reuse ids: the dashboard orders by id
)

settings_table = sa.Table(
    "settings",
    metadata,
    sa.Column("key", sa.String(100), primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)

COLUMNS = tuple(c.name for c in events.columns)

_engine: Engine | None = None
_sqlite_lock = threading.Lock()


def _url(path: str | None) -> str:
    if path is None and settings.database_url:
        return settings.database_url
    path = path or settings.database_path
    if path == ":memory:":
        return "sqlite+pysqlite:///:memory:"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+pysqlite:///{Path(path).resolve()}"


def init(path: str | None = None) -> None:
    """Connect and bring the schema up to date. `path` forces a SQLite file (or ":memory:")."""
    global _engine
    url = _url(path)
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False, "timeout": 15}}
        if url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool  # one shared in-memory database
        engine = sa.create_engine(url, **kwargs)

        @sa.event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            if not url.endswith(":memory:"):
                cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=15000")
            cur.close()
    else:
        engine = sa.create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)

    if _engine is not None:
        _engine.dispose()
    _engine = engine
    _migrate(engine)


def _migrate(engine: Engine) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def _is_sqlite() -> bool:
    return _engine is not None and _engine.dialect.name == "sqlite"


@contextlib.contextmanager
def _tx():
    """A transaction; SQLite writers take turns."""
    if _engine is None:
        raise RuntimeError("db.init() has not been called")
    lock = _sqlite_lock if _is_sqlite() else contextlib.nullcontext()
    with lock, _engine.begin() as conn:
        yield conn


def _row(r) -> dict | None:
    return dict(r._mapping) if r is not None else None


def _select_event(conn, event_id: int) -> dict | None:
    return _row(conn.execute(sa.select(events).where(events.c.id == event_id)).first())


def insert_event(**fields) -> dict | None:
    """Insert a new event. Returns None if external_id was already seen (Meta retry)."""
    now = time.time()
    fields = {"created_at": now, "updated_at": now, **fields}
    try:
        with _tx() as conn:
            new_id = conn.execute(sa.insert(events).values(**fields).returning(events.c.id)).scalar_one()
            return _select_event(conn, new_id)
    except sa.exc.IntegrityError:
        return None


def update_event(event_id: int, **fields) -> dict | None:
    fields["updated_at"] = time.time()
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"Unknown columns: {unknown}")
    with _tx() as conn:
        conn.execute(sa.update(events).where(events.c.id == event_id).values(**fields))
        return _select_event(conn, event_id)


def get_event(event_id: int) -> dict | None:
    with _tx() as conn:
        return _select_event(conn, event_id)


def list_events(
    status: list[str] | None = None,
    channel: str | None = None,
    platform: str | None = None,
    q: str | None = None,
    sender_id: str | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    stmt = sa.select(events)
    if status:
        stmt = stmt.where(events.c.status.in_(status))
    if channel:
        stmt = stmt.where(events.c.channel == channel)
    if platform:
        stmt = stmt.where(events.c.platform == platform)
    if sender_id:
        stmt = stmt.where(events.c.sender_id == sender_id)
    if q:
        stmt = stmt.where(sa.or_(*(
            col.icontains(q, autoescape=True)
            for col in (events.c.text, events.c.reply, events.c.reason, events.c.sender_name)
        )))
    if before_id:
        stmt = stmt.where(events.c.id < before_id)
    stmt = stmt.order_by(events.c.id.desc()).limit(max(1, min(limit, 200)))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def _hour_bucket(since: float):
    """Whole hours since `since`. CAST truncates in SQLite but rounds in PostgreSQL."""
    hours = (events.c.created_at - since) / 3600
    if not _is_sqlite():
        hours = sa.func.floor(hours)
    return sa.cast(hours, sa.Integer)


def stats(now: float | None = None) -> dict:
    now = now or time.time()
    day_ago, week_ago = now - 86400, now - 7 * 86400
    recent = events.c.created_at >= day_ago
    count = sa.func.count().label("n")
    bucket = _hour_bucket(day_ago).label("h")
    with _tx() as conn:
        by_status_24h = {
            r.status: r.n for r in conn.execute(sa.select(events.c.status, count).where(recent).group_by(events.c.status))
        }
        by_channel_24h = {
            r.channel: r.n
            for r in conn.execute(sa.select(events.c.channel, count).where(recent).group_by(events.c.channel))
        }
        by_platform_24h = {
            r.platform: r.n
            for r in conn.execute(sa.select(events.c.platform, count).where(recent).group_by(events.c.platform))
        }
        total_7d = conn.execute(sa.select(sa.func.count()).where(events.c.created_at >= week_ago)).scalar_one()
        avg_lat, max_lat = conn.execute(
            sa.select(sa.func.avg(events.c.latency_ms), sa.func.max(events.c.latency_ms))
            .where(recent, events.c.latency_ms.is_not(None))
        ).one()
        attention = conn.execute(
            sa.select(sa.func.count()).where(events.c.status.in_(NEEDS_ATTENTION))
        ).scalar_one()
        hourly_rows = conn.execute(
            sa.select(bucket, events.c.channel, count).where(recent).group_by(bucket, events.c.channel)
        ).all()
    hourly = [{"hour_start": day_ago + i * 3600, "dm": 0, "comment": 0} for i in range(24)]
    for r in hourly_rows:
        if 0 <= r.h < 24 and r.channel in ("dm", "comment"):
            hourly[r.h][r.channel] = r.n
    handled = sum(by_status_24h.get(s, 0) for s in (SENT, HIDDEN, IGNORED))
    total_24h = sum(by_status_24h.values())
    return {
        "total_24h": total_24h,
        "total_7d": total_7d,
        "by_status_24h": by_status_24h,
        "by_channel_24h": by_channel_24h,
        "by_platform_24h": by_platform_24h,
        "needs_attention": attention,
        "auto_handled_rate_24h": round(handled / total_24h, 3) if total_24h else None,
        "avg_latency_ms_24h": int(avg_lat) if avg_lat is not None else None,
        "max_latency_ms_24h": max_lat,
        "hourly_24h": hourly,
    }


def purge_older_than(days: int) -> int:
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    with _tx() as conn:
        return conn.execute(sa.delete(events).where(events.c.created_at < cutoff)).rowcount


def get_setting(key: str, default: str | None = None) -> str | None:
    with _tx() as conn:
        value = conn.execute(sa.select(settings_table.c.value).where(settings_table.c.key == key)).scalar()
    return value if value is not None else default


def set_setting(key: str, value: str) -> None:
    insert = sqlite_insert if _is_sqlite() else pg_insert
    stmt = insert(settings_table).values(key=key, value=value)
    stmt = stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value})
    with _tx() as conn:
        conn.execute(stmt)


def clear_all() -> None:
    """Delete every row (tests only)."""
    with _tx() as conn:
        conn.execute(sa.delete(events))
        conn.execute(sa.delete(settings_table))


def delete_setting(key: str) -> None:
    with _tx() as conn:
        conn.execute(sa.delete(settings_table).where(settings_table.c.key == key))
