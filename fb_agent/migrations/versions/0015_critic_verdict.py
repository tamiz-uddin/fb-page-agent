"""Self-check critic verdict on events (roadmap Phase 3, steps 3.2-3.3).

Adds two nullable columns to `events`:
- critic_verdict: ok | revised | escalate (null = critic did not run:
  flag off, out of scope, or the reply was not going to auto-send)
- critic_flags: JSON list of deterministic flag codes (repeat_question,
  register_mismatch, commitment, ...)

Verdicts and flag codes only — no message content is stored here; a
revised reply's original draft stays in the existing `draft` column.
Existing rows default to null, so old code paths keep working with the
new columns present (they simply ignore them).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("critic_verdict", sa.String(20)))
    op.add_column("events", sa.Column("critic_flags", sa.Text))


def downgrade() -> None:
    op.drop_column("events", "critic_flags")
    op.drop_column("events", "critic_verdict")
