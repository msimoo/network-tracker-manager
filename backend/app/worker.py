from uuid import uuid4

from celery import Celery
from celery.schedules import crontab
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.audit_forward import build_sink, forward_pending
from app.database import SessionLocal, maintenance_session
from app.models import FixtureResult, NetworkDevice
from app.network_collect import poll_device_now
from app.network_retention import ensure_partitions, purge_samples
from app.snmp_client import SnmpError

settings = get_settings()
celery_app = Celery("ad_nms", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_always_eager=settings.celery_task_always_eager,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    beat_schedule={
        "poll-network-devices": {
            "task": "network.poll_all",
            "schedule": 60.0,
        },
        "purge-network-samples": {
            "task": "network.purge_samples",
            "schedule": crontab(hour=3, minute=15),
        },
        "forward-audit-events": {
            "task": "audit.forward",
            "schedule": 300.0,
        },
        "maintain-sample-partitions": {
            "task": "network.maintain_partitions",
            "schedule": crontab(day_of_month=1, hour=3, minute=5),
        },
        "evaluate-alert-rules": {
            "task": "alerts.sweep",
            "schedule": 300.0,
        },
    },
)


@celery_app.task(name="fixtures.record_result")
def record_fixture_result(payload: str, result_id: str | None = None) -> str:
    fixture_id = result_id or str(uuid4())
    with SessionLocal() as session:
        session.add(FixtureResult(id=fixture_id, payload=payload))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
    return fixture_id


@celery_app.task(name="network.poll_device")
def poll_network_device(device_id: str) -> int:
    """Poll one enrolled device. Failures are recorded on the device row."""
    return poll_device_now(device_id)


@celery_app.task(name="endpoints.collect_inventory")
def collect_endpoint_inventory(endpoint_id: str, operation_id: str | None = None) -> int:
    """Collect one endpoint inventory. Failures are stored on the endpoint."""
    from app.endpoint_inventory import collect_endpoint

    return collect_endpoint(endpoint_id)


@celery_app.task(name="network.purge_samples")
def purge_network_samples() -> int:
    """Drop samples older than the retention window, in bounded batches."""
    with maintenance_session() as maintenance:
        if maintenance is not None:
            ensure_partitions(maintenance)
        with SessionLocal() as session:
            return purge_samples(
                session,
                settings.telemetry_retention_days,
                settings.telemetry_purge_batch,
                partition_session=maintenance,
            )


@celery_app.task(name="network.maintain_partitions")
def maintain_sample_partitions() -> list[str]:
    """Create the next months before inserts can miss a partition."""
    with maintenance_session() as maintenance:
        if maintenance is None:
            return []
        return ensure_partitions(maintenance, months_ahead=3)


@celery_app.task(name="audit.forward")
def forward_audit_events() -> dict[str, int]:
    """Push undelivered audit events to the configured syslog receiver."""
    sink = build_sink()
    if sink is None:
        return {"sent": 0, "failed": 0, "skipped": 1}
    with SessionLocal() as session:
        result = forward_pending(session, sink, settings.audit_forward_batch)
    return {"sent": result.sent, "failed": result.failed, "skipped": 0}


@celery_app.task(name="alerts.sweep")
def sweep_alerts() -> dict[str, int]:
    """Evaluate time-based alert rules and close alerts for removed subjects."""
    from app.alerts import sweep

    with SessionLocal() as session:
        result = sweep(session)
        session.commit()
    return result


@celery_app.task(name="plans.execute")
def execute_change_plan(plan_id: str) -> None:
    """Execute an approved plan; the executor claims it atomically."""
    from app.plans import execute_plan

    execute_plan(plan_id)


@celery_app.task(name="network.poll_all")
def poll_all_network_devices() -> dict[str, int]:
    """Scheduled sweep over SNMP-enrolled devices.

    Each device is polled independently so one unreachable switch cannot stop
    the rest of the sweep.
    """
    if not settings.snmp_enabled:
        return {}
    with SessionLocal() as session:
        device_ids = [
            row[0]
            for row in session.query(NetworkDevice.id).filter(NetworkDevice.collector == "snmp")
        ]

    collected: dict[str, int] = {}
    for device_id in device_ids:
        try:
            collected[device_id] = poll_network_device(device_id)
        except (SnmpError, OSError):
            collected[device_id] = 0
    return collected
