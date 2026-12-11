"""Each person's relationship to the owner: partner, family, friend, colleague, other.

The owner marks it on the People page; the agent reads it in about_this_person
so replies match the relationship (tone, register, boundaries). Empty = not set.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("contacts") as batch:
        batch.add_column(sa.Column("relationship", sa.String(20), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("contacts") as batch:
        batch.drop_column("relationship")
