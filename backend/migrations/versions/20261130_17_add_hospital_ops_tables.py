"""Add switch port MAC table, backup schedules/runs, and ticket tracking code."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_17"
down_revision = "20261130_16"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("it_tickets", sa.Column("tracking_code", sa.String(length=24), nullable=True))
    op.create_index("ix_it_tickets_tracking_code", "it_tickets", ["tracking_code"])

    op.create_table(
        "switch_port_entries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("device_name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("port_name", sa.String(length=64), nullable=False),
        sa.Column("admin_status", sa.String(length=16), nullable=False),
        sa.Column("oper_status", sa.String(length=16), nullable=False),
        sa.Column("vlan_id", sa.Integer(), nullable=True),
        sa.Column("speed_mbps", sa.Integer(), nullable=True),
        sa.Column("in_kbps", sa.Float(), nullable=True),
        sa.Column("out_kbps", sa.Float(), nullable=True),
        sa.Column("connected_mac", sa.String(length=32), nullable=True),
        sa.Column("connected_ip", sa.String(length=64), nullable=True),
        sa.Column("connected_hostname", sa.String(length=128), nullable=True),
        sa.Column("polled_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_switch_port_entries_device_id", "switch_port_entries", ["device_id"])
    op.create_index("ix_switch_port_entries_site", "switch_port_entries", ["site"])
    op.create_index("ix_switch_port_entries_mac", "switch_port_entries", ["connected_mac"])
    op.create_index("ix_switch_port_entries_ip", "switch_port_entries", ["connected_ip"])

    op.create_table(
        "backup_schedules",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("target_path", sa.String(length=255), nullable=False),
        sa.Column("schedule_cron", sa.String(length=64), nullable=False),
        sa.Column("include_db", sa.Boolean(), nullable=False),
        sa.Column("include_switch_configs", sa.Boolean(), nullable=False),
        sa.Column("send_digest", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=24), nullable=True),
        sa.Column("last_message", sa.String(length=255), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_backup_schedules_name"),
    )
    op.create_index("ix_backup_schedules_site", "backup_schedules", ["site"])

    op.create_table(
        "backup_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("schedule_id", sa.String(length=36), nullable=False),
        sa.Column("schedule_name", sa.String(length=128), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("target_path", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("bytes_written", sa.Integer(), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_backup_runs_schedule_id", "backup_runs", ["schedule_id"])
    op.create_index("ix_backup_runs_site", "backup_runs", ["site"])

    for table in ("switch_port_entries", "backup_schedules", "backup_runs"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO ad_nms_runtime")


def downgrade() -> None:
    for table in ("backup_runs", "backup_schedules", "switch_port_entries"):
        op.drop_table(table)
    op.drop_index("ix_it_tickets_tracking_code", table_name="it_tickets")
    op.drop_column("it_tickets", "tracking_code")
