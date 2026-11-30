"""Add change plans and per-target plan results."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_06"
down_revision = "20261130_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "change_plans",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("requested_by_role", sa.String(length=32), nullable=False),
        sa.Column("approved_by", sa.String(length=255), nullable=True),
        sa.Column("scope_snapshot", sa.JSON(), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("accepted", sa.JSON(), nullable=False),
        sa.Column("excluded", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_change_plans_state", "change_plans", ["state"])
    op.create_index("ix_change_plans_requested_by", "change_plans", ["requested_by"])

    op.create_table(
        "plan_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("plan_id", sa.String(length=36), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("target_name", sa.String(length=255), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("detail_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["change_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_results_plan_id", "plan_results", ["plan_id"])

    op.execute("GRANT SELECT, INSERT, UPDATE ON change_plans TO ad_nms_runtime")
    op.execute("GRANT SELECT, INSERT ON plan_results TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_index("ix_plan_results_plan_id", table_name="plan_results")
    op.drop_table("plan_results")
    op.drop_index("ix_change_plans_requested_by", table_name="change_plans")
    op.drop_index("ix_change_plans_state", table_name="change_plans")
    op.drop_table("change_plans")
