"""Media understanding columns on events.

media_kind/media_text/media_status record what a voice note or image
contained (transcript or description text only — media bytes are never
stored), so the dashboard can show what the agent heard/saw and the
retention purge covers it like any other message text.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("media_kind", sa.String(20)))
    op.add_column("events", sa.Column("media_text", sa.Text))
    op.add_column("events", sa.Column("media_status", sa.String(10),
                                      nullable=False, server_default="none"))


def downgrade() -> None:
    op.drop_column("events", "media_status")
    op.drop_column("events", "media_text")
    op.drop_column("events", "media_kind")
