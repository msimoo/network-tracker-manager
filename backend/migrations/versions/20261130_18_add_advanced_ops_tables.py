"""Add advanced ops tables: patches, SSH hosts, NetFlow, EDR, Wi-Fi APs, Cloud sync, and Workflows."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_18"
down_revision = "20261130_17"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patch_advisories",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("kb_id", sa.String(length=32), nullable=False),
        sa.Column("cve_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("target_site", sa.String(length=64), nullable=False),
        sa.Column("affected_count", sa.Integer(), nullable=False),
        sa.Column("approved_by", sa.String(length=255), nullable=True),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_patch_advisories_site", "patch_advisories", ["target_site"])

    op.create_table(
        "ssh_hosts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("hostname", sa.String(length=128), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("os_family", sa.String(length=24), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("package_count", sa.Integer(), nullable=False),
        sa.Column("last_command_output", sa.Text(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("hostname", name="uq_ssh_hosts_hostname"),
    )
    op.create_index("ix_ssh_hosts_site", "ssh_hosts", ["site"])

    op.create_table(
        "netflow_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("src_ip", sa.String(length=64), nullable=False),
        sa.Column("dst_ip", sa.String(length=64), nullable=False),
        sa.Column("src_hostname", sa.String(length=128), nullable=True),
        sa.Column("application", sa.String(length=64), nullable=False),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("mb_transferred", sa.Float(), nullable=False),
        sa.Column("bandwidth_mbps", sa.Float(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_netflow_records_site", "netflow_records", ["site"])

    op.create_table(
        "edr_incidents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=48), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("endpoint_id", sa.String(length=36), nullable=True),
        sa.Column("hostname", sa.String(length=128), nullable=False),
        sa.Column("threat_name", sa.String(length=160), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("auto_isolated", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_edr_incidents_site", "edr_incidents", ["site"])

    op.create_table(
        "wifi_access_points",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=False),
        sa.Column("zone", sa.String(length=64), nullable=False),
        sa.Column("floor", sa.String(length=32), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("connected_clients", sa.Integer(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=False),
        sa.Column("interference_pct", sa.Integer(), nullable=False),
        sa.Column("signal_dbm", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_wifi_access_points_name"),
    )
    op.create_index("ix_wifi_access_points_site", "wifi_access_points", ["site"])

    op.create_table(
        "cloud_sync_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("synced_users", sa.Integer(), nullable=False),
        sa.Column("compliant_devices", sa.Integer(), nullable=False),
        sa.Column("noncompliant_devices", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cloud_sync_records_site", "cloud_sync_records", ["site"])

    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workflow_type", sa.String(length=24), nullable=False),
        sa.Column("employee_name", sa.String(length=128), nullable=False),
        sa.Column("sam_account_name", sa.String(length=64), nullable=False),
        sa.Column("department", sa.String(length=64), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("steps_summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("executed_by", sa.String(length=255), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_workflow_runs_site", "workflow_runs", ["site"])

    for table in (
        "patch_advisories",
        "ssh_hosts",
        "netflow_records",
        "edr_incidents",
        "wifi_access_points",
        "cloud_sync_records",
        "workflow_runs",
    ):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO ad_nms_runtime")


def downgrade() -> None:
    for table in (
        "workflow_runs",
        "cloud_sync_records",
        "wifi_access_points",
        "edr_incidents",
        "netflow_records",
        "ssh_hosts",
        "patch_advisories",
    ):
        op.drop_table(table)
