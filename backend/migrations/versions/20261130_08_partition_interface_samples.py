"""Convert interface_samples to monthly range partitions (PostgreSQL only).

SQLite has no declarative partitioning, so this migration is a no-op there and
the development/test schema keeps a plain table. On PostgreSQL the table is
rebuilt with the partition key in the primary key, existing rows are copied
into per-month partitions, and a DEFAULT partition catches anything outside the
pre-created ranges.
"""

from datetime import date

from alembic import op
import sqlalchemy as sa

revision = "20261130_08"
down_revision = "20261130_07"
branch_labels = None
depends_on = None

PREFIX = "interface_samples_"


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _next_month(value: date) -> date:
    if value.month == 12:
        return date(value.year + 1, 1, 1)
    return date(value.year, value.month + 1, 1)


def _months(start: date, count: int) -> list[date]:
    months = [start]
    for _ in range(count):
        months.append(_next_month(months[-1]))
    return months


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("ALTER TABLE interface_samples RENAME TO interface_samples_legacy")
    # Constraint and index names are schema-global, so the legacy table has to
    # release them before the partitioned parent can claim them.
    op.execute(
        "ALTER TABLE interface_samples_legacy RENAME CONSTRAINT "
        "interface_samples_pkey TO interface_samples_legacy_pkey"
    )
    op.execute(
        "ALTER TABLE interface_samples_legacy RENAME CONSTRAINT "
        "uq_interface_samples_point TO uq_interface_samples_legacy_point"
    )
    op.execute(
        "ALTER TABLE interface_samples_legacy RENAME CONSTRAINT "
        "interface_samples_interface_id_fkey TO interface_samples_legacy_interface_fkey"
    )
    op.execute(
        "ALTER INDEX ix_interface_samples_interface_id RENAME TO ix_interface_samples_legacy_interface_id"
    )
    op.execute(
        "ALTER INDEX ix_interface_samples_collected_at RENAME TO ix_interface_samples_legacy_collected_at"
    )

    op.execute(
        """
        CREATE TABLE interface_samples (
            id VARCHAR(36) NOT NULL,
            interface_id VARCHAR(36) NOT NULL,
            collected_at TIMESTAMP WITH TIME ZONE NOT NULL,
            in_octets NUMERIC(20, 0) NOT NULL,
            out_octets NUMERIC(20, 0) NOT NULL,
            uptime_seconds INTEGER,
            in_mbps DOUBLE PRECISION,
            out_mbps DOUBLE PRECISION,
            quality VARCHAR(24) NOT NULL,
            CONSTRAINT interface_samples_pkey PRIMARY KEY (id, collected_at),
            CONSTRAINT uq_interface_samples_point UNIQUE (interface_id, collected_at),
            CONSTRAINT interface_samples_interface_id_fkey
                FOREIGN KEY (interface_id) REFERENCES network_interfaces (id) ON DELETE CASCADE
        ) PARTITION BY RANGE (collected_at)
        """
    )

    oldest = bind.execute(
        sa.text("SELECT min(collected_at) FROM interface_samples_legacy")
    ).scalar()
    start = _month_start(oldest.date()) if oldest else _month_start(date.today())
    months = _months(start, 14)
    for month in months:
        following = _next_month(month)
        op.execute(
            f"CREATE TABLE {PREFIX}{month:%Y_%m} PARTITION OF interface_samples "
            f"FOR VALUES FROM ('{month.isoformat()}') TO ('{following.isoformat()}')"
        )

    op.execute(
        "CREATE TABLE interface_samples_default PARTITION OF interface_samples DEFAULT"
    )

    op.execute("INSERT INTO interface_samples SELECT * FROM interface_samples_legacy")
    op.execute("DROP TABLE interface_samples_legacy")

    op.execute("CREATE INDEX ix_interface_samples_interface_id ON interface_samples (interface_id)")
    op.execute("CREATE INDEX ix_interface_samples_collected_at ON interface_samples (collected_at)")

    op.execute("GRANT SELECT, INSERT, DELETE ON interface_samples TO ad_nms_runtime")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("ALTER TABLE interface_samples RENAME TO interface_samples_partitioned")
    op.execute(
        "ALTER TABLE interface_samples_partitioned RENAME CONSTRAINT "
        "interface_samples_pkey TO interface_samples_partitioned_pkey"
    )
    op.execute(
        "ALTER TABLE interface_samples_partitioned RENAME CONSTRAINT "
        "uq_interface_samples_point TO uq_interface_samples_partitioned_point"
    )
    op.execute(
        "ALTER INDEX ix_interface_samples_interface_id RENAME TO ix_interface_samples_partitioned_interface_id"
    )
    op.execute(
        "ALTER INDEX ix_interface_samples_collected_at RENAME TO ix_interface_samples_partitioned_collected_at"
    )
    op.execute(
        """
        CREATE TABLE interface_samples (
            id VARCHAR(36) NOT NULL,
            interface_id VARCHAR(36) NOT NULL,
            collected_at TIMESTAMP WITH TIME ZONE NOT NULL,
            in_octets NUMERIC(20, 0) NOT NULL,
            out_octets NUMERIC(20, 0) NOT NULL,
            uptime_seconds INTEGER,
            in_mbps DOUBLE PRECISION,
            out_mbps DOUBLE PRECISION,
            quality VARCHAR(24) NOT NULL,
            CONSTRAINT interface_samples_pkey PRIMARY KEY (id),
            CONSTRAINT uq_interface_samples_point UNIQUE (interface_id, collected_at),
            CONSTRAINT interface_samples_interface_id_fkey
                FOREIGN KEY (interface_id) REFERENCES network_interfaces (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("INSERT INTO interface_samples SELECT * FROM interface_samples_partitioned")
    op.execute("DROP TABLE interface_samples_partitioned")
    op.execute("CREATE INDEX ix_interface_samples_interface_id ON interface_samples (interface_id)")
    op.execute("CREATE INDEX ix_interface_samples_collected_at ON interface_samples (collected_at)")
    op.execute("GRANT SELECT, INSERT, DELETE ON interface_samples TO ad_nms_runtime")
