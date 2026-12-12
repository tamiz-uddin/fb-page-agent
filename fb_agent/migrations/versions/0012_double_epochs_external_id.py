"""Double epoch columns, and external_id unique per platform.

- events.send_at and contacts.paused_until were sa.Float: on PostgreSQL that is
  float32, which rounds epoch seconds to about ±64 s. They become Double, like
  every other epoch column.
- events.external_id was globally unique. The same id on Facebook and
  Instagram is two different messages, so uniqueness becomes
  (platform, external_id) — matching the dedupe the pipeline intends.

The events table is recreated (copy, drop, rename) rather than altered: the
old unique constraint is unnamed on SQLite, so it cannot be dropped by name
there, and recreation behaves the same on PostgreSQL and SQLite. No other
table has a foreign key to events, so this is safe. Downgrading recreates the
old shape and will fail if the same external_id now exists on two platforms.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

# Column order/names as of revision 0011; data is copied by name.
_COLUMNS = (
    "id", "created_at", "updated_at", "platform", "channel", "external_id",
    "sender_id", "sender_name", "post_id", "thread_id", "text", "action",
    "reply", "reason", "status", "latency_ms", "error", "handled_by",
    "draft", "topic", "confidence", "emotion", "send_at", "follow_up",
)


def _events_table(name: str, send_at_type, unique_columns: tuple[str, ...]) -> sa.Table:
    return sa.Table(
        name,
        sa.MetaData(),
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.Double, nullable=False),
        sa.Column("updated_at", sa.Double, nullable=False),
        sa.Column("platform", sa.String(20), nullable=False, server_default="facebook"),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("sender_id", sa.String(64)),
        sa.Column("sender_name", sa.String(255)),
        sa.Column("post_id", sa.String(128)),
        sa.Column("thread_id", sa.String(128)),
        sa.Column("text", sa.Text),
        sa.Column("action", sa.String(20)),
        sa.Column("reply", sa.Text),
        sa.Column("reason", sa.Text),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("error", sa.Text),
        sa.Column("handled_by", sa.String(100)),
        sa.Column("draft", sa.Text),
        sa.Column("topic", sa.String(40)),
        sa.Column("confidence", sa.String(10)),
        sa.Column("emotion", sa.String(20)),
        sa.Column("send_at", send_at_type),
        sa.Column("follow_up", sa.Boolean),
        sa.UniqueConstraint(*unique_columns, name="uq_events_platform_external"
                            if len(unique_columns) > 1 else "uq_events_external_id"),
        sqlite_autoincrement=True,
    )


def _recreate_events(send_at_type, unique_columns: tuple[str, ...]) -> None:
    bind = op.get_bind()
    new = _events_table("events_new_0012", send_at_type, unique_columns)
    new.create(bind)
    cols = ", ".join(_COLUMNS)
    bind.execute(sa.text(f"INSERT INTO events_new_0012 ({cols}) SELECT {cols} FROM events"))
    op.drop_table("events")  # also drops its indexes; recreated below
    op.rename_table("events_new_0012", "events")
    op.create_index("idx_events_created", "events", ["created_at"])
    op.create_index("idx_events_status", "events", ["status"])
    op.create_index("idx_events_sender", "events", ["sender_id"])
    op.create_index("idx_events_platform", "events", ["platform"])
    if bind.dialect.name == "postgresql":
        # The copied ids did not advance the new serial sequence.
        bind.execute(sa.text(
            "SELECT setval(pg_get_serial_sequence('events', 'id'), "
            "COALESCE((SELECT MAX(id) FROM events), 1), (SELECT MAX(id) FROM events) IS NOT NULL)"))


def _alter_paused_until(type_, existing_type) -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("contacts") as batch:
            batch.alter_column("paused_until", type_=type_, existing_type=existing_type)
    else:
        op.alter_column("contacts", "paused_until", type_=type_, existing_type=existing_type)


def upgrade() -> None:
    _recreate_events(sa.Double, ("platform", "external_id"))
    _alter_paused_until(sa.Double, sa.Float)


def downgrade() -> None:
    _alter_paused_until(sa.Float, sa.Double)
    _recreate_events(sa.Float, ("external_id",))
