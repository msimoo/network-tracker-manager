"""Add GPO, runbook, JIT admin grant, software blacklist, USB whitelist, and hardware summary."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_14"
down_revision = "20261130_13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("endpoints", sa.Column("hardware_summary", sa.JSON(), nullable=True))

    op.create_table(
        "gpo_policies",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_gpo_policies_name"),
    )

    op.create_table(
        "gpo_links",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("gpo_id", sa.String(length=36), nullable=False),
        sa.Column("ou_id", sa.String(length=64), nullable=False),
        sa.Column("ou_name", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("enforced", sa.Boolean(), nullable=False),
        sa.Column("link_order", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["gpo_id"], ["gpo_policies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("gpo_id", "ou_id", name="uq_gpo_links_gpo_ou"),
    )
    op.create_index("ix_gpo_links_gpo_id", "gpo_links", ["gpo_id"])
    op.create_index("ix_gpo_links_ou_id", "gpo_links", ["ou_id"])

    op.create_table(
        "runbooks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("script_body", sa.Text(), nullable=False),
        sa.Column("requires_power", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_runbooks_name"),
    )

    op.create_table(
        "jit_admin_grants",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("endpoint_id", sa.String(length=36), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=False),
        sa.Column("account", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("granted_by", sa.String(length=255), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["endpoint_id"], ["endpoints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_jit_admin_grants_endpoint_id", "jit_admin_grants", ["endpoint_id"])
    op.create_index("ix_jit_admin_grants_site", "jit_admin_grants", ["site"])
    op.create_index("ix_jit_admin_grants_state", "jit_admin_grants", ["state"])
    op.create_index("ix_jit_admin_grants_expires_at", "jit_admin_grants", ["expires_at"])

    op.create_table(
        "software_blacklist",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pattern", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pattern", name="uq_software_blacklist_pattern"),
    )

    op.create_table(
        "usb_whitelist",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", name="uq_usb_whitelist_device_id"),
    )

    for table in (
        "gpo_policies",
        "gpo_links",
        "runbooks",
        "jit_admin_grants",
        "software_blacklist",
        "usb_whitelist",
    ):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO ad_nms_runtime")


def downgrade() -> None:
    for table in (
        "usb_whitelist",
        "software_blacklist",
        "jit_admin_grants",
        "runbooks",
        "gpo_links",
        "gpo_policies",
    ):
        op.drop_table(table)
    op.drop_column("endpoints", "hardware_summary")
