"""Endpoint inventory routes.

Reads come from stored snapshots, so a workstation that is offline still shows
its last known software list with the age of that observation. Collection is
explicit and gated: no polling happens unless WinRM is configured.
"""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import and_, func

from app.auth import require_access
from app.config import get_settings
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


class InventoryJob(BaseModel):
    operation_id: str
    endpoint_id: str
    status: str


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
