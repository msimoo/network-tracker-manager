"""Add IT tickets, asset records, firewall blocks, switch config backups, and cert monitors."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_16"
down_revision = "20261130_15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "it_tickets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("department", sa.String(length=64), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("requester_name", sa.String(length=128), nullable=False),
        sa.Column("assigned_to", sa.String(length=128), nullable=True),
        sa.Column("endpoint_id", sa.String(length=36), nullable=True),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_it_tickets_status", "it_tickets", ["status"])
    op.create_index("ix_it_tickets_site", "it_tickets", ["site"])

    op.create_table(
        "asset_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("asset_tag", sa.String(length=64), nullable=False),
        sa.Column("device_type", sa.String(length=24), nullable=False),
        sa.Column("hostname", sa.String(length=128), nullable=False),
        sa.Column("serial_number", sa.String(length=128), nullable=True),
        sa.Column("room_location", sa.String(length=128), nullable=True),
        sa.Column("department", sa.String(length=64), nullable=False),
        sa.Column("assigned_user", sa.String(length=128), nullable=True),
        sa.Column("warranty_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_tag", name="uq_asset_records_asset_tag"),
    )
    op.create_index("ix_asset_records_site", "asset_records", ["site"])

    op.create_table(
        "firewall_blocks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=False),
        sa.Column("mac_address", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("gateway_host", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("blocked_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("unblocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_firewall_blocks_site", "firewall_blocks", ["site"])
    op.create_index("ix_firewall_blocks_active", "firewall_blocks", ["active"])

    op.create_table(
        "switch_config_backups",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("device_name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("config_text", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("captured_by", sa.String(length=255), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_switch_config_backups_device_id", "switch_config_backups", ["device_id"])
    op.create_index("ix_switch_config_backups_site", "switch_config_backups", ["site"])

    op.create_table(
        "cert_monitors",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=True),
        sa.Column("issuer", sa.String(length=255), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("days_remaining", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cert_monitors_site", "cert_monitors", ["site"])

    for table in (
        "it_tickets",
        "asset_records",
        "firewall_blocks",
        "switch_config_backups",
        "cert_monitors",
    ):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO ad_nms_runtime")


def downgrade() -> None:
    for table in (
        "cert_monitors",
        "switch_config_backups",
        "firewall_blocks",
        "asset_records",
        "it_tickets",
    ):
        op.drop_table(table)
