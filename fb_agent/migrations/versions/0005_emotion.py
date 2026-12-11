"""The person's main emotion in each message, as read by the agent.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("emotion", sa.String(20)))


def downgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.drop_column("emotion")
