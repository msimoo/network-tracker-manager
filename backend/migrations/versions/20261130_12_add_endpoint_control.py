"""Add fleet control fields on endpoints and the endpoint_actions ledger.

Enables Wake-on-LAN (MAC address), AD computer linking, online/session
telemetry, and durable audit/history of remote PC control actions.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261130_12"
down_revision = "20261130_11"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("endpoints", sa.Column("ip_address", sa.String(length=64), nullable=True))
    op.add_column("endpoints", sa.Column("mac_address", sa.String(length=32), nullable=True))
    op.add_column("endpoints", sa.Column("ad_object_id", sa.String(length=64), nullable=True))
    op.add_column("endpoints", sa.Column("online", sa.Boolean(), nullable=True))
    op.add_column("endpoints", sa.Column("last_probe_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("endpoints", sa.Column("logged_in_user", sa.String(length=255), nullable=True))
    op.add_column("endpoints", sa.Column("uptime_seconds", sa.Integer(), nullable=True))
    op.create_index("ix_endpoints_ad_object_id", "endpoints", ["ad_object_id"])

    op.create_table(
        "endpoint_actions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("endpoint_id", sa.String(length=36), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("actor_subject", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("detail_code", sa.String(length=64), nullable=True),
        sa.Column("output", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["endpoint_id"], ["endpoints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_endpoint_actions_endpoint_id", "endpoint_actions", ["endpoint_id"])
    op.create_index("ix_endpoint_actions_batch_id", "endpoint_actions", ["batch_id"])
    op.create_index("ix_endpoint_actions_actor_subject", "endpoint_actions", ["actor_subject"])
    op.create_index("ix_endpoint_actions_created_at", "endpoint_actions", ["created_at"])

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON endpoint_actions TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_endpoint_actions_created_at", table_name="endpoint_actions")
    op.drop_index("ix_endpoint_actions_actor_subject", table_name="endpoint_actions")
    op.drop_index("ix_endpoint_actions_batch_id", table_name="endpoint_actions")
    op.drop_index("ix_endpoint_actions_endpoint_id", table_name="endpoint_actions")
    op.drop_table("endpoint_actions")

    op.drop_index("ix_endpoints_ad_object_id", table_name="endpoints")
    op.drop_column("endpoints", "uptime_seconds")
    op.drop_column("endpoints", "logged_in_user")
    op.drop_column("endpoints", "last_probe_at")
    op.drop_column("endpoints", "online")
    op.drop_column("endpoints", "ad_object_id")
    op.drop_column("endpoints", "mac_address")
    op.drop_column("endpoints", "ip_address")
