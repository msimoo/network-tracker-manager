"""Operator-triggered maintenance actions.

These are the jobs that normally run on a schedule. Exposing them on demand
lets an operator prove a deployment works, or clear a backlog, without shell
access to the worker — and every run is audited like any other privileged
action.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.audit import append_audit_event
from app.audit_forward import build_sink, forward_pending
from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal, maintenance_session
from app.models import AuthSession
from app.network_retention import ensure_partitions, purge_samples

settings = get_settings()
router = APIRouter(prefix="/api/v1/operations", tags=["operations"])

OPERATIONS = ("purge-samples", "maintain-partitions", "forward-audit")


class OperationResult(BaseModel):
    operation: str
    detail: str
    value: int | None = None


def _purge_samples() -> OperationResult:
    with maintenance_session() as maintenance:
        if maintenance is not None:
            ensure_partitions(maintenance)
        with SessionLocal() as session:
            removed = purge_samples(
                session,
                settings.telemetry_retention_days,
                settings.telemetry_purge_batch,
                partition_session=maintenance,
            )
    return OperationResult(
        operation="purge-samples",
        detail=f"removed {removed} sample(s) older than {settings.telemetry_retention_days} days",
        value=removed,
    )


def _maintain_partitions() -> OperationResult:
    with maintenance_session() as maintenance:
        if maintenance is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Partition maintenance needs ADNMS_MAINTENANCE_DATABASE_URL",
            )
        created = ensure_partitions(maintenance, months_ahead=3)
    detail = f"created {len(created)} partition(s)" if created else "all partitions already exist"
    return OperationResult(operation="maintain-partitions", detail=detail, value=len(created))


def _forward_audit() -> OperationResult:
    sink = build_sink()
    if sink is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit forwarding is not configured",
        )
    with SessionLocal() as session:
        result = forward_pending(session, sink, settings.audit_forward_batch)
    return OperationResult(
        operation="forward-audit",
        detail=f"sent {result.sent}, failed {result.failed}",
        value=result.sent,
    )


HANDLERS = {
    "purge-samples": _purge_samples,
    "maintain-partitions": _maintain_partitions,
    "forward-audit": _forward_audit,
}


@router.post("/{name}", response_model=OperationResult)
def run_operation(
    name: str,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> OperationResult:
    handler = HANDLERS.get(name)
    if handler is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown operation")

    result = handler()

    append_audit_event(
        actor=actor,
        action="operations.run",
        target_type="operation",
        target_id=name,
        outcome="succeeded",
        correlation_id=name,
        details={"detail": result.detail[:200]},
    )
    return result
