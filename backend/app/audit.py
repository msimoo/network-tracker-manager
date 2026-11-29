from uuid import uuid4

from app.database import SessionLocal
from app.models import AuditEvent, AuthSession


def append_audit_event(
    *,
    actor: AuthSession,
    action: str,
    target_type: str,
    target_id: str,
    outcome: str,
    correlation_id: str,
    details: dict[str, str] | None = None,
) -> str:
    event_id = str(uuid4())
    with SessionLocal() as database:
        database.add(
            AuditEvent(
                id=event_id,
                session_id=actor.id,
                actor_subject=actor.subject,
                action=action,
                target_type=target_type,
                target_id=target_id,
                outcome=outcome,
                correlation_id=correlation_id,
                details=details or {},
            )
        )
        database.commit()
    return event_id

