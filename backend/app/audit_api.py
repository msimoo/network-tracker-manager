"""Read-only audit feed for the dashboard.

Audit rows are append-only and written by every privileged action, so this is
the operator's view of what the system has actually done.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app.auth import require_access
from app.csv_export import csv_response
from app.database import SessionLocal
from app.models import AuditEvent, AuthSession

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


class AuditEventSummary(BaseModel):
    id: str
    actor_subject: str
    action: str
    target_type: str
    target_id: str
    outcome: str
    correlation_id: str
    created_at: datetime


class AuditEventPage(BaseModel):
    items: list[AuditEventSummary]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@router.get("/events.csv")
def export_audit_events(
    limit: int = Query(default=1000, ge=1, le=10000),
    actor: AuthSession = Depends(require_access("audit.read")),
) -> Response:
    """Export the audit trail as CSV for an external reviewer."""
    with SessionLocal() as session:
        rows = (
            session.query(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit).all()
        )
    return csv_response(
        "audit-events.csv",
        ("created_at", "actor", "action", "target_type", "target_id", "outcome", "correlation_id"),
        (
            (
                _as_utc(row.created_at).isoformat(),
                row.actor_subject,
                row.action,
                row.target_type,
                row.target_id,
                row.outcome,
                row.correlation_id,
            )
            for row in rows
        ),
    )


@router.get("/events", response_model=AuditEventPage)
def list_audit_events(
    limit: int = Query(default=20, ge=1, le=100),
    actor: AuthSession = Depends(require_access("audit.read")),
) -> AuditEventPage:
    with SessionLocal() as session:
        rows = (
            session.query(AuditEvent)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
            .all()
        )
    return AuditEventPage(
        items=[
            AuditEventSummary(
                id=row.id,
                actor_subject=row.actor_subject,
                action=row.action,
                target_type=row.target_type,
                target_id=row.target_id,
                outcome=row.outcome,
                correlation_id=row.correlation_id,
                created_at=_as_utc(row.created_at),
            )
            for row in rows
        ]
    )
