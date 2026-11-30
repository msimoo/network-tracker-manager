"""Add encrypted SNMP credential profiles and link devices to them.

A device with no profile keeps using the server-wide collector credentials, so
this migration changes nothing for an existing installation.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261130_11"
down_revision = "20261130_10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "snmp_credentials",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("auth_protocol", sa.String(length=16), nullable=False),
        sa.Column("priv_protocol", sa.String(length=16), nullable=False),
        sa.Column("secret_token", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_snmp_credentials_name"),
    )

    op.add_column(
        "network_devices",
        sa.Column("credential_id", sa.String(length=36), nullable=True),
    )
    op.create_foreign_key(
        "fk_network_devices_credential",
        "network_devices",
        "snmp_credentials",
        ["credential_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_network_devices_credential_id", "network_devices", ["credential_id"]
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON snmp_credentials TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_network_devices_credential_id", table_name="network_devices")
    op.drop_constraint("fk_network_devices_credential", "network_devices", type_="foreignkey")
    op.drop_column("network_devices", "credential_id")
    op.drop_table("snmp_credentials")
