"""Endpoint inventory routes.

Reads come from stored snapshots, so a workstation that is offline still shows
its last known software list with the age of that observation. Collection is
explicit and gated: no polling happens unless WinRM is configured.
"""

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func

from app.ad_directory import DirectoryUnavailable, get_directory
from app.audit import append_audit_event
from app.auth import ROLE_PERMISSIONS, require_access
from app.config import get_settings
from app.csv_export import csv_response
from app.database import SessionLocal
from app.endpoint_control import (
    POWER_ACTIONS,
    ActionName,
    fetch_endpoint_event_logs,
    fetch_endpoint_hardware,
    fetch_endpoint_local_admins,
    fetch_endpoint_processes,
    fetch_endpoint_scheduled_tasks,
    fetch_endpoint_services,
    fetch_endpoint_sessions,
    fetch_endpoint_startup_items,
    run_endpoint_action,
)
from app.models import (
    AuthSession,
    Endpoint,
    EndpointAction,
    InventorySnapshot,
    MaintenanceWindow,
    SoftwareItem,
)
from app.winrm_client import WinrmError, normalize_mac

settings = get_settings()
router = APIRouter(prefix="/api/v1/endpoints", tags=["endpoints"])


class EndpointSummary(BaseModel):
    id: str
    hostname: str
    site: str
    ip_address: str | None = None
    mac_address: str | None = None
    ad_object_id: str | None = None
    os_name: str | None
    os_version: str | None
    status: str
    online: bool | None = None
    last_probe_at: datetime | None = None
    logged_in_user: str | None = None
    uptime_seconds: int | None = None
    quarantined: bool = False
    pending_reboot: bool | None = None
    last_error: str | None
    last_seen_at: datetime | None
    snapshot_at: datetime | None
    snapshot_status: str | None
    item_count: int


class EndpointCreate(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    site: str = Field(min_length=1, max_length=64)
    ip_address: str | None = Field(default=None, max_length=64)
    mac_address: str | None = Field(default=None, max_length=32)


class EndpointUpdate(BaseModel):
    site: str | None = Field(default=None, min_length=1, max_length=64)
    ip_address: str | None = Field(default=None, max_length=64)
    mac_address: str | None = Field(default=None, max_length=32)


class EndpointList(BaseModel):
    collector_ready: bool
    wol_ready: bool = False
    items: list[EndpointSummary]


class EndpointActionRequest(BaseModel):
    action: ActionName
    parameters: dict[str, object] = Field(default_factory=dict)


class EndpointHealthView(BaseModel):
    cpu_percent: float | None = None
    memory_total_mb: int | None = None
    memory_free_mb: int | None = None
    disk_free_gb: float | None = None
    disk_total_gb: float | None = None
    logged_in_user: str | None = None
    uptime_seconds: int | None = None
    ip_address: str | None = None
    mac_address: str | None = None


class EndpointActionView(BaseModel):
    id: str
    endpoint_id: str
    batch_id: str | None = None
    actor_subject: str
    action: str
    parameters: dict[str, object]
    outcome: str
    detail_code: str | None = None
    output: str | None = None
    created_at: datetime
    health: EndpointHealthView | None = None


class BulkActionRequest(BaseModel):
    endpoint_ids: list[str] = Field(min_length=1)
    action: ActionName
    parameters: dict[str, object] = Field(default_factory=dict)


class BulkActionItemResult(BaseModel):
    endpoint_id: str
    hostname: str
    outcome: str
    output: str | None = None
    action_id: str | None = None


class BulkActionResponse(BaseModel):
    batch_id: str
    action: str
    succeeded: int
    failed: int
    results: list[BulkActionItemResult]


class AdSyncRequest(BaseModel):
    site: str = Field(min_length=1, max_length=64)


class AdSyncResult(BaseModel):
    site: str
    created: int
    existing: int
    total_computers: int


class SessionView(BaseModel):
    username: str
    session_id: int
    state: str


class ServiceView(BaseModel):
    name: str
    display_name: str
    status: str


class ProcessView(BaseModel):
    pid: int
    name: str
    memory_mb: float
    cpu_sec: float | None = None


class EventLogView(BaseModel):
    time_created: str
    event_id: int
    level: str
    provider: str
    message: str


class LocalAdminView(BaseModel):
    name: str
    object_class: str
    principal_source: str


class MaintenanceWindowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    site: str = Field(min_length=1, max_length=64)
    endpoint_ids: list[str] = Field(min_length=1)
    action: ActionName
    parameters: dict[str, object] = Field(default_factory=dict)
    warning_message: str | None = Field(default=None, max_length=240)
    scheduled_for: datetime


class MaintenanceWindowView(BaseModel):
    id: str
    name: str
    site: str
    endpoint_ids: list[str]
    action: str
    parameters: dict[str, object]
    warning_message: str | None = None
    scheduled_for: datetime
    state: str
    created_by: str
    result_summary: dict[str, object] | None = None
    created_at: datetime
    executed_at: datetime | None = None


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


def _summary_of(endpoint: Endpoint, snapshot: InventorySnapshot | None = None) -> EndpointSummary:
    return EndpointSummary(
        id=endpoint.id,
        hostname=endpoint.hostname,
        site=endpoint.site,
        ip_address=endpoint.ip_address,
        mac_address=endpoint.mac_address,
        ad_object_id=endpoint.ad_object_id,
        os_name=endpoint.os_name,
        os_version=endpoint.os_version,
        status=endpoint.status,
        online=endpoint.online,
        last_probe_at=_as_utc(endpoint.last_probe_at),
        logged_in_user=endpoint.logged_in_user,
        uptime_seconds=endpoint.uptime_seconds,
        quarantined=bool(endpoint.quarantined),
        pending_reboot=endpoint.pending_reboot,
        last_error=endpoint.last_error,
        last_seen_at=_as_utc(endpoint.last_seen_at),
        snapshot_at=_as_utc(snapshot.collected_at) if snapshot else None,
        snapshot_status=snapshot.status if snapshot else None,
        item_count=snapshot.item_count if snapshot else 0,
    )


def _clean_mac(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        return normalize_mac(raw)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error


def _require_action_permission(actor: AuthSession, action: ActionName) -> None:
    perms = ROLE_PERMISSIONS.get(actor.role, set())
    if action in POWER_ACTIONS and "endpoint.power" not in perms:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission denied: power and disruptive PC actions require endpoint.power",
        )


def _require_action_transport(action: ActionName) -> None:
    if action == "wol":
        if not settings.wol_enabled:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Wake-on-LAN is not configured",
            )
    elif action != "probe" and not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )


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
        items = [_summary_of(endpoint, latest.get(endpoint.id)) for endpoint in endpoints]
    return EndpointList(
        collector_ready=settings.winrm_enabled,
        wol_ready=settings.wol_enabled,
        items=items,
    )


@router.post("", response_model=EndpointSummary, status_code=status.HTTP_201_CREATED)
def enroll_endpoint(
    payload: EndpointCreate,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> EndpointSummary:
    if payload.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )
    mac = _clean_mac(payload.mac_address)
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
            ip_address=payload.ip_address.strip() if payload.ip_address else None,
            mac_address=mac,
            status="enrolled",
        )
        session.add(endpoint)
        session.commit()
        summary = _summary_of(endpoint)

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


@router.patch("/{endpoint_id}", response_model=EndpointSummary)
def update_endpoint(
    endpoint_id: str,
    payload: EndpointUpdate,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> EndpointSummary:
    fields = payload.model_fields_set
    if payload.site is not None and payload.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )
    mac = _clean_mac(payload.mac_address) if "mac_address" in fields else None
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        if "site" in fields and payload.site is not None:
            endpoint.site = payload.site
        if "ip_address" in fields:
            endpoint.ip_address = payload.ip_address.strip() if payload.ip_address else None
        if "mac_address" in fields:
            endpoint.mac_address = mac
        session.commit()
        summary = _summary_of(endpoint)

    append_audit_event(
        actor=actor,
        action="endpoint.update",
        target_type="endpoint",
        target_id=endpoint_id,
        outcome="succeeded",
        correlation_id=endpoint_id,
        details={"fields": ",".join(sorted(fields))},
    )
    return summary


@router.post("/sync-ad", response_model=AdSyncResult)
def sync_endpoints_from_ad(
    payload: AdSyncRequest,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> AdSyncResult:
    """Import in-scope Active Directory computer objects into the endpoint fleet."""
    if payload.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )
    if "ad.read" not in ROLE_PERMISSIONS.get(actor.role, set()):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
    try:
        computers = get_directory().list_computers(set(actor.scopes))
    except DirectoryUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    created = 0
    existing = 0
    with SessionLocal() as session:
        for computer in computers:
            host = computer.dns_host_name or computer.name
            found = (
                session.query(Endpoint)
                .filter(
                    (Endpoint.ad_object_id == computer.id)
                    | (Endpoint.hostname == host)
                    | (Endpoint.hostname == computer.name)
                )
                .first()
            )
            if found is not None:
                if not found.ad_object_id:
                    found.ad_object_id = computer.id
                existing += 1
            else:
                session.add(
                    Endpoint(
                        id=str(uuid4()),
                        hostname=host,
                        site=payload.site,
                        ad_object_id=computer.id,
                        status="enrolled",
                    )
                )
                created += 1
        session.commit()

    append_audit_event(
        actor=actor,
        action="endpoint.sync_ad",
        target_type="site",
        target_id=payload.site,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"created": str(created), "existing": str(existing)},
    )
    return AdSyncResult(
        site=payload.site,
        created=created,
        existing=existing,
        total_computers=len(computers),
    )


@router.post("/bulk-actions", response_model=BulkActionResponse)
def run_bulk_action(
    payload: BulkActionRequest,
    actor: AuthSession = Depends(require_access("endpoint.bulk")),
) -> BulkActionResponse:
    if len(payload.endpoint_ids) > settings.endpoint_bulk_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Bulk actions are limited to {settings.endpoint_bulk_max} endpoints",
        )
    _require_action_permission(actor, payload.action)
    _require_action_transport(payload.action)

    unique_ids = list(dict.fromkeys(payload.endpoint_ids))
    with SessionLocal() as session:
        endpoints = [_load_endpoint(session, actor, eid) for eid in unique_ids]
        for ep in endpoints:
            session.expunge(ep)

    batch_id = str(uuid4())
    results: list[BulkActionItemResult] = []
    succeeded = 0
    failed = 0
    for endpoint in endpoints:
        try:
            row, _ = run_endpoint_action(
                actor=actor,
                endpoint=endpoint,
                action=payload.action,
                parameters=payload.parameters,
                batch_id=batch_id,
            )
            succeeded += 1
            results.append(
                BulkActionItemResult(
                    endpoint_id=endpoint.id,
                    hostname=endpoint.hostname,
                    outcome=row.outcome,
                    output=row.output,
                    action_id=row.id,
                )
            )
        except (ValueError, WinrmError) as error:
            failed += 1
            results.append(
                BulkActionItemResult(
                    endpoint_id=endpoint.id,
                    hostname=endpoint.hostname,
                    outcome="failed",
                    output=str(error),
                )
            )

    return BulkActionResponse(
        batch_id=batch_id,
        action=payload.action,
        succeeded=succeeded,
        failed=failed,
        results=results,
    )


def _window_view(row: MaintenanceWindow) -> MaintenanceWindowView:
    return MaintenanceWindowView(
        id=row.id,
        name=row.name,
        site=row.site,
        endpoint_ids=list(row.endpoint_ids or []),
        action=row.action,
        parameters=dict(row.parameters or {}),
        warning_message=row.warning_message,
        scheduled_for=_as_utc(row.scheduled_for) or datetime.now(timezone.utc),
        state=row.state,
        created_by=row.created_by,
        result_summary=row.result_summary,
        created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
        executed_at=_as_utc(row.executed_at),
    )


class FleetSweepResult(BaseModel):
    probed: int
    online: int
    offline: int


@router.post("/sweep-health", response_model=FleetSweepResult)
def sweep_fleet_health(
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> FleetSweepResult:
    """Probe all in-scope endpoints in parallel and refresh online/offline status."""
    from concurrent.futures import ThreadPoolExecutor
    from app.winrm_client import probe_host_tcp

    sites = _sites(actor)
    with SessionLocal() as session:
        endpoints = session.query(Endpoint).filter(Endpoint.site.in_(sites)).all()
        targets = [(ep.id, ep.ip_address or ep.hostname) for ep in endpoints]

    if not targets:
        return FleetSweepResult(probed=0, online=0, offline=0)

    def _check(pair: tuple[str, str]) -> tuple[str, bool]:
        eid, host = pair
        return eid, probe_host_tcp(host, timeout=min(0.4, settings.endpoint_probe_timeout_seconds))

    with ThreadPoolExecutor(max_workers=min(48, len(targets))) as pool:
        outcomes = list(pool.map(_check, targets))

    now = datetime.now(timezone.utc).replace(microsecond=0)
    online_count = 0
    offline_count = 0
    with SessionLocal() as session:
        for eid, reachable in outcomes:
            ep = session.get(Endpoint, eid)
            if ep is None:
                continue
            ep.online = reachable
            ep.last_probe_at = now
            if reachable:
                ep.last_seen_at = now
                online_count += 1
            else:
                offline_count += 1
        session.commit()

    append_audit_event(
        actor=actor,
        action="endpoint.fleet_sweep",
        target_type="site",
        target_id=",".join(sorted(sites)),
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"probed": str(len(outcomes)), "online": str(online_count), "offline": str(offline_count)},
    )
    return FleetSweepResult(probed=len(outcomes), online=online_count, offline=offline_count)


@router.get("/locate-user", response_model=list[EndpointSummary])
def locate_user_endpoints(
    q: str = Query(min_length=1, max_length=128),
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> list[EndpointSummary]:
    """Find every in-scope PC where a matching user is currently signed in."""
    sites = _sites(actor)
    needle = q.strip().lower()
    with SessionLocal() as session:
        endpoints = (
            session.query(Endpoint)
            .filter(Endpoint.site.in_(sites), Endpoint.logged_in_user.isnot(None))
            .order_by(Endpoint.hostname)
            .all()
        )
        matches = [ep for ep in endpoints if needle in (ep.logged_in_user or "").lower()]
        return [_summary_of(ep) for ep in matches]


@router.get("/{endpoint_id}/rdp")
def download_rdp_file(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> Response:
    """Generate a one-click Microsoft Remote Desktop (.rdp) launch file."""
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        address = endpoint.ip_address or endpoint.hostname
        hostname = endpoint.hostname
    safe_name = "".join(ch for ch in hostname if ch.isalnum() or ch in "._-") or "endpoint"
    content = (
        f"full address:s:{address}\r\n"
        "prompt for credentials:i:1\r\n"
        "administrative session:i:1\r\n"
        "screen mode id:i:2\r\n"
        "smart sizing:i:1\r\n"
        "authentication level:i:2\r\n"
    )
    append_audit_event(
        actor=actor,
        action="endpoint.rdp_launch",
        target_type="endpoint",
        target_id=endpoint_id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"hostname": hostname, "address": address},
    )
    return Response(
        content=content,
        media_type="application/x-rdp",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.rdp"'},
    )


@router.get("/schedules", response_model=list[MaintenanceWindowView])
def list_maintenance_windows(
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> list[MaintenanceWindowView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(MaintenanceWindow)
            .filter(MaintenanceWindow.site.in_(sites))
            .order_by(MaintenanceWindow.scheduled_for.desc())
            .limit(50)
            .all()
        )
        return [_window_view(row) for row in rows]


@router.post("/schedules", response_model=MaintenanceWindowView, status_code=status.HTTP_201_CREATED)
def create_maintenance_window(
    payload: MaintenanceWindowCreate,
    actor: AuthSession = Depends(require_access("endpoint.bulk")),
) -> MaintenanceWindowView:
    if payload.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )
    if len(payload.endpoint_ids) > settings.endpoint_bulk_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Maintenance windows are limited to {settings.endpoint_bulk_max} endpoints",
        )
    _require_action_permission(actor, payload.action)
    unique_ids = list(dict.fromkeys(payload.endpoint_ids))
    with SessionLocal() as session:
        for eid in unique_ids:
            _load_endpoint(session, actor, eid)
        window = MaintenanceWindow(
            id=str(uuid4()),
            name=payload.name.strip(),
            site=payload.site,
            endpoint_ids=unique_ids,
            action=payload.action,
            parameters=payload.parameters,
            warning_message=payload.warning_message.strip() if payload.warning_message else None,
            scheduled_for=payload.scheduled_for,
            state="scheduled",
            created_by=actor.subject,
        )
        session.add(window)
        session.commit()
        view = _window_view(window)
    append_audit_event(
        actor=actor,
        action="endpoint.schedule_create",
        target_type="maintenance_window",
        target_id=view.id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"action": payload.action, "targets": str(len(unique_ids))},
    )
    return view


@router.post("/schedules/{schedule_id}/cancel", response_model=MaintenanceWindowView)
def cancel_maintenance_window(
    schedule_id: str,
    actor: AuthSession = Depends(require_access("endpoint.bulk")),
) -> MaintenanceWindowView:
    with SessionLocal() as session:
        window = session.get(MaintenanceWindow, schedule_id)
        if window is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance window not found")
        if window.site not in _sites(actor):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope")
        if window.state != "scheduled":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only scheduled windows can be cancelled")
        window.state = "cancelled"
        session.commit()
        view = _window_view(window)
    append_audit_event(
        actor=actor,
        action="endpoint.schedule_cancel",
        target_type="maintenance_window",
        target_id=schedule_id,
        outcome="succeeded",
        correlation_id=schedule_id,
    )
    return view


@router.post("/schedules/{schedule_id}/run-now", response_model=MaintenanceWindowView)
def run_maintenance_window_now(
    schedule_id: str,
    actor: AuthSession = Depends(require_access("endpoint.bulk")),
) -> MaintenanceWindowView:
    with SessionLocal() as session:
        window = session.get(MaintenanceWindow, schedule_id)
        if window is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance window not found")
        if window.site not in _sites(actor):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope")
        if window.state != "scheduled":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Maintenance window is not scheduled")
        action: ActionName = window.action  # type: ignore[assignment]
        _require_action_permission(actor, action)
        _require_action_transport(action)
        endpoints = [_load_endpoint(session, actor, eid) for eid in window.endpoint_ids]
        for ep in endpoints:
            session.expunge(ep)
        warning_msg = window.warning_message
        params = dict(window.parameters or {})

    batch_id = str(uuid4())
    succeeded = 0
    failed = 0
    for ep in endpoints:
        if warning_msg and settings.winrm_enabled:
            try:
                run_endpoint_action(
                    actor=actor,
                    endpoint=ep,
                    action="message",
                    parameters={"message": warning_msg},
                    batch_id=batch_id,
                )
            except (ValueError, WinrmError):
                pass
        try:
            run_endpoint_action(
                actor=actor,
                endpoint=ep,
                action=action,
                parameters=params,
                batch_id=batch_id,
            )
            succeeded += 1
        except (ValueError, WinrmError):
            failed += 1

    with SessionLocal() as session:
        window = session.get(MaintenanceWindow, schedule_id)
        assert window is not None
        window.state = "completed" if failed == 0 else "failed"
        window.executed_at = datetime.now(timezone.utc)
        window.result_summary = {"batch_id": batch_id, "succeeded": succeeded, "failed": failed}
        session.commit()
        return _window_view(window)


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
        session.query(EndpointAction).filter(
            EndpointAction.endpoint_id == endpoint.id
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


def _action_view(row: EndpointAction, health=None) -> EndpointActionView:
    health_view = None
    if health is not None:
        health_view = EndpointHealthView(
            cpu_percent=health.cpu_percent,
            memory_total_mb=health.memory_total_mb,
            memory_free_mb=health.memory_free_mb,
            disk_free_gb=health.disk_free_gb,
            disk_total_gb=health.disk_total_gb,
            logged_in_user=health.logged_in_user,
            uptime_seconds=health.uptime_seconds,
            ip_address=health.ip_address,
            mac_address=health.mac_address,
        )
    return EndpointActionView(
        id=row.id,
        endpoint_id=row.endpoint_id,
        batch_id=row.batch_id,
        actor_subject=row.actor_subject,
        action=row.action,
        parameters=row.parameters or {},
        outcome=row.outcome,
        detail_code=row.detail_code,
        output=row.output,
        created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
        health=health_view,
    )


@router.post("/{endpoint_id}/actions", response_model=EndpointActionView)
def execute_endpoint_action(
    endpoint_id: str,
    payload: EndpointActionRequest,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> EndpointActionView:
    _require_action_permission(actor, payload.action)
    _require_action_transport(payload.action)

    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)

    try:
        row, health = run_endpoint_action(
            actor=actor,
            endpoint=endpoint,
            action=payload.action,
            parameters=payload.parameters,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except WinrmError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
        ) from error
    return _action_view(row, health=health)


@router.get("/{endpoint_id}/actions", response_model=list[EndpointActionView])
def list_endpoint_actions(
    endpoint_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> list[EndpointActionView]:
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        rows = (
            session.query(EndpointAction)
            .filter(EndpointAction.endpoint_id == endpoint.id)
            .order_by(EndpointAction.created_at.desc())
            .limit(limit)
            .all()
        )
        return [_action_view(row) for row in rows]


@router.get("/{endpoint_id}/sessions", response_model=list[SessionView])
def get_endpoint_sessions(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[SessionView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        sessions = fetch_endpoint_sessions(endpoint)
    except WinrmError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
        ) from error
    return [
        SessionView(username=item.username, session_id=item.session_id, state=item.state)
        for item in sessions
    ]


@router.get("/{endpoint_id}/services", response_model=list[ServiceView])
def get_endpoint_services(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[ServiceView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        services = fetch_endpoint_services(endpoint)
    except WinrmError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
        ) from error
    return [
        ServiceView(name=item.name, display_name=item.display_name, status=item.status)
        for item in services
    ]


@router.get("/{endpoint_id}/processes", response_model=list[ProcessView])
def get_endpoint_processes(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[ProcessView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        items = fetch_endpoint_processes(endpoint)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return [
        ProcessView(pid=p.pid, name=p.name, memory_mb=p.memory_mb, cpu_sec=p.cpu_sec)
        for p in items
    ]


@router.get("/{endpoint_id}/event-logs", response_model=list[EventLogView])
def get_endpoint_event_logs(
    endpoint_id: str,
    log: Literal["System", "Application", "Security"] = Query(default="System"),
    limit: int = Query(default=25, ge=1, le=100),
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[EventLogView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        items = fetch_endpoint_event_logs(endpoint, log_name=log, limit=limit)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return [
        EventLogView(
            time_created=item.time_created,
            event_id=item.event_id,
            level=item.level,
            provider=item.provider,
            message=item.message,
        )
        for item in items
    ]


@router.get("/{endpoint_id}/local-admins", response_model=list[LocalAdminView])
def get_endpoint_local_admins(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[LocalAdminView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        items = fetch_endpoint_local_admins(endpoint)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return [
        LocalAdminView(
            name=item.name,
            object_class=item.object_class,
            principal_source=item.principal_source,
        )
        for item in items
    ]


class ScheduledTaskView(BaseModel):
    name: str
    path: str
    state: str


class StartupItemView(BaseModel):
    name: str
    command: str
    location: str


class HardwareView(BaseModel):
    manufacturer: str | None = None
    model: str | None = None
    serial_number: str | None = None
    bios_version: str | None = None
    ram_gb: float | None = None
    disks: list[dict[str, object]] = Field(default_factory=list)


@router.get("/{endpoint_id}/scheduled-tasks", response_model=list[ScheduledTaskView])
def get_endpoint_scheduled_tasks(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[ScheduledTaskView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        items = fetch_endpoint_scheduled_tasks(endpoint)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return [ScheduledTaskView(name=t.name, path=t.path, state=t.state) for t in items]


@router.get("/{endpoint_id}/startup-items", response_model=list[StartupItemView])
def get_endpoint_startup_items(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> list[StartupItemView]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        items = fetch_endpoint_startup_items(endpoint)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return [
        StartupItemView(name=i.name, command=i.command, location=i.location) for i in items
    ]


@router.get("/{endpoint_id}/hardware", response_model=HardwareView)
def get_endpoint_hardware(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> HardwareView:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        endpoint = _load_endpoint(session, actor, endpoint_id)
        session.expunge(endpoint)
    try:
        info = fetch_endpoint_hardware(endpoint)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return HardwareView(
        manufacturer=info.manufacturer,
        model=info.model,
        serial_number=info.serial_number,
        bios_version=info.bios_version,
        ram_gb=info.ram_gb,
        disks=info.disks,
    )
