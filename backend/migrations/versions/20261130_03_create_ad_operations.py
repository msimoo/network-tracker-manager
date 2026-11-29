"""Add durable operation records for scoped directory writes."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_03"
down_revision = "20261130_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ad_operations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("request_key", sa.String(length=64), nullable=False),
        sa.Column("actor_subject", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("target_dn", sa.String(length=512), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("detail_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ad_operations_request_key", "ad_operations", ["request_key"], unique=True)
    op.create_index("ix_ad_operations_actor_subject", "ad_operations", ["actor_subject"])
    op.execute("GRANT SELECT, INSERT, UPDATE ON ad_operations TO ad_nms_runtime")
    op.execute("REVOKE DELETE ON ad_operations FROM ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_ad_operations_actor_subject", table_name="ad_operations")
    op.drop_index("ix_ad_operations_request_key", table_name="ad_operations")
    op.drop_table("ad_operations")
