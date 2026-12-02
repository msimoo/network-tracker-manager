"""Add notification_channels table for Telegram, Teams, Webhook, and Email alerts."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_15"
down_revision = "20261130_14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("channel_type", sa.String(length=24), nullable=False),
        sa.Column("target", sa.String(length=512), nullable=False),
        sa.Column("min_severity", sa.String(length=16), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_notification_channels_name"),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON notification_channels TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_table("notification_channels")
