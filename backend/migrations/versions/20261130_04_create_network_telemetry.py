"""Add network device, interface, and counter sample tables."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_04"
down_revision = "20261130_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "network_devices",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("management_address", sa.String(length=255), nullable=False),
        sa.Column("vendor", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("last_polled_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_network_devices_site", "network_devices", ["site"])

    op.create_table(
        "network_interfaces",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("if_index", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("admin_status", sa.String(length=16), nullable=False),
        sa.Column("oper_status", sa.String(length=16), nullable=False),
        sa.Column("speed_mbps", sa.Integer(), nullable=True),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["network_devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "if_index", name="uq_network_interfaces_device_index"),
    )
    op.create_index("ix_network_interfaces_device_id", "network_interfaces", ["device_id"])

    op.create_table(
        "interface_samples",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("interface_id", sa.String(length=36), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("in_octets", sa.Numeric(precision=20, scale=0), nullable=False),
        sa.Column("out_octets", sa.Numeric(precision=20, scale=0), nullable=False),
        sa.Column("uptime_seconds", sa.Integer(), nullable=True),
        sa.Column("in_mbps", sa.Float(), nullable=True),
        sa.Column("out_mbps", sa.Float(), nullable=True),
        sa.Column("quality", sa.String(length=24), nullable=False),
        sa.ForeignKeyConstraint(["interface_id"], ["network_interfaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("interface_id", "collected_at", name="uq_interface_samples_point"),
    )
    op.create_index("ix_interface_samples_interface_id", "interface_samples", ["interface_id"])
    op.create_index("ix_interface_samples_collected_at", "interface_samples", ["collected_at"])

    op.execute("GRANT SELECT, INSERT, UPDATE ON network_devices TO ad_nms_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE ON network_interfaces TO ad_nms_runtime")
    op.execute("GRANT SELECT, INSERT, DELETE ON interface_samples TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_interface_samples_collected_at", table_name="interface_samples")
    op.drop_index("ix_interface_samples_interface_id", table_name="interface_samples")
    op.drop_table("interface_samples")
    op.drop_index("ix_network_interfaces_device_id", table_name="network_interfaces")
    op.drop_table("network_interfaces")
    op.drop_index("ix_network_devices_site", table_name="network_devices")
    op.drop_table("network_devices")
