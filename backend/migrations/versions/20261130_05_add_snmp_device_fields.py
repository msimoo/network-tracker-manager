"""Add SNMP collection metadata to network devices."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_05"
down_revision = "20261130_04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "network_devices",
        sa.Column("snmp_port", sa.Integer(), nullable=False, server_default="161"),
    )
    op.add_column(
        "network_devices",
        sa.Column("collector", sa.String(length=16), nullable=False, server_default="snmp"),
    )
    op.add_column("network_devices", sa.Column("status_detail", sa.String(length=255), nullable=True))
    op.alter_column("network_devices", "snmp_port", server_default=None)
    op.alter_column("network_devices", "collector", server_default=None)


def downgrade() -> None:
    op.drop_column("network_devices", "status_detail")
    op.drop_column("network_devices", "collector")
    op.drop_column("network_devices", "snmp_port")
