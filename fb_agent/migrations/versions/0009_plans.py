"""Plans: the owner states a goal, the LLM drafts ordered steps, the owner runs each one.

plans       one goal with its status (active | done | cancelled)
plan_steps  one concrete step: reply/hide/resolve on an event, or a draft post.
            The owner approves, edits or skips every step — nothing runs unattended.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plans",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.Double, nullable=False),
        sa.Column("updated_at", sa.Double, nullable=False),
        sa.Column("goal", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),  # active | done | cancelled
        sa.Column("created_by", sa.String(100)),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_plans_created", "plans", ["created_at"])

    op.create_table(
        "plan_steps",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idx", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),    # reply | hide | resolve | post
        sa.Column("event_id", sa.Integer),
        sa.Column("text", sa.Text),
        sa.Column("reason", sa.Text),
        sa.Column("status", sa.String(20), nullable=False),    # pending | running | done | skipped | failed
        sa.Column("error", sa.Text),
        sa.Column("result", sa.Text),
        sa.Column("created_at", sa.Double, nullable=False),
        sa.Column("updated_at", sa.Double, nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_plan_steps_plan", "plan_steps", ["plan_id"])


def downgrade() -> None:
    op.drop_index("idx_plan_steps_plan", "plan_steps")
    op.drop_table("plan_steps")
    op.drop_index("idx_plans_created", "plans")
    op.drop_table("plans")
