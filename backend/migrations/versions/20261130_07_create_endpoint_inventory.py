"""Add endpoint inventory tables."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_07"
down_revision = "20261130_06"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "endpoints",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("os_name", sa.String(length=255), nullable=True),
        sa.Column("os_version", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_endpoints_hostname", "endpoints", ["hostname"])
    op.create_index("ix_endpoints_site", "endpoints", ["site"])

    op.create_table(
        "inventory_snapshots",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("endpoint_id", sa.String(length=36), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_host", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("os_name", sa.String(length=255), nullable=True),
        sa.Column("os_version", sa.String(length=64), nullable=True),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["endpoint_id"], ["endpoints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inventory_snapshots_endpoint_id", "inventory_snapshots", ["endpoint_id"])
    op.create_index("ix_inventory_snapshots_collected_at", "inventory_snapshots", ["collected_at"])

    op.create_table(
        "inventory_software",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=True),
        sa.Column("publisher", sa.String(length=255), nullable=True),
        sa.Column("registry_view", sa.String(length=8), nullable=False),
        sa.ForeignKeyConstraint(["snapshot_id"], ["inventory_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inventory_software_snapshot_id", "inventory_software", ["snapshot_id"])
    op.create_index("ix_inventory_software_name", "inventory_software", ["name"])

    op.execute("GRANT SELECT, INSERT, UPDATE ON endpoints TO ad_nms_runtime")
    op.execute("GRANT SELECT, INSERT ON inventory_snapshots TO ad_nms_runtime")
    op.execute("GRANT SELECT, INSERT ON inventory_software TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_inventory_software_name", table_name="inventory_software")
    op.drop_index("ix_inventory_software_snapshot_id", table_name="inventory_software")
    op.drop_table("inventory_software")
    op.drop_index("ix_inventory_snapshots_collected_at", table_name="inventory_snapshots")
    op.drop_index("ix_inventory_snapshots_endpoint_id", table_name="inventory_snapshots")
    op.drop_table("inventory_snapshots")
    op.drop_index("ix_endpoints_site", table_name="endpoints")
    op.drop_index("ix_endpoints_hostname", table_name="endpoints")
    op.drop_table("endpoints")
