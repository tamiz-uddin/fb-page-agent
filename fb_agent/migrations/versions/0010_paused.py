"""Per-person agent pause: contacts.paused_until (epoch seconds, null = not paused).

While paused, the owner handles that person manually: new messages from them
become drafts for the owner instead of being answered by the agent.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("contacts") as batch:
        batch.add_column(sa.Column("paused_until", sa.Float))


def downgrade() -> None:
    with op.batch_alter_table("contacts") as batch:
        batch.drop_column("paused_until")
