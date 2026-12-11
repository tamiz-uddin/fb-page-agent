"""When each person's public profile was last fetched from the platform.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("contacts") as batch:
        batch.add_column(sa.Column("profile_checked_at", sa.Double))


def downgrade() -> None:
    with op.batch_alter_table("contacts") as batch:
        batch.drop_column("profile_checked_at")
