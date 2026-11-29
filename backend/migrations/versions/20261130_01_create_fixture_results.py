"""Create fixture results table."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fixture_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("payload", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON fixture_results TO ad_nms_runtime")


def downgrade() -> None:
    op.drop_table("fixture_results")

