"""Add audit delivery tracking for external forwarding."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_09"
down_revision = "20261130_08"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_deliveries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["event_id"], ["audit_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", name="uq_audit_deliveries_event"),
    )
    op.create_index("ix_audit_deliveries_event_id", "audit_deliveries", ["event_id"])
    op.create_index("ix_audit_deliveries_status", "audit_deliveries", ["status"])

    op.execute("GRANT SELECT, INSERT, UPDATE ON audit_deliveries TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_audit_deliveries_status", table_name="audit_deliveries")
    op.drop_index("ix_audit_deliveries_event_id", table_name="audit_deliveries")
    op.drop_table("audit_deliveries")
