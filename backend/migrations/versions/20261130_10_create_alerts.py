"""Add alert rules and alert episodes.

An alert episode is unique per (fingerprint, open state) rather than per
fingerprint: resolving one and hitting the condition again later must produce a
new episode with its own timeline. PostgreSQL enforces that with a partial
unique index; SQLite, which only runs the test suite, relies on the evaluator's
read-then-write inside one transaction.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261130_10"
down_revision = "20261130_09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alert_rules",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=16), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("fingerprint", sa.String(length=200), nullable=False),
        sa.Column("rule_key", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("subject_type", sa.String(length=32), nullable=False),
        sa.Column("subject_id", sa.String(length=64), nullable=False),
        sa.Column("subject_label", sa.String(length=255), nullable=False),
        sa.Column("site", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("detail", sa.String(length=512), nullable=True),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_by", sa.String(length=255), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.String(length=255), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_alerts_fingerprint", "alerts", ["fingerprint"])
    op.create_index("ix_alerts_rule_key", "alerts", ["rule_key"])
    op.create_index("ix_alerts_state", "alerts", ["state"])
    op.create_index("ix_alerts_subject_id", "alerts", ["subject_id"])
    op.create_index("ix_alerts_site", "alerts", ["site"])
    op.create_index("ix_alerts_last_seen", "alerts", ["last_seen"])

    if op.get_bind().dialect.name == "postgresql":
        # One open episode per condition and subject; history is unlimited.
        op.execute(
            "CREATE UNIQUE INDEX uq_alerts_active_fingerprint "
            "ON alerts (fingerprint) WHERE state <> 'resolved'"
        )

    op.execute("GRANT SELECT, INSERT, UPDATE ON alert_rules TO ad_nms_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE ON alerts TO ad_nms_runtime")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS uq_alerts_active_fingerprint")
    for name in (
        "ix_alerts_last_seen",
        "ix_alerts_site",
        "ix_alerts_subject_id",
        "ix_alerts_state",
        "ix_alerts_rule_key",
        "ix_alerts_fingerprint",
    ):
        op.drop_index(name, table_name="alerts")
    op.drop_table("alerts")
    op.drop_table("alert_rules")
