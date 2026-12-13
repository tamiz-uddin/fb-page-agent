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

THINKING = "thinking"
SENT = "sent"
HIDDEN = "hidden"
IGNORED = "ignored"
ESCALATED = "escalated"
DRAFT = "draft"
DRY_RUN = "dry_run"
ERROR = "error"
RESOLVED = "resolved"
FOLLOW_UP = "follow_up"    # the agent sent a holding reply; the owner still has to act
WAITING = "waiting"        # reply decided, goes out at send_at (natural timing)
SENDING = "sending"        # being sent right now (taken from waiting)
MERGED = "merged"          # the person wrote again before the reply went out; answered together
NEEDS_ATTENTION = (ESCALATED, DRAFT, ERROR, FOLLOW_UP)

metadata = sa.MetaData()

events = sa.Table(
    "events",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Column("updated_at", sa.Double, nullable=False),
    sa.Column("platform", sa.String(20), nullable=False, server_default="facebook"),  # facebook | instagram
    sa.Column("channel", sa.String(20), nullable=False),          # dm | comment
    sa.Column("external_id", sa.String(255), nullable=False),  # message mid or comment id (unique per platform, below)
    sa.Column("sender_id", sa.String(64)),
    sa.Column("sender_name", sa.String(255)),
    sa.Column("post_id", sa.String(128)),
    sa.Column("thread_id", sa.String(128)),     # group thread id, when the DM is in a group
    sa.Column("text", sa.Text),
    sa.Column("action", sa.String(20)),                           # reply | hide | escalate | ignore
    sa.Column("reply", sa.Text),
    sa.Column("reason", sa.Text),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("latency_ms", sa.Integer),
    sa.Column("error", sa.Text),
    sa.Column("handled_by", sa.String(100)),                      # agent | <admin username>
    sa.Column("draft", sa.Text),             # agent's suggestion when a person sent something else
    sa.Column("topic", sa.String(40)),       # category chosen by the agent
    sa.Column("confidence", sa.String(10)),  # high | medium | low
    sa.Column("emotion", sa.String(20)),     # the person's main feeling, as read by the agent
    sa.Column("send_at", sa.Double),         # when a waiting reply goes out (epoch; Float is float32 on PG)
    sa.Column("follow_up", sa.Boolean),      # the waiting reply is a holding reply (becomes follow_up)
    sa.Column("media_kind", sa.String(20)),  # audio | image | audio+image | video | file | sticker | other
    sa.Column("media_text", sa.Text),        # transcript / image description (media bytes are never stored)
    sa.Column("media_status", sa.String(10), nullable=False, server_default="none"),  # none|ok|failed|skipped
    # Self-check critic (migration 0015): verdict + flag codes only, never
    # message content. Null = critic did not run (off/out of scope/not
    # auto-send). A revised reply keeps the original draft in `draft`.
    sa.Column("critic_verdict", sa.String(20)),  # ok | revised | escalate
    sa.Column("critic_flags", sa.Text),          # JSON list of flag codes
    sa.Index("idx_events_created", "created_at"),
    sa.Index("idx_events_status", "status"),
    sa.Index("idx_events_sender", "sender_id"),
    sa.Index("idx_events_platform", "platform"),
    sa.UniqueConstraint("platform", "external_id", name="uq_events_platform_external"),
    sqlite_autoincrement=True,  # never reuse ids: the dashboard orders by id
)

settings_table = sa.Table(
    "settings",
    metadata,
    sa.Column("key", sa.String(100), primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)

contacts = sa.Table(
    "contacts",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("platform", sa.String(20), nullable=False),
    sa.Column("sender_id", sa.String(64), nullable=False),
    sa.Column("name", sa.String(255)),
    sa.Column("first_seen", sa.Double, nullable=False),
    sa.Column("last_seen", sa.Double, nullable=False),
    sa.Column("message_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("tags", sa.Text, nullable=False, server_default=""),      # comma separated
    sa.Column("notes", sa.Text, nullable=False, server_default=""),     # written by the owner
    sa.Column("summary", sa.Text, nullable=False, server_default=""),   # written by the assistant
    sa.Column("relationship", sa.String(20), nullable=False, server_default=""),  # partner | family | friend | colleague | other | ""
    sa.Column("paused_until", sa.Double),               # epoch; while in the future, the owner handles this person
    sa.Column("updated_at", sa.Double, nullable=False),
    sa.Column("profile_checked_at", sa.Double),                          # last public-profile lookup
    sa.UniqueConstraint("platform", "sender_id", name="uq_contacts_sender"),
    sa.Index("idx_contacts_last_seen", "last_seen"),
    sqlite_autoincrement=True,
)

# Memory 2.0 (migration 0014): a fact can be a dated event, a promise or an
# open loop to follow up, with a confidence and a lifecycle. event_date is an
# ISO date string (YYYY-MM-DD, the day the fact is *about*, owner's timezone);
# due_at is an epoch (when a follow-up draft becomes due). Plain strings /
# epochs keep SQLite and PostgreSQL behaviour identical and JSON-safe.
FACT_KINDS = ("fact", "event", "promise", "preference", "joke", "nickname", "loop")
FACT_STATUSES = ("active", "done", "superseded", "expired")
FACT_CONFIDENCES = ("high", "medium", "low")
# Kinds that can become a follow-up draft when due_at passes.
LOOP_KINDS = ("loop", "promise", "event")

facts = sa.Table(
    "facts",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("contact_id", sa.Integer, sa.ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("source_event_id", sa.Integer),
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Column("kind", sa.String(20), nullable=False, server_default="fact"),
    sa.Column("event_date", sa.String(10)),               # ISO date the fact is about
    sa.Column("due_at", sa.Double),                       # epoch: follow up from here
    sa.Column("confidence", sa.String(10), nullable=False, server_default="high"),
    sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    sa.Column("superseded_by", sa.Integer, sa.ForeignKey("facts.id", ondelete="SET NULL", name="fk_facts_superseded_by")),
    sa.Index("idx_facts_contact", "contact_id"),
    sa.Index("idx_facts_contact_status", "contact_id", "status"),
    sa.Index("idx_facts_due", "status", "due_at"),
    sqlite_autoincrement=True,
)

POST_DRAFT = "draft"          # being written
POST_PENDING = "pending"      # waiting for the owner's approval
POST_SCHEDULED = "scheduled"  # approved, published at scheduled_at by the server
POST_PUBLISHED = "published"
POST_FAILED = "failed"
POST_PUBLISHING = "publishing"  # claimed for publishing right now (persisted before the API call)

posts = sa.Table(
    "posts",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Column("updated_at", sa.Double, nullable=False),
    sa.Column("brief", sa.Text, nullable=False, server_default=""),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("link", sa.Text),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("scheduled_at", sa.Double),
    sa.Column("published_at", sa.Double),
    sa.Column("fb_post_id", sa.String(128)),
    sa.Column("error", sa.Text),
    sa.Column("created_by", sa.String(100)),
    sa.Index("idx_posts_status", "status"),
    sqlite_autoincrement=True,
)

voice_examples = sa.Table(
    "voice_examples",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("platform", sa.String(20), nullable=False, server_default="facebook"),
    sa.Column("channel", sa.String(20), nullable=False, server_default="dm"),
    sa.Column("incoming", sa.Text, nullable=False),  # what the other person wrote
    sa.Column("reply", sa.Text, nullable=False),     # what the owner replied
    sa.Column("draft", sa.Text),                     # the agent's draft the owner replaced, if any
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Index("idx_voice_examples_created", "created_at"),
    sqlite_autoincrement=True,
)

plans = sa.Table(
    "plans",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Column("updated_at", sa.Double, nullable=False),
    sa.Column("goal", sa.Text, nullable=False),
    sa.Column("status", sa.String(20), nullable=False),  # active | done | cancelled
    sa.Column("created_by", sa.String(100)),
    sa.Index("idx_plans_created", "created_at"),
    sqlite_autoincrement=True,
)

plan_steps = sa.Table(
    "plan_steps",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("plan_id", sa.Integer, sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False),
    sa.Column("idx", sa.Integer, nullable=False),
    sa.Column("kind", sa.String(20), nullable=False),    # reply | hide | resolve | post
    sa.Column("event_id", sa.Integer),
    sa.Column("text", sa.Text),
    sa.Column("reason", sa.Text),
    sa.Column("status", sa.String(20), nullable=False),  # pending | running | done | skipped | failed
    sa.Column("error", sa.Text),
    sa.Column("result", sa.Text),
    sa.Column("created_at", sa.Double, nullable=False),
    sa.Column("updated_at", sa.Double, nullable=False),
    sa.Index("idx_plan_steps_plan", "plan_id"),
    sqlite_autoincrement=True,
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
    """Insert a new event. Returns None if (platform, external_id) was already seen (Meta retry)."""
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


def update_event_if(event_id: int, statuses: tuple[str, ...], **fields) -> dict | None:
    """Atomically update an event only while it is in one of `statuses` (compare-and-swap).

    Returns the updated row, or None when another actor already moved it — the
    guard that stops two concurrent approvals sending/publishing twice.
    """
    fields["updated_at"] = time.time()
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"Unknown columns: {unknown}")
    with _tx() as conn:
        if not conn.execute(sa.update(events).where(events.c.id == event_id, events.c.status.in_(statuses))
                            .values(**fields)).rowcount:
            return None
        return _select_event(conn, event_id)


def claim_event(event_id: int, statuses: tuple[str, ...], to_status: str = SENDING, **fields) -> dict | None:
    """Claim an event for an external action by moving it to `to_status` atomically."""
    return update_event_if(event_id, statuses, status=to_status, **fields)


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
            for col in (events.c.text, events.c.reply, events.c.reason, events.c.sender_name, events.c.media_text)
        )))
    if before_id:
        stmt = stmt.where(events.c.id < before_id)
    stmt = stmt.order_by(events.c.id.desc()).limit(max(1, min(limit, 200)))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def list_threads(q: str | None = None, needs_only: bool = False, platform: str | None = None,
                 limit: int = 100) -> list[dict]:
    """One row per person (platform + sender): their latest event, message count and how many wait for the owner."""
    pending = sa.func.sum(sa.case((events.c.status.in_(NEEDS_ATTENTION), 1), else_=0))
    stmt = (
        sa.select(events.c.platform, events.c.sender_id, sa.func.max(events.c.id).label("last_id"),
                  sa.func.count().label("n"), pending.label("pending"))
        .where(events.c.sender_id.is_not(None))
        .group_by(events.c.platform, events.c.sender_id)
    )
    if platform:
        stmt = stmt.where(events.c.platform == platform)
    if q:
        matching = sa.select(events.c.sender_id).where(sa.or_(*(
            col.icontains(q, autoescape=True) for col in (events.c.text, events.c.reply, events.c.sender_name))))
        named = sa.select(contacts.c.sender_id).where(contacts.c.name.icontains(q, autoescape=True))
        stmt = stmt.where(sa.or_(events.c.sender_id.in_(matching), events.c.sender_id.in_(named)))
    if needs_only:
        stmt = stmt.having(pending > 0)
    stmt = stmt.order_by(sa.func.max(events.c.id).desc()).limit(max(1, min(limit, 300)))
    with _tx() as conn:
        groups = conn.execute(stmt).all()
        if not groups:
            return []
        last = {r["id"]: r for r in (dict(x._mapping) for x in conn.execute(
            sa.select(events).where(events.c.id.in_([g.last_id for g in groups]))))}
        people = {(c.platform, c.sender_id): dict(c._mapping) for c in conn.execute(
            sa.select(contacts).where(contacts.c.sender_id.in_([g.sender_id for g in groups])))}
    out = []
    for g in groups:
        contact = people.get((g.platform, g.sender_id))
        ev = last[g.last_id]
        out.append({
            "platform": g.platform, "sender_id": g.sender_id,
            "name": (contact or {}).get("name") or ev.get("sender_name"),
            "contact_id": (contact or {}).get("id"),
            "count": g.n, "pending": int(g.pending or 0), "last": ev,
        })
    return out


def thread_events(platform: str, sender_id: str, limit: int = 200) -> list[dict]:
    """A person's events, oldest first (the most recent `limit`)."""
    stmt = (sa.select(events).where(events.c.platform == platform, events.c.sender_id == sender_id)
            .order_by(events.c.id.desc()).limit(max(1, min(limit, 500))))
    with _tx() as conn:
        return list(reversed([dict(r._mapping) for r in conn.execute(stmt)]))


def thread_events_before(platform: str, sender_id: str, before_id: int,
                         channel: str = "dm", limit: int = 16) -> list[dict]:
    """A person's events before `before_id`, oldest first, filtered in SQL
    BEFORE the limit: comments/proactive/outgoing rows and concurrently
    arrived newer messages must not consume history slots (that left the
    decider with an empty or truncated conversation, so replies read as
    unrelated to the chat)."""
    stmt = (sa.select(events).where(events.c.platform == platform,
                                    events.c.sender_id == sender_id,
                                    events.c.channel == channel,
                                    events.c.id < before_id)
            .order_by(events.c.id.desc()).limit(max(1, min(limit, 500))))
    with _tx() as conn:
        return list(reversed([dict(r._mapping) for r in conn.execute(stmt)]))


def has_newer_dm(platform: str, sender_id: str | None, after_id: int) -> bool:
    """A newer genuine DM from this person is already in flight/answered:
    a queued reply to the older message would ignore it."""
    if not sender_id:
        return False
    stmt = (sa.select(events.c.id).where(
        events.c.platform == platform, events.c.sender_id == sender_id,
        events.c.channel == "dm", events.c.id > after_id,
        events.c.text.is_not(None),
        events.c.status.in_((THINKING, WAITING, SENDING, SENT, FOLLOW_UP, DRAFT, ESCALATED)))
        .limit(1))
    with _tx() as conn:
        return conn.execute(stmt).first() is not None


def recent_sent_reply(platform: str, sender_id: str, text: str, since: float) -> bool:
    """Did we (agent or owner via dashboard) just send exactly this text to
    this person? Used to tell the agent's own echo from a manual reply."""
    stmt = (sa.select(events.c.id).where(
        events.c.platform == platform, events.c.sender_id == sender_id,
        events.c.channel == "dm", events.c.reply == text,
        events.c.status.in_((SENT, FOLLOW_UP)), events.c.updated_at >= since)
        .limit(1))
    with _tx() as conn:
        return conn.execute(stmt).first() is not None


def _hour_bucket(since: float):
    """Whole hours since `since`. CAST truncates in SQLite but rounds in PostgreSQL."""
    hours = (events.c.created_at - since) / 3600
    if not _is_sqlite():
        hours = sa.func.floor(hours)
    return sa.cast(hours, sa.Integer)


def _critic_stats(rows) -> dict:
    """Critic catch rate: checked = verdict recorded, caught = revised or
    held for the owner. Rate is None until the critic has checked anything."""
    by_verdict = {r.critic_verdict: r.n for r in rows}
    checked = sum(by_verdict.values())
    caught = by_verdict.get("revised", 0) + by_verdict.get("escalate", 0)
    return {"checked": checked, "revised": by_verdict.get("revised", 0),
            "escalated": by_verdict.get("escalate", 0),
            "catch_rate": round(caught / checked, 3) if checked else None}


def stats(now: float | None = None) -> dict:
    now = now or time.time()
    day_ago, week_ago = now - 86400, now - 7 * 86400
    recent = (events.c.created_at >= day_ago) & events.c.text.is_not(None)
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
        total_7d = conn.execute(sa.select(sa.func.count()).where(
            events.c.created_at >= week_ago, events.c.text.is_not(None))).scalar_one()
        avg_lat, max_lat = conn.execute(
            sa.select(sa.func.avg(events.c.latency_ms), sa.func.max(events.c.latency_ms))
            .where(recent, events.c.latency_ms.is_not(None))
        ).one()
        attention = conn.execute(
            sa.select(sa.func.count()).where(events.c.status.in_(NEEDS_ATTENTION))
        ).scalar_one()
        critic_rows = conn.execute(
            sa.select(events.c.critic_verdict, count)
            .where(recent, events.c.critic_verdict.is_not(None))
            .group_by(events.c.critic_verdict)).all()
        hourly_rows = conn.execute(
            sa.select(bucket, events.c.channel, count).where(recent).group_by(bucket, events.c.channel)
        ).all()
    hourly = [{"hour_start": day_ago + i * 3600, "dm": 0, "comment": 0} for i in range(24)]
    for r in hourly_rows:
        if 0 <= r.h < 24 and r.channel in ("dm", "comment"):
            hourly[r.h][r.channel] = r.n
    handled = sum(by_status_24h.get(s, 0) for s in (SENT, HIDDEN, IGNORED, FOLLOW_UP))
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
        "critic_24h": _critic_stats(critic_rows),
    }


def purge_older_than(days: int) -> int:
    """Delete messages, and people not heard from, older than `days`. Returns messages deleted."""
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    now = time.time()
    # Never purge a person the owner wrote notes about, or one currently paused:
    # retention is for forgotten contacts, not for the owner's own records.
    stale_where = (
        (contacts.c.last_seen < cutoff)
        & sa.or_(contacts.c.notes.is_(None), sa.func.trim(contacts.c.notes) == "")
        & sa.or_(contacts.c.paused_until.is_(None), contacts.c.paused_until <= now)
    )
    with _tx() as conn:
        removed = conn.execute(sa.delete(events).where(events.c.created_at < cutoff)).rowcount
        stale = sa.select(contacts.c.id).where(stale_where)
        # Structured facts (0014) go with the person, loops included; clear the
        # self-reference first so the delete order cannot trip the FK.
        conn.execute(sa.update(facts).where(facts.c.contact_id.in_(stale)).values(superseded_by=None))
        conn.execute(sa.delete(facts).where(facts.c.contact_id.in_(stale)))
        conn.execute(sa.delete(contacts).where(stale_where))
        return removed


def human_replies(limit: int = 500) -> list[dict]:
    """Replies a person sent (not the agent), newest first: the examples of the owner's voice."""
    stmt = (
        sa.select(events)
        .where(events.c.status == SENT, events.c.reply.is_not(None), events.c.handled_by != "agent",
               events.c.handled_by.is_not(None))
        .order_by(events.c.id.desc())
        .limit(limit)
    )
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def add_voice_example(incoming: str, reply: str, draft: str | None = None, platform: str = "facebook",
                      channel: str = "dm", now: float | None = None) -> dict:
    """One imported example of the owner's voice (a past chat the owner pasted in)."""
    now = now or time.time()
    with _tx() as conn:
        r = conn.execute(sa.insert(voice_examples).values(
            platform=platform, channel=channel, incoming=incoming, reply=reply, draft=draft, created_at=now))
        return dict(conn.execute(sa.select(voice_examples).where(voice_examples.c.id == r.inserted_primary_key[0])).first()._mapping)


def list_voice_examples(limit: int = 500) -> list[dict]:
    """Imported voice examples, newest first."""
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(
            sa.select(voice_examples).order_by(voice_examples.c.id.desc()).limit(limit))]


def delete_voice_example(example_id: int) -> bool:
    with _tx() as conn:
        return conn.execute(sa.delete(voice_examples).where(voice_examples.c.id == example_id)).rowcount > 0


def create_plan(goal: str, created_by: str | None = None, now: float | None = None) -> dict:
    now = now or time.time()
    with _tx() as conn:
        pid = conn.execute(sa.insert(plans).values(created_at=now, updated_at=now, goal=goal,
                                                   status="active", created_by=created_by).returning(plans.c.id)).scalar_one()
        return _row(conn.execute(sa.select(plans).where(plans.c.id == pid)).first())


def get_plan(plan_id: int) -> dict | None:
    with _tx() as conn:
        return _row(conn.execute(sa.select(plans).where(plans.c.id == plan_id)).first())


def list_plans(limit: int = 50) -> list[dict]:
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(sa.select(plans).order_by(plans.c.id.desc()).limit(limit))]


def update_plan(plan_id: int, **fields) -> dict | None:
    with _tx() as conn:
        conn.execute(sa.update(plans).where(plans.c.id == plan_id).values(updated_at=time.time(), **fields))
        return _row(conn.execute(sa.select(plans).where(plans.c.id == plan_id)).first())


def delete_plan(plan_id: int) -> bool:
    with _tx() as conn:
        conn.execute(sa.delete(plan_steps).where(plan_steps.c.plan_id == plan_id))
        return conn.execute(sa.delete(plans).where(plans.c.id == plan_id)).rowcount > 0


def add_plan_step(plan_id: int, idx: int, kind: str, event_id: int | None = None, text: str = "",
                  reason: str = "", now: float | None = None) -> dict:
    now = now or time.time()
    with _tx() as conn:
        sid = conn.execute(sa.insert(plan_steps).values(
            plan_id=plan_id, idx=idx, kind=kind, event_id=event_id, text=text, reason=reason,
            status="pending", created_at=now, updated_at=now).returning(plan_steps.c.id)).scalar_one()
        return _row(conn.execute(sa.select(plan_steps).where(plan_steps.c.id == sid)).first())


def get_plan_step(step_id: int) -> dict | None:
    with _tx() as conn:
        return _row(conn.execute(sa.select(plan_steps).where(plan_steps.c.id == step_id)).first())


def list_plan_steps(plan_id: int) -> list[dict]:
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(
            sa.select(plan_steps).where(plan_steps.c.plan_id == plan_id).order_by(plan_steps.c.idx, plan_steps.c.id))]


def update_plan_step(step_id: int, **fields) -> dict | None:
    with _tx() as conn:
        conn.execute(sa.update(plan_steps).where(plan_steps.c.id == step_id).values(updated_at=time.time(), **fields))
        return _row(conn.execute(sa.select(plan_steps).where(plan_steps.c.id == step_id)).first())


def update_plan_step_if(step_id: int, statuses: tuple[str, ...], **fields) -> dict | None:
    """Atomically update a plan step only while it is in one of `statuses` (claim before running)."""
    with _tx() as conn:
        if not conn.execute(sa.update(plan_steps).where(plan_steps.c.id == step_id,
                                                        plan_steps.c.status.in_(statuses))
                            .values(updated_at=time.time(), **fields)).rowcount:
            return None
        return _row(conn.execute(sa.select(plan_steps).where(plan_steps.c.id == step_id)).first())


def edited_events(limit: int = 100) -> list[dict]:
    """Events where the owner sent something different from the agent's draft (draft = the proposal).

    Critic revisions also keep the original in `draft`, but the agent sent
    those itself (handled_by='agent'): they are not owner edits and must
    not pollute shadow pairs or learn-from-edits. Once the owner rewrites
    a critic-held/revised draft, handled_by is the owner and it counts.
    """
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(
            sa.select(events).where(events.c.draft.is_not(None),
                                    sa.or_(events.c.handled_by.is_(None),
                                           events.c.handled_by != "agent"))
            .order_by(events.c.id.desc()).limit(limit))]


def critic_revised_events(limit: int = 100) -> list[dict]:
    """Replies the critic revised before sending (draft = original, reply =
    what went out): shadow edit pairs for growing the eval set (3.4)."""
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(
            sa.select(events).where(events.c.critic_verdict == "revised",
                                    events.c.draft.is_not(None),
                                    events.c.status.in_((SENT, FOLLOW_UP)))
            .order_by(events.c.id.desc()).limit(limit))]


def topic_edit_stats(since: float | None = None) -> tuple[dict, dict]:
    """(owner rewrites per topic, agent-drafted replies per topic) for learn-from-edits.

    The denominator counts every reply the agent drafted that reached an outcome:
    sent as-is by the agent (handled_by='agent'), sent as a holding reply, approved
    unchanged by the owner, or rewritten by the owner (draft set). Counting only
    rows still handled_by='agent' inverted the metric: each rewrite left the
    denominator, so rewriting everything made it zero and the topic never flipped.
    Only decided outcomes count (sent/follow_up); undecided drafts do not.
    """
    stmt = (sa.select(events.c.topic, events.c.draft, events.c.handled_by)
            .where(events.c.topic.is_not(None), events.c.action == "reply",
                   events.c.status.in_((SENT, FOLLOW_UP))))
    if since is not None:
        stmt = stmt.where(events.c.updated_at >= since)
    with _tx() as conn:
        rows = conn.execute(stmt).all()
    edits: dict[str, int] = {}
    drafted: dict[str, int] = {}
    for topic, draft, handled_by in rows:
        if handled_by == "agent" or draft:
            drafted[topic] = drafted.get(topic, 0) + 1
            if draft and handled_by != "agent":
                edits[topic] = edits.get(topic, 0) + 1
        elif handled_by:
            # Owner sent the agent's proposal unchanged (approved draft: action is
            # still 'reply', no draft kept). Owner-written replies to escalations
            # keep action='escalate', so they are not counted here.
            drafted[topic] = drafted.get(topic, 0) + 1
    return edits, drafted


def agent_replies_since(platform: str, sender_id: str, since: float) -> int:
    """Automatic replies to one person since `since`, for the per-person rate limit.

    Counts holding replies (follow_up) and replies already queued/being sent
    (waiting/sending) too: counting only sent/hidden let a burst of queued or
    holding replies sail past the limit.
    """
    with _tx() as conn:
        return conn.execute(
            sa.select(sa.func.count()).where(
                events.c.platform == platform, events.c.sender_id == sender_id, events.c.handled_by == "agent",
                events.c.status.in_((SENT, HIDDEN, FOLLOW_UP, WAITING, SENDING)),
                events.c.updated_at >= since,
            )
        ).scalar_one()


def errors_since(since: float) -> int:
    """Failed sends since `since`, for the circuit breaker. Unsupported actions
    (e.g. hiding an Instagram comment) are not send failures and never count."""
    with _tx() as conn:
        return conn.execute(
            sa.select(sa.func.count()).where(
                events.c.status == ERROR, events.c.updated_at >= since,
                sa.or_(events.c.error.is_(None), ~events.c.error.like("Unsupported:%")),
            )
        ).scalar_one()


def events_since(since: float, statuses: tuple[str, ...] | None = None, limit: int = 2000) -> list[dict]:
    stmt = sa.select(events).where(events.c.created_at >= since)
    if statuses:
        stmt = stmt.where(events.c.status.in_(statuses))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt.order_by(events.c.id.desc()).limit(limit))]


def touch_contact(platform: str, sender_id: str, name: str | None = None, now: float | None = None) -> dict:
    """Record one more message from a person, creating them on first contact."""
    now = now or time.time()
    key = (contacts.c.platform == platform) & (contacts.c.sender_id == sender_id)
    with _tx() as conn:
        found = conn.execute(sa.select(contacts.c.id).where(key)).scalar()
        if found is None:
            try:
                with conn.begin_nested():
                    conn.execute(sa.insert(contacts).values(
                        platform=platform, sender_id=sender_id, name=name, first_seen=now, last_seen=now,
                        message_count=1, updated_at=now))
                return _row(conn.execute(sa.select(contacts).where(key)).first())
            except sa.exc.IntegrityError:
                pass  # created by a concurrent message; fall through to update
        values = {"last_seen": now, "message_count": contacts.c.message_count + 1, "updated_at": now}
        if name:
            values["name"] = name
        conn.execute(sa.update(contacts).where(key).values(**values))
        return _row(conn.execute(sa.select(contacts).where(key)).first())


def backfill_contacts() -> int:
    """Create people from stored messages, once, when the contacts table is still empty."""
    with _tx() as conn:
        if conn.execute(sa.select(sa.func.count()).select_from(contacts)).scalar_one():
            return 0
        rows = conn.execute(
            sa.select(events.c.platform, events.c.sender_id, sa.func.min(events.c.created_at).label("first"),
                      sa.func.max(events.c.created_at).label("last"), sa.func.count().label("n"),
                      sa.func.max(events.c.sender_name).label("name"))
            .where(events.c.sender_id.is_not(None))
            .group_by(events.c.platform, events.c.sender_id)
        ).all()
        if rows:
            conn.execute(sa.insert(contacts), [
                {"platform": r.platform, "sender_id": r.sender_id, "name": r.name, "first_seen": r.first,
                 "last_seen": r.last, "message_count": r.n, "updated_at": time.time()} for r in rows])
        return len(rows)


def get_contact(contact_id: int) -> dict | None:
    with _tx() as conn:
        return _row(conn.execute(sa.select(contacts).where(contacts.c.id == contact_id)).first())


def find_contact(platform: str, sender_id: str) -> dict | None:
    with _tx() as conn:
        return _row(conn.execute(sa.select(contacts).where(
            contacts.c.platform == platform, contacts.c.sender_id == sender_id)).first())


def list_contacts(q: str | None = None, tag: str | None = None, limit: int = 100) -> list[dict]:
    stmt = sa.select(contacts)
    if q:
        stmt = stmt.where(sa.or_(*(c.icontains(q, autoescape=True)
                                   for c in (contacts.c.name, contacts.c.summary, contacts.c.notes, contacts.c.tags))))
    if tag:
        stmt = stmt.where(("," + contacts.c.tags + ",").icontains("," + tag + ",", autoescape=True))
    stmt = stmt.order_by(contacts.c.last_seen.desc()).limit(max(1, min(limit, 500)))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def proactive_candidates(limit: int = 50) -> list[dict]:
    """People worth considering for a proactive message, longest-silent first.

    Close relationships come first, then silence — taking the most recent
    contacts (the old behaviour) cut exactly the long-silent people this
    feature exists for. People known only from comments are excluded: their
    author id is not a DM id, so a proactive DM draft could never be sent.
    (A contact with no stored events is kept: nothing proves they are
    comment-only.)
    """
    dm = sa.exists().where(events.c.platform == contacts.c.platform,
                           events.c.sender_id == contacts.c.sender_id, events.c.channel == "dm")
    any_event = sa.exists().where(events.c.platform == contacts.c.platform,
                                  events.c.sender_id == contacts.c.sender_id)
    close = sa.case((contacts.c.relationship.in_(("partner", "family", "friend")), 0), else_=1)
    stmt = (sa.select(contacts).where(sa.or_(dm, ~any_event))
            .order_by(close, contacts.c.last_seen.asc()).limit(max(1, min(limit, 500))))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def loop_drafts_since(since: float) -> int:
    """Memory 2.0 follow-up drafts created since `since` (daily rate limit)."""
    with _tx() as conn:
        return conn.execute(sa.select(sa.func.count()).where(
            events.c.external_id.like("proactive:loop:%"),
            events.c.created_at >= since)).scalar_one()


def contact_channels(platform: str, sender_id: str) -> set[str]:
    """Which channels this person has ever been seen on ('dm' and/or 'comment')."""
    with _tx() as conn:
        return {r[0] for r in conn.execute(sa.select(events.c.channel).where(
            events.c.platform == platform, events.c.sender_id == sender_id).distinct())}


def open_proactive_draft(platform: str, sender_id: str) -> dict | None:
    """An unsent proactive draft for this person, if one already exists."""
    with _tx() as conn:
        return _row(conn.execute(sa.select(events).where(
            events.c.platform == platform, events.c.sender_id == sender_id, events.c.status == DRAFT,
            events.c.external_id.like("proactive:%")).order_by(events.c.id.desc())).first())


CONTACT_EDITABLE = {"name", "tags", "notes", "summary", "relationship", "paused_until", "profile_checked_at"}

RELATIONSHIPS = ("partner", "family", "friend", "colleague", "other")


def update_contact(contact_id: int, **fields) -> dict | None:
    unknown = set(fields) - CONTACT_EDITABLE
    if unknown:
        raise ValueError(f"Unknown contact fields: {unknown}")
    if "relationship" in fields and fields["relationship"] not in (*RELATIONSHIPS, ""):
        raise ValueError(f"Unknown relationship: {fields['relationship']!r}")
    with _tx() as conn:
        conn.execute(sa.update(contacts).where(contacts.c.id == contact_id).values(updated_at=time.time(), **fields))
        return _row(conn.execute(sa.select(contacts).where(contacts.c.id == contact_id)).first())


def delete_contact(contact_id: int) -> bool:
    """Forget a person: their profile, facts and every stored message from them."""
    with _tx() as conn:
        c = _row(conn.execute(sa.select(contacts).where(contacts.c.id == contact_id)).first())
        if not c:
            return False
        conn.execute(sa.update(facts).where(facts.c.contact_id == contact_id).values(superseded_by=None))
        conn.execute(sa.delete(facts).where(facts.c.contact_id == contact_id))
        conn.execute(sa.delete(events).where(events.c.platform == c["platform"], events.c.sender_id == c["sender_id"]))
        conn.execute(sa.delete(contacts).where(contacts.c.id == contact_id))
        return True


def set_sender_name(platform: str, sender_id: str, name: str) -> None:
    """Show a person's real name on all their stored messages."""
    with _tx() as conn:
        conn.execute(sa.update(events).where(events.c.platform == platform, events.c.sender_id == sender_id)
                     .values(sender_name=name))


def contacts_without_profile(limit: int = 200) -> list[dict]:
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(
            sa.select(contacts).where(contacts.c.profile_checked_at.is_(None)).limit(limit))]


FACT_EDITABLE = {"text", "kind", "event_date", "due_at", "confidence", "status"}


def _validate_fact_fields(fields: dict) -> None:
    unknown = set(fields) - FACT_EDITABLE
    if unknown:
        raise ValueError(f"Unknown fact fields: {unknown}")
    if "kind" in fields and fields["kind"] not in FACT_KINDS:
        raise ValueError(f"Unknown fact kind: {fields['kind']!r}")
    if "status" in fields and fields["status"] not in FACT_STATUSES:
        raise ValueError(f"Unknown fact status: {fields['status']!r}")
    if "confidence" in fields and fields["confidence"] not in FACT_CONFIDENCES:
        raise ValueError(f"Unknown fact confidence: {fields['confidence']!r}")
    if fields.get("event_date") is not None:
        import datetime

        try:
            datetime.date.fromisoformat(str(fields["event_date"]))
        except ValueError:
            raise ValueError(f"event_date must be YYYY-MM-DD: {fields['event_date']!r}") from None
    if fields.get("due_at") is not None and not isinstance(fields["due_at"], (int, float)):
        raise ValueError("due_at must be epoch seconds or null")
    if "text" in fields and not str(fields["text"]).strip():
        raise ValueError("Fact text must not be empty")


def add_facts(contact_id: int, items: list, source_event_id: int | None = None) -> list[int]:
    """Add facts; each item is a plain string (legacy) or a dict with text plus
    any of kind/event_date/due_at/confidence/status. Returns the new ids."""
    rows = []
    for item in items:
        fields = {"text": item} if isinstance(item, str) else dict(item)
        fields = {k: v for k, v in fields.items() if v is not None or k in ("event_date", "due_at")}
        if not str(fields.get("text") or "").strip():
            continue
        _validate_fact_fields(fields)
        rows.append({"contact_id": contact_id, "source_event_id": source_event_id,
                     "created_at": time.time(), **fields})
    ids: list[int] = []
    if rows:
        with _tx() as conn:
            for row in rows:
                ids.append(conn.execute(sa.insert(facts).values(**row).returning(facts.c.id)).scalar_one())
    return ids


def list_facts(contact_id: int, limit: int = 50, status: str | None = None) -> list[dict]:
    """A person's facts, newest first. `status` filters (e.g. "active")."""
    stmt = sa.select(facts).where(facts.c.contact_id == contact_id)
    if status:
        stmt = stmt.where(facts.c.status == status)
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt.order_by(facts.c.id.desc()).limit(limit))]


def get_fact(contact_id: int, fact_id: int) -> dict | None:
    with _tx() as conn:
        return _row(conn.execute(sa.select(facts).where(
            facts.c.id == fact_id, facts.c.contact_id == contact_id)).first())


def update_fact(contact_id: int, fact_id: int, **fields) -> dict | None:
    """Owner edit of one fact (text/kind/dates/confidence/status)."""
    _validate_fact_fields(fields)
    if not fields:
        return get_fact(contact_id, fact_id)
    with _tx() as conn:
        if not conn.execute(sa.update(facts).where(
                facts.c.id == fact_id, facts.c.contact_id == contact_id).values(**fields)).rowcount:
            return None
        return _row(conn.execute(sa.select(facts).where(facts.c.id == fact_id)).first())


def transition_fact(fact_id: int, from_status: str, **fields) -> bool:
    """Compare-and-swap a fact out of `from_status` (e.g. active -> done when a
    follow-up draft is created, so two scheduler runs cannot draft twice).
    Internal fields (superseded_by) are allowed here, unlike owner edits."""
    allowed = FACT_EDITABLE | {"superseded_by"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown fact fields: {unknown}")
    _validate_fact_fields({k: v for k, v in fields.items() if k in FACT_EDITABLE})
    with _tx() as conn:
        return conn.execute(sa.update(facts).where(
            facts.c.id == fact_id, facts.c.status == from_status).values(**fields)).rowcount > 0


def due_loops(now: float, limit: int = 50) -> list[dict]:
    """Active loops/promises/events whose follow-up time has come, oldest due
    first, with the person's platform/sender/pause state joined in."""
    stmt = (sa.select(facts, contacts.c.platform, contacts.c.sender_id, contacts.c.name.label("contact_name"),
                      contacts.c.relationship, contacts.c.paused_until)
            .join(contacts, contacts.c.id == facts.c.contact_id)
            .where(facts.c.status == "active", facts.c.kind.in_(LOOP_KINDS),
                   facts.c.due_at.is_not(None), facts.c.due_at <= now)
            .order_by(facts.c.due_at.asc()).limit(max(1, min(limit, 200))))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def upcoming_loops(contact_id: int, until: float, limit: int = 20) -> list[dict]:
    """A person's active loops due by `until` (epoch), soonest first."""
    stmt = (sa.select(facts).where(facts.c.contact_id == contact_id, facts.c.status == "active",
                                   facts.c.kind.in_(LOOP_KINDS), facts.c.due_at.is_not(None),
                                   facts.c.due_at <= until)
            .order_by(facts.c.due_at.asc()).limit(limit))
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt)]


def expire_stale_loops(cutoff: float) -> int:
    """Close loops whose follow-up time passed long ago (before `cutoff`):
    drafting "exam kemon hoilo?" a month late helps nobody."""
    with _tx() as conn:
        return conn.execute(sa.update(facts).where(
            facts.c.status == "active", facts.c.kind.in_(LOOP_KINDS),
            facts.c.due_at.is_not(None), facts.c.due_at < cutoff).values(status="expired")).rowcount


def delete_fact(contact_id: int, fact_id: int) -> bool:
    with _tx() as conn:
        conn.execute(sa.update(facts).where(facts.c.superseded_by == fact_id).values(superseded_by=None))
        return conn.execute(sa.delete(facts).where(facts.c.id == fact_id, facts.c.contact_id == contact_id)).rowcount > 0


POST_EDITABLE = {"brief", "text", "link", "status", "scheduled_at", "published_at", "fb_post_id", "error"}


def create_post(**fields) -> dict:
    now = time.time()
    with _tx() as conn:
        new_id = conn.execute(
            sa.insert(posts).values(created_at=now, updated_at=now, **fields).returning(posts.c.id)).scalar_one()
        return _row(conn.execute(sa.select(posts).where(posts.c.id == new_id)).first())


def get_post(post_id: int) -> dict | None:
    with _tx() as conn:
        return _row(conn.execute(sa.select(posts).where(posts.c.id == post_id)).first())


def update_post(post_id: int, **fields) -> dict | None:
    unknown = set(fields) - POST_EDITABLE
    if unknown:
        raise ValueError(f"Unknown post fields: {unknown}")
    with _tx() as conn:
        conn.execute(sa.update(posts).where(posts.c.id == post_id).values(updated_at=time.time(), **fields))
        return _row(conn.execute(sa.select(posts).where(posts.c.id == post_id)).first())


def update_post_if(post_id: int, statuses: tuple[str, ...], **fields) -> dict | None:
    """Atomically update a post only while it is in one of `statuses` (claim before publishing)."""
    unknown = set(fields) - POST_EDITABLE
    if unknown:
        raise ValueError(f"Unknown post fields: {unknown}")
    with _tx() as conn:
        if not conn.execute(sa.update(posts).where(posts.c.id == post_id, posts.c.status.in_(statuses))
                            .values(updated_at=time.time(), **fields)).rowcount:
            return None
        return _row(conn.execute(sa.select(posts).where(posts.c.id == post_id)).first())


def list_posts(status: list[str] | None = None, limit: int = 200) -> list[dict]:
    stmt = sa.select(posts)
    if status:
        stmt = stmt.where(posts.c.status.in_(status))
    stmt = stmt.order_by(sa.func.coalesce(posts.c.scheduled_at, posts.c.published_at, posts.c.created_at).desc())
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(stmt.limit(max(1, min(limit, 500))))]


def claim_due_posts(now: float) -> list[dict]:
    """Scheduled posts whose time has come, marked as publishing so no other loop takes them."""
    with _tx() as conn:
        due = [dict(r._mapping) for r in conn.execute(
            sa.select(posts).where(posts.c.status == POST_SCHEDULED, posts.c.scheduled_at <= now))]
        claimed = []
        for p in due:  # claim each atomically: a second loop/approval must not publish it too
            if conn.execute(sa.update(posts).where(posts.c.id == p["id"], posts.c.status == POST_SCHEDULED)
                            .values(status=POST_PUBLISHING, updated_at=now)).rowcount:
                claimed.append({**p, "status": POST_PUBLISHING})
        return claimed


def delete_post(post_id: int) -> bool:
    """Delete a studio post. A post being published right now is never deleted under the publisher."""
    with _tx() as conn:
        return conn.execute(sa.delete(posts).where(posts.c.id == post_id,
                                                   posts.c.status != POST_PUBLISHING)).rowcount > 0


def claim_due_replies(now: float) -> list[dict]:
    """Waiting replies whose time has come, marked as sending so nothing else takes them.

    A waiting auto-reply is also due 30 s after it was scheduled (updated_at),
    however far out send_at sits — replies queued before the 30 s cap existed
    (or during sleep hours) must not keep waiting past it.
    """
    with _tx() as conn:
        due = [dict(r._mapping) for r in conn.execute(
            sa.select(events).where(events.c.status == WAITING,
                                    sa.or_(events.c.send_at <= now,
                                           events.c.updated_at <= now - 30)).order_by(events.c.id))]
        taken = []
        for ev in due:
            if conn.execute(sa.update(events).where(events.c.id == ev["id"], events.c.status == WAITING)
                            .values(status=SENDING, updated_at=now)).rowcount:
                taken.append({**ev, "status": SENDING, "updated_at": now})
        return taken


def take_waiting(event_id: int) -> bool:
    """Move one waiting reply to sending (the owner sends it now). False if it already left."""
    with _tx() as conn:
        return conn.execute(sa.update(events).where(events.c.id == event_id, events.c.status == WAITING)
                            .values(status=SENDING, updated_at=time.time())).rowcount > 0


def take_sending(event_id: int, claimed_at: float | None) -> dict | None:
    """Take exclusive ownership of a 'sending' event for delivery.

    The claim is the (status, updated_at) pair from when the event was claimed
    out of 'waiting': the first deliver() bumps updated_at, so a second
    deliver() with the same stale dict (or a concurrent one) gets None and
    must not send again.
    """
    now = time.time()
    if claimed_at is not None:
        now = max(now, claimed_at + 0.001)
    with _tx() as conn:
        stmt = sa.update(events).where(events.c.id == event_id, events.c.status == SENDING)
        if claimed_at is not None:
            stmt = stmt.where(events.c.updated_at == claimed_at)
        if not conn.execute(stmt.values(updated_at=now)).rowcount:
            return None
        return _select_event(conn, event_id)


def waiting_events() -> list[dict]:
    with _tx() as conn:
        return [dict(r._mapping) for r in conn.execute(sa.select(events).where(events.c.status == WAITING))]


def merge_waiting(platform: str, sender_id: str, before_id: int) -> list[dict]:
    """The person wrote again: their earlier unsent replies are dropped and answered together."""
    with _tx() as conn:
        rows = [dict(r._mapping) for r in conn.execute(sa.select(events).where(
            events.c.platform == platform, events.c.sender_id == sender_id, events.c.channel == "dm",
            events.c.status.in_((WAITING, THINKING)), events.c.id < before_id))]
        merged = []
        for ev in rows:
            if conn.execute(sa.update(events).where(events.c.id == ev["id"],
                                                    events.c.status.in_((WAITING, THINKING)))
                            .values(status=MERGED, send_at=None)).rowcount:
                merged.append({**ev, "status": MERGED, "send_at": None})
        return merged


def release_stuck_sending() -> int:
    """After a restart: a reply caught mid-send may or may not have gone out. Never send it twice:
    mark it as an error so the owner checks the conversation."""
    with _tx() as conn:
        return conn.execute(sa.update(events).where(events.c.status == SENDING).values(
            status=ERROR, error="Interrupted while sending. Check the conversation before sending again.")).rowcount


def recover_stuck(max_age_seconds: float = 0, now: float | None = None) -> dict[str, int]:
    """Unstick work interrupted by a crash/restart. Returns counts by kind.

    - events left 'thinking' (decide() died, or the process did; Meta retries are
      deduped, so without this they would never be looked at again) become
      'escalated' for the owner;
    - posts left 'publishing' become 'failed' (they may or may not be live:
      the error says to check the Page before approving again);
    - plan steps left 'running' become 'failed';
    - replies left 'sending' become 'error' (same rule as release_stuck_sending).
    With max_age_seconds=0 everything in those states is recovered (startup:
    nothing from a previous process can still be running). Periodically, pass
    an age so genuinely in-flight work is left alone.
    """
    now = time.time() if now is None else now
    cutoff = now - max_age_seconds
    counts = {"thinking": 0, "publishing": 0, "plan_steps": 0, "sending": 0}
    with _tx() as conn:
        counts["thinking"] = conn.execute(sa.update(events).where(
            events.c.status == THINKING, events.c.updated_at <= cutoff).values(
            status=ESCALATED, action="escalate", handled_by="agent", updated_at=now,
            reason="Interrupted while the agent was deciding. Please handle this one yourself.",
            error=None)).rowcount
        counts["publishing"] = conn.execute(sa.update(posts).where(
            posts.c.status == POST_PUBLISHING, posts.c.updated_at <= cutoff).values(
            status=POST_FAILED, updated_at=now,
            error="Interrupted while publishing. Check the Page before approving again: it may already be live.")).rowcount
        counts["plan_steps"] = conn.execute(sa.update(plan_steps).where(
            plan_steps.c.status == "running", plan_steps.c.updated_at <= cutoff).values(
            status="failed", updated_at=now, error="Interrupted while running.")).rowcount
        counts["sending"] = conn.execute(sa.update(events).where(
            events.c.status == SENDING, events.c.updated_at <= cutoff).values(
            status=ERROR, updated_at=now,
            error="Interrupted while sending. Check the conversation before sending again.")).rowcount
    return counts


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
        conn.execute(sa.update(facts).values(superseded_by=None))
        conn.execute(sa.delete(facts))
        conn.execute(sa.delete(contacts))
        conn.execute(sa.delete(posts))
        conn.execute(sa.delete(plan_steps))
        conn.execute(sa.delete(plans))
        conn.execute(sa.delete(voice_examples))
        conn.execute(sa.delete(events))
        conn.execute(sa.delete(settings_table))


def delete_setting(key: str) -> None:
    with _tx() as conn:
        conn.execute(sa.delete(settings_table).where(settings_table.c.key == key))
