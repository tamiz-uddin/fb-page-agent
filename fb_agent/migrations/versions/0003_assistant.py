"""Personal-assistant data: edits, topics, people, facts and Page posts.

events.draft       the agent's own suggestion when a person sent different text (voice learning)
events.topic       short category chosen by the agent (trust levels, insights)
events.confidence  high | medium | low
contacts, facts    what the assistant remembers about each person
posts              content studio: drafts, approvals and scheduled Page posts

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("draft", sa.Text))
        batch.add_column(sa.Column("topic", sa.String(40)))
        batch.add_column(sa.Column("confidence", sa.String(10)))

    op.create_table(
        "contacts",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("sender_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255)),
        sa.Column("first_seen", sa.Double, nullable=False),
        sa.Column("last_seen", sa.Double, nullable=False),
        sa.Column("message_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tags", sa.Text, nullable=False, server_default=""),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("summary", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.Double, nullable=False),
        sa.UniqueConstraint("platform", "sender_id", name="uq_contacts_sender"),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_contacts_last_seen", "contacts", ["last_seen"])

    op.create_table(
        "facts",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("contact_id", sa.Integer, sa.ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("source_event_id", sa.Integer),
        sa.Column("created_at", sa.Double, nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_facts_contact", "facts", ["contact_id"])

    op.create_table(
        "posts",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.Double, nullable=False),
        sa.Column("updated_at", sa.Double, nullable=False),
        sa.Column("brief", sa.Text, nullable=False, server_default=""),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("link", sa.Text),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("scheduled_at", sa.Double),
        sa.Column("published_at", sa.Double),
        sa.Column("fb_post_id", sa.String(128)),
        sa.Column("error", sa.Text),
        sa.Column("created_by", sa.String(100)),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_posts_status", "posts", ["status"])


def downgrade() -> None:
    op.drop_table("posts")
    op.drop_table("facts")
    op.drop_table("contacts")
    with op.batch_alter_table("events") as batch:
        batch.drop_column("confidence")
        batch.drop_column("topic")
        batch.drop_column("draft")
