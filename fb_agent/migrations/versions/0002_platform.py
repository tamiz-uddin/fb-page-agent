"""Platform column and neutral channel names, for more than one social network.

events.platform: facebook | instagram | ...
events.channel:  "messenger" becomes "dm" (direct message on any platform)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("platform", sa.String(20), nullable=False, server_default="facebook"))
        batch.create_index("idx_events_platform", ["platform"])
    op.execute("UPDATE events SET channel = 'dm' WHERE channel = 'messenger'")


def downgrade() -> None:
    op.execute("UPDATE events SET channel = 'messenger' WHERE channel = 'dm'")
    with op.batch_alter_table("events") as batch:
        batch.drop_index("idx_events_platform")
        batch.drop_column("platform")
