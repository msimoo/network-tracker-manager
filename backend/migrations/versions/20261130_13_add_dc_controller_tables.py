"""Add tables for scheduled maintenance, port bounce approvals, probes, DNS, and DHCP."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_13"
down_revision = "20261130_12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "endpoints",
        sa.Column("quarantined", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("endpoints", sa.Column("pending_reboot", sa.Boolean(), nullable=True))

    op.create_table(
        "maintenance_windows",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("endpoint_ids", sa.JSON(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("warning_message", sa.String(length=240), nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_maintenance_windows_site", "maintenance_windows", ["site"])
    op.create_index("ix_maintenance_windows_scheduled_for", "maintenance_windows", ["scheduled_for"])
    op.create_index("ix_maintenance_windows_state", "maintenance_windows", ["state"])

    op.create_table(
        "port_bounce_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("interface_id", sa.String(length=36), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("approved_by", sa.String(length=255), nullable=True),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["device_id"], ["network_devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["interface_id"], ["network_interfaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_port_bounce_requests_device_id", "port_bounce_requests", ["device_id"])
    op.create_index("ix_port_bounce_requests_interface_id", "port_bounce_requests", ["interface_id"])
    op.create_index("ix_port_bounce_requests_site", "port_bounce_requests", ["site"])
    op.create_index("ix_port_bounce_requests_state", "port_bounce_requests", ["state"])

    op.create_table(
        "latency_probes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("probe_type", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("probed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_latency_probes_probe_type", "latency_probes", ["probe_type"])
    op.create_index("ix_latency_probes_site", "latency_probes", ["site"])
    op.create_index("ix_latency_probes_probed_at", "latency_probes", ["probed_at"])

    op.create_table(
        "dns_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("zone", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("record_type", sa.String(length=16), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False),
        sa.Column("ttl", sa.Integer(), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("updated_by", sa.String(length=255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dns_records_zone", "dns_records", ["zone"])
    op.create_index("ix_dns_records_name", "dns_records", ["name"])
    op.create_index("ix_dns_records_site", "dns_records", ["site"])

    op.create_table(
        "dhcp_leases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("scope_name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=False),
        sa.Column("mac_address", sa.String(length=32), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=True),
        sa.Column("reserved", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ip_address", name="uq_dhcp_leases_ip_address"),
    )
    op.create_index("ix_dhcp_leases_site", "dhcp_leases", ["site"])
    op.create_index("ix_dhcp_leases_ip_address", "dhcp_leases", ["ip_address"])
    op.create_index("ix_dhcp_leases_mac_address", "dhcp_leases", ["mac_address"])

    for table in (
        "maintenance_windows",
        "port_bounce_requests",
        "latency_probes",
        "dns_records",
        "dhcp_leases",
    ):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO ad_nms_runtime")


def downgrade() -> None:
    for table in (
        "dhcp_leases",
        "dns_records",
        "latency_probes",
        "port_bounce_requests",
        "maintenance_windows",
    ):
        op.drop_table(table)
    op.drop_column("endpoints", "pending_reboot")
    op.drop_column("endpoints", "quarantined")
