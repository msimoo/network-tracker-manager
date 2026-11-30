"""Persist inventory snapshots and run one collection."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.alerts import evaluate_endpoint
from app.database import SessionLocal
from app.models import Endpoint, InventorySnapshot, SoftwareItem
from app.winrm_client import InventoryResult, WinrmError, collect_inventory


class EndpointNotFound(Exception):
    pass


def store_snapshot(
    session: Session,
    endpoint: Endpoint,
    result: InventoryResult,
    collected_at: datetime | None = None,
) -> InventorySnapshot:
    observed_at = collected_at or datetime.now(timezone.utc).replace(microsecond=0)
    snapshot = InventorySnapshot(
        id=str(uuid4()),
        endpoint_id=endpoint.id,
        collected_at=observed_at,
        source_host=result.host,
        status="succeeded",
        os_name=result.os_name,
        os_version=result.os_version,
        item_count=len(result.items),
    )
    session.add(snapshot)
    session.flush()
    for item in result.items:
        session.add(
            SoftwareItem(
                id=str(uuid4()),
                snapshot_id=snapshot.id,
                name=item.name[:255],
                version=(item.version or "")[:64] or None,
                publisher=(item.publisher or "")[:255] or None,
                registry_view=item.registry_view,
            )
        )

    endpoint.os_name = result.os_name or endpoint.os_name
    endpoint.os_version = result.os_version or endpoint.os_version
    endpoint.status = "ok"
    endpoint.last_error = None
    endpoint.last_seen_at = observed_at
    evaluate_endpoint(session, endpoint, now=observed_at, collected=True)
    session.commit()
    return snapshot


def record_failure(session: Session, endpoint: Endpoint, message: str) -> InventorySnapshot:
    """Keep the failed attempt so staleness is visible instead of silent."""
    observed_at = datetime.now(timezone.utc).replace(microsecond=0)
    snapshot = InventorySnapshot(
        id=str(uuid4()),
        endpoint_id=endpoint.id,
        collected_at=observed_at,
        source_host=None,
        status="failed",
        detail=message[:255],
        item_count=0,
    )
    session.add(snapshot)
    endpoint.status = "error"
    endpoint.last_error = message[:255]
    evaluate_endpoint(session, endpoint)
    session.commit()
    return snapshot


def collect_endpoint(endpoint_id: str) -> int:
    """Collect one endpoint and store the snapshot.

    The database session is released while the remote call runs.
    """
    with SessionLocal() as session:
        endpoint = session.get(Endpoint, endpoint_id)
        if endpoint is None:
            raise EndpointNotFound("Endpoint not found")
        hostname = endpoint.hostname

    try:
        result = collect_inventory(hostname)
    except WinrmError as error:
        with SessionLocal() as session:
            endpoint = session.get(Endpoint, endpoint_id)
            if endpoint is not None:
                record_failure(session, endpoint, str(error))
        raise

    with SessionLocal() as session:
        endpoint = session.get(Endpoint, endpoint_id)
        if endpoint is None:
            raise EndpointNotFound("Endpoint not found")
        return store_snapshot(session, endpoint, result).item_count
