"""Memory 2.0: structured facts (kind, dates, confidence, lifecycle).

Extends `facts` so a remembered item can be a dated event ("20 tarikh exam"),
a promise or an open loop with a follow-up time, instead of undated prose
that stays "true" forever. Existing rows become kind=fact, status=active,
confidence=high — no data loss, and the old code paths keep working with the
new columns present (they simply ignore them).

event_date is an ISO date string (YYYY-MM-DD, owner's timezone); due_at is an
epoch. Strings/epochs behave identically on SQLite and PostgreSQL.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("facts", sa.Column("kind", sa.String(20), nullable=False, server_default="fact"))
    op.add_column("facts", sa.Column("event_date", sa.String(10)))
    op.add_column("facts", sa.Column("due_at", sa.Double))
    op.add_column("facts", sa.Column("confidence", sa.String(10), nullable=False, server_default="high"))
    op.add_column("facts", sa.Column("status", sa.String(20), nullable=False, server_default="active"))
    # Self-reference: the fact that replaced this one (a correction/reschedule).
    # SQLite cannot add a foreign key to an existing table in place, so use
    # batch mode there (table rebuild, rows preserved); PostgreSQL adds it
    # directly. batch_alter_table handles both, so use it unconditionally.
    with op.batch_alter_table("facts") as batch:
        batch.add_column(sa.Column(
            "superseded_by", sa.Integer, sa.ForeignKey("facts.id", ondelete="SET NULL", name="fk_facts_superseded_by")))
    op.create_index("idx_facts_contact_status", "facts", ["contact_id", "status"])
    op.create_index("idx_facts_due", "facts", ["status", "due_at"])


def downgrade() -> None:
    op.drop_index("idx_facts_due", table_name="facts")
    op.drop_index("idx_facts_contact_status", table_name="facts")
    with op.batch_alter_table("facts") as batch:
        batch.drop_column("superseded_by")
    op.drop_column("facts", "status")
    op.drop_column("facts", "confidence")
    op.drop_column("facts", "due_at")
    op.drop_column("facts", "event_date")
    op.drop_column("facts", "kind")
