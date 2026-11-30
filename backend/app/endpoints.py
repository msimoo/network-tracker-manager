"""Endpoint inventory routes.

Reads come from stored snapshots, so a workstation that is offline still shows
its last known software list with the age of that observation. Collection is
explicit and gated: no polling happens unless WinRM is configured.
"""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func

from app.audit import append_audit_event
from app.auth import require_access
from app.config import get_settings
from app.csv_export import csv_response
from app.database import SessionLocal
from app.models import AuthSession, Endpoint, InventorySnapshot, SoftwareItem

settings = get_settings()
router = APIRouter(prefix="/api/v1/endpoints", tags=["endpoints"])


class EndpointSummary(BaseModel):
    id: str
    hostname: str
    site: str
    os_name: str | None
    os_version: str | None
    status: str
    last_error: str | None
    last_seen_at: datetime | None
    snapshot_at: datetime | None
    snapshot_status: str | None
    item_count: int


class EndpointCreate(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    site: str = Field(min_length=1, max_length=64)


class EndpointList(BaseModel):
    collector_ready: bool
    items: list[EndpointSummary]


class SoftwareView(BaseModel):
    name: str
    version: str | None
    publisher: str | None
    registry_view: str


class InventoryView(BaseModel):
    endpoint_id: str
    collected_at: datetime
    status: str
    detail: str | None
    os_name: str | None
    os_version: str | None
    item_count: int
    items: list[SoftwareView]


class SoftwareChange(BaseModel):
    name: str
    from_version: str | None
    to_version: str | None


class InventoryDrift(BaseModel):
    endpoint_id: str
    current_at: datetime
    baseline_at: datetime | None
    added: list[SoftwareView]
    removed: list[SoftwareView]
    upgraded: list[SoftwareChange]
    unchanged: int


class InventoryJob(BaseModel):
    operation_id: str
    endpoint_id: str
    status: str


def _software(session, snapshot_id: str) -> list[SoftwareItem]:
    return (
        session.query(SoftwareItem)
        .filter(SoftwareItem.snapshot_id == snapshot_id)
        .order_by(SoftwareItem.name)
        .all()
    )


def _view_of(item: SoftwareItem) -> SoftwareView:
    return SoftwareView(
        name=item.name,
        version=item.version,
        publisher=item.publisher,
        registry_view=item.registry_view,
    )


def _identity(item: SoftwareItem) -> tuple[str, str]:
    return (item.name.strip().lower(), item.registry_view)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _sites(actor: AuthSession) -> set[str]:
    return {scope.split(":", 1)[1] for scope in actor.scopes if scope.startswith("site:")}


def _load_endpoint(session, actor: AuthSession, endpoint_id: str) -> Endpoint:
    endpoint = session.get(Endpoint, endpoint_id)
    if endpoint is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")
    if endpoint.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope"
        )
    return endpoint


@router.get("", response_model=EndpointList)
def list_endpoints(actor: AuthSession = Depends(require_access("endpoint.read"))) -> EndpointList:
    sites = _sites(actor)
    with SessionLocal() as session:
        endpoints = (
            session.query(Endpoint).filter(Endpoint.site.in_(sites)).order_by(Endpoint.hostname).all()
        )
        newest = (
            session.query(
                InventorySnapshot.endpoint_id,
                func.max(InventorySnapshot.collected_at).label("collected_at"),
            )
            .group_by(InventorySnapshot.endpoint_id)
            .subquery()
        )
        rows = (
            session.query(InventorySnapshot)
            .join(
                newest,
                and_(
                    InventorySnapshot.endpoint_id == newest.c.endpoint_id,
                    InventorySnapshot.collected_at == newest.c.collected_at,
                ),
            )
            .all()
        )
        latest = {row.endpoint_id: row for row in rows}
        items = []
        for endpoint in endpoints:
            snapshot = latest.get(endpoint.id)
            items.append(
                EndpointSummary(
                    id=endpoint.id,
                    hostname=endpoint.hostname,
                    site=endpoint.site,
                    os_name=endpoint.os_name,
                    os_version=endpoint.os_version,
                    status=endpoint.status,
                    last_error=endpoint.last_error,
                    last_seen_at=_as_utc(endpoint.last_seen_at),
                    snapshot_at=_as_utc(snapshot.collected_at) if snapshot else None,
                    snapshot_status=snapshot.status if snapshot else None,
                    item_count=snapshot.item_count if snapshot else 0,
                )
            )
    return EndpointList(collector_ready=settings.winrm_enabled, items=items)


@router.post("", response_model=EndpointSummary, status_code=status.HTTP_201_CREATED)
def enroll_endpoint(
    payload: EndpointCreate,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> EndpointSummary:
    if payload.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )
    with SessionLocal() as session:
        if session.query(Endpoint).filter(Endpoint.hostname == payload.hostname).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An endpoint with that hostname already exists",
            )
        endpoint = Endpoint(
            id=str(uuid4()),
            hostname=payload.hostname,
            site=payload.site,
            status="enrolled",
        )
        session.add(endpoint)
        session.commit()
        summary = EndpointSummary(
            id=endpoint.id,
            hostname=endpoint.hostname,
            site=endpoint.site,
            os_name=None,
            os_version=None,
            status=endpoint.status,
            last_error=None,
            last_seen_at=None,
            snapshot_at=None,
            snapshot_status=None,
            item_count=0,
        )

    append_audit_event(
        actor=actor,
        action="endpoint.enroll",
        target_type="endpoint",
        target_id=summary.id,
        outcome="succeeded",
        correlation_id=summary.id,
        details={"site": payload.site},
    )
    return summary


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_endpoint(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> None:
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        snapshot_ids = [
            row[0]
            for row in session.query(InventorySnapshot.id).filter(
                InventorySnapshot.endpoint_id == endpoint.id
            )
        ]
        if snapshot_ids:
            session.query(SoftwareItem).filter(
                SoftwareItem.snapshot_id.in_(snapshot_ids)
            ).delete(synchronize_session=False)
        session.query(InventorySnapshot).filter(
            InventorySnapshot.endpoint_id == endpoint.id
        ).delete(synchronize_session=False)
        session.delete(endpoint)
        session.commit()

    append_audit_event(
        actor=actor,
        action="endpoint.remove",
        target_type="endpoint",
        target_id=endpoint_id,
        outcome="succeeded",
        correlation_id=endpoint_id,
    )


@router.get("/{endpoint_id}/drift", response_model=InventoryDrift)
def get_drift(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> InventoryDrift:
    """Compare the two newest successful snapshots.

    A single snapshot has no baseline, which is reported as such instead of
    pretending nothing changed.
    """
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        snapshots = (
            session.query(InventorySnapshot)
            .filter(
                InventorySnapshot.endpoint_id == endpoint.id,
                InventorySnapshot.status == "succeeded",
            )
            .order_by(InventorySnapshot.collected_at.desc())
            .limit(2)
            .all()
        )
        if not snapshots:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No inventory snapshot yet"
            )

        current = snapshots[0]
        current_items = _software(session, current.id)
        if len(snapshots) == 1:
            return InventoryDrift(
                endpoint_id=endpoint.id,
                current_at=_as_utc(current.collected_at) or datetime.now(timezone.utc),
                baseline_at=None,
                added=[],
                removed=[],
                upgraded=[],
                unchanged=len(current_items),
            )

        baseline = snapshots[1]
        baseline_items = _software(session, baseline.id)

        current_by_key = {_identity(item): item for item in current_items}
        baseline_by_key = {_identity(item): item for item in baseline_items}

        added = [
            _view_of(item)
            for key, item in current_by_key.items()
            if key not in baseline_by_key
        ]
        removed = [
            _view_of(item)
            for key, item in baseline_by_key.items()
            if key not in current_by_key
        ]
        upgraded = [
            SoftwareChange(
                name=current_by_key[key].name,
                from_version=baseline_by_key[key].version,
                to_version=current_by_key[key].version,
            )
            for key in current_by_key.keys() & baseline_by_key.keys()
            if (current_by_key[key].version or "") != (baseline_by_key[key].version or "")
        ]
        unchanged = len(current_by_key.keys() & baseline_by_key.keys()) - len(upgraded)

        return InventoryDrift(
            endpoint_id=endpoint.id,
            current_at=_as_utc(current.collected_at) or datetime.now(timezone.utc),
            baseline_at=_as_utc(baseline.collected_at),
            added=sorted(added, key=lambda item: item.name.lower()),
            removed=sorted(removed, key=lambda item: item.name.lower()),
            upgraded=sorted(upgraded, key=lambda item: item.name.lower()),
            unchanged=unchanged,
        )


@router.get("/{endpoint_id}/inventory.csv")
def export_inventory(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> Response:
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        snapshot = (
            session.query(InventorySnapshot)
            .filter(
                InventorySnapshot.endpoint_id == endpoint.id,
                InventorySnapshot.status == "succeeded",
            )
            .order_by(InventorySnapshot.collected_at.desc())
            .first()
        )
        if snapshot is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No inventory snapshot yet"
            )
        items = _software(session, snapshot.id)
        hostname = endpoint.hostname

    return csv_response(
        f"inventory-{hostname}.csv",
        ("name", "version", "publisher", "registry_view"),
        ((item.name, item.version, item.publisher, item.registry_view) for item in items),
    )


@router.get("/{endpoint_id}/inventory", response_model=InventoryView)
def get_inventory(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> InventoryView:
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        snapshot = (
            session.query(InventorySnapshot)
            .filter(
                InventorySnapshot.endpoint_id == endpoint.id,
                InventorySnapshot.status == "succeeded",
            )
            .order_by(InventorySnapshot.collected_at.desc())
            .first()
        )
        if snapshot is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No inventory snapshot yet"
            )
        software = (
            session.query(SoftwareItem)
            .filter(SoftwareItem.snapshot_id == snapshot.id)
            .order_by(SoftwareItem.name)
            .all()
        )
        return InventoryView(
            endpoint_id=endpoint.id,
            collected_at=_as_utc(snapshot.collected_at) or datetime.now(timezone.utc),
            status=snapshot.status,
            detail=snapshot.detail,
            os_name=snapshot.os_name,
            os_version=snapshot.os_version,
            item_count=snapshot.item_count,
            items=[
                SoftwareView(
                    name=item.name,
                    version=item.version,
                    publisher=item.publisher,
                    registry_view=item.registry_view,
                )
                for item in software
            ],
        )


@router.post(
    "/{endpoint_id}/inventory-jobs",
    response_model=InventoryJob,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_inventory_job(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> InventoryJob:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )

    with SessionLocal() as session:
        _load_endpoint(session, actor, endpoint_id)

    operation_id = str(uuid4())
    from app.worker import collect_endpoint_inventory

    collect_endpoint_inventory.delay(endpoint_id, operation_id)

    return InventoryJob(operation_id=operation_id, endpoint_id=endpoint_id, status="queued")
