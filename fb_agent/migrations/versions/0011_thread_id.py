"""events.thread_id: the Messenger thread a DM belongs to.

In 1:1 chats the recipient is the Page; in group threads it is the thread id.
Replies to a group must go to the thread, not to the sender's DM.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("thread_id", sa.String(128)))


def downgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.drop_column("thread_id")
