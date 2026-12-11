"""Imported examples of the owner's own replies, for voice learning.

The owner can paste past chats (e.g. exported from Messenger) so the agent
learns their style from day one instead of waiting for enough live replies.
Kept separate from `events`: examples are training data, not activity, so
they never appear in stats and are not touched by the retention purge.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "voice_examples",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("platform", sa.String(20), nullable=False, server_default="facebook"),
        sa.Column("channel", sa.String(20), nullable=False, server_default="dm"),
        sa.Column("incoming", sa.Text, nullable=False),  # what the other person wrote
        sa.Column("reply", sa.Text, nullable=False),     # what the owner replied
        sa.Column("draft", sa.Text),                      # the agent's draft the owner replaced, if any
        sa.Column("created_at", sa.Double, nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_voice_examples_created", "voice_examples", ["created_at"])


def downgrade() -> None:
    op.drop_index("idx_voice_examples_created", "voice_examples")
    op.drop_table("voice_examples")
