"""Retention for interface samples.

Samples arrive every minute per port, so the table grows by roughly 700k rows a
day at pilot scale. Purging in bounded batches keeps each transaction short and
lets the job stop cleanly between batches if the database is busy.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import InterfaceSample


def purge_samples(session: Session, retention_days: int, batch_size: int = 5000) -> int:
    """Delete samples older than the retention window, one batch at a time."""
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
