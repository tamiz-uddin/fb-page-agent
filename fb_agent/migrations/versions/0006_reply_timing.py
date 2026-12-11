"""Natural reply timing: replies wait until send_at instead of going out at once.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("send_at", sa.Float))
        batch.add_column(sa.Column("follow_up", sa.Boolean))


def downgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.drop_column("follow_up")
        batch.drop_column("send_at")
