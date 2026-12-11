"""Initial schema: events and settings.

Databases created before migrations existed already have these tables; they
are left as they are and simply marked as being at this revision.

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "events" not in existing:
        op.create_table(
            "events",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("created_at", sa.Double, nullable=False),
            sa.Column("updated_at", sa.Double, nullable=False),
            sa.Column("channel", sa.String(20), nullable=False),
            sa.Column("external_id", sa.String(255), nullable=False, unique=True),
            sa.Column("sender_id", sa.String(64)),
            sa.Column("sender_name", sa.String(255)),
            sa.Column("post_id", sa.String(128)),
            sa.Column("text", sa.Text),
            sa.Column("action", sa.String(20)),
            sa.Column("reply", sa.Text),
            sa.Column("reason", sa.Text),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("latency_ms", sa.Integer),
            sa.Column("error", sa.Text),
            sa.Column("handled_by", sa.String(100)),
            sqlite_autoincrement=True,
        )
        op.create_index("idx_events_created", "events", ["created_at"])
        op.create_index("idx_events_status", "events", ["status"])
        op.create_index("idx_events_sender", "events", ["sender_id"])
    if "settings" not in existing:
        op.create_table(
            "settings",
            sa.Column("key", sa.String(100), primary_key=True),
            sa.Column("value", sa.Text, nullable=False),
        )


def downgrade() -> None:
    op.drop_table("settings")
    op.drop_index("idx_events_sender", "events")
    op.drop_index("idx_events_status", "events")
    op.drop_index("idx_events_created", "events")
    op.drop_table("events")
