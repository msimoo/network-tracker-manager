"""Retention and partition maintenance for interface samples.

Samples arrive every minute per port, so the table grows by roughly 700k rows a
day at pilot scale. On PostgreSQL the table is range-partitioned by month, which
turns retention into a partition drop; SQLite keeps a plain table and falls back
to batched deletes. Both paths keep transactions short.
"""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import InterfaceSample

PARTITION_PREFIX = "interface_samples_"


def month_start(value: date) -> date:
    return value.replace(day=1)


def next_month(value: date) -> date:
    if value.month == 12:
        return date(value.year + 1, 1, 1)
    return date(value.year, value.month + 1, 1)


def partition_name(month: date) -> str:
    return f"{PARTITION_PREFIX}{month:%Y_%m}"


def is_partitioned(session: Session) -> bool:
    """True when the table is a declarative partitioned parent."""
    if session.get_bind().dialect.name != "postgresql":
        return False
    return bool(
        session.execute(
            text(
                """
                SELECT 1
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relname = 'interface_samples'
                  AND c.relkind = 'p'
                  AND n.nspname = current_schema()
                """
            )
        ).scalar()
    )


def ensure_partitions(session: Session, months_ahead: int = 2) -> list[str]:
    """Create the current month and the next few, so inserts never miss."""
    if not is_partitioned(session):
        return []

    created: list[str] = []
    month = month_start(date.today())
    for _ in range(months_ahead + 1):
        name = partition_name(month)
        exists = session.execute(text("SELECT to_regclass(:name)"), {"name": name}).scalar()
        if exists is None:
            following = next_month(month)
            session.execute(
                text(
                    f"CREATE TABLE {name} PARTITION OF interface_samples "
                    f"FOR VALUES FROM ('{month.isoformat()}') TO ('{following.isoformat()}')"
                )
            )
            created.append(name)
        month = next_month(month)
    session.commit()
    return created


def drop_expired_partitions(session: Session, retention_days: int) -> list[str]:
    """Drop whole months that end before the retention cutoff."""
    if not is_partitioned(session):
        return []

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    names = (
        session.execute(
            text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = current_schema() AND tablename LIKE :pattern"
            ),
            {"pattern": f"{PARTITION_PREFIX}2%"},
        )
        .scalars()
        .all()
    )

    dropped: list[str] = []
    for name in names:
        suffix = name[len(PARTITION_PREFIX) :]
        try:
            month = datetime.strptime(suffix, "%Y_%m").date()
        except ValueError:
            continue
        boundary = datetime.combine(next_month(month), time.min, tzinfo=timezone.utc)
        if boundary <= cutoff:
            session.execute(text(f"DROP TABLE IF EXISTS {name}"))
            dropped.append(name)
    if dropped:
        session.commit()
    return dropped


def purge_samples(
    session: Session,
    retention_days: int,
    batch_size: int = 5000,
    partition_session: Session | None = None,
) -> int:
    """Delete samples older than the retention window.

    On PostgreSQL expired months are dropped first, then the boundary month is
    cleaned in batches. Dropping a partition is DDL, so it runs on the owner
    session when one is supplied; without it retention falls back to deletes.
    """
    if partition_session is not None:
        drop_expired_partitions(partition_session, retention_days)

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = 0
    while True:
        batch = [
            row[0]
            for row in session.query(InterfaceSample.id)
            .filter(InterfaceSample.collected_at < cutoff)
            .limit(batch_size)
        ]
        if not batch:
            break
        removed += (
            session.query(InterfaceSample)
            .filter(InterfaceSample.id.in_(batch))
            .delete(synchronize_session=False)
        )
        session.commit()
        if len(batch) < batch_size:
            break
    return removed
