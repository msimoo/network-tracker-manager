"""Readiness, live counts, and roadmap for the console.

This is the honest answer to "what does this deployment actually do right
now?". It reports the transport each integration is using, what is waiting on
hardware, and the state of the work that has shipped.
"""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func

from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.audit_forward import backlog_count
from app.network_retention import is_partitioned
from app.models import (
    Alert,
    AuditEvent,
    ChangePlan,
    Endpoint,
    InterfaceSample,
    NetworkDevice,
    NetworkInterface,
)

settings = get_settings()
router = APIRouter(prefix="/api/v1", tags=["status"])

Mode = Literal["live", "fixture", "disabled"]
RoadmapState = Literal["done", "ready", "blocked", "planned"]

ROADMAP: list[dict[str, str]] = [
    {
        "title": "Scoped directory operations",
        "status": "done",
        "detail": "Search, user creation, unlock, password reset, enable/disable, OU move, group membership (with protected-group guard), and computer account control.",
    },
    {
        "title": "Reviewed bulk disable",
        "status": "done",
        "detail": "Frozen target list, canonical digest, a second approver, expiry, and re-validation before every write.",
    },
    {
        "title": "SNMP telemetry and retention",
        "status": "done",
        "detail": "64-bit counters with quality flags, bounded charts, and a nightly batched purge.",
    },
    {
        "title": "LDAPS cutover",
        "status": "ready",
        "detail": "Adapter and preflight script are ready. Needs the lab domain controller, a CA bundle, and the delegation evidence recorded in docs/lab-inventory.md.",
    },
    {
        "title": "WinRM inventory on real hardware",
        "status": "ready",
        "detail": "Collector, storage, and view are ready. Needs one domain-joined VM with WinRM enabled for the collection identity.",
    },
    {
        "title": "DC Admin fleet control",
        "status": "done",
        "detail": "Health probes, live sessions, force logoff, gpupdate, services, printer mapping, messages, restart/shutdown, Wake-on-LAN, safe rename, AD computer sync, and bulk fleet runs.",
    },
    {
        "title": "Monthly partitioning for interface_samples",
        "status": "done",
        "detail": "Monthly range partitions with a maintenance role; retention now drops whole months.",
    },
    {
        "title": "Audit forwarding to external syslog",
        "status": "done",
        "detail": "Per-event delivery rows, RFC 5424 messages with event IDs for receiver-side deduplication, and backlog visible in Status.",
    },
    {
        "title": "Alerting with acknowledge and resolve",
        "status": "done",
        "detail": "Six rules evaluated on every poll and on a five-minute sweep, one episode per condition and subject, with a full lifecycle.",
    },
    {
        "title": "MFA enforced at the identity provider",
        "status": "planned",
        "detail": "PKCE and claim enforcement are ready; the IdP test tenant must assert amr or acr for the pilot group.",
    },
]


class IntegrationStatus(BaseModel):
    key: str
    label: str
    mode: Mode
    ready: bool
    detail: str


class StatusCounts(BaseModel):
    devices: int
    interfaces: int
    samples: int
    endpoints: int
    pending_plans: int
    audit_events: int
    open_alerts: int


class RoadmapItem(BaseModel):
    title: str
    status: RoadmapState
    detail: str


class SystemStatus(BaseModel):
    integrations: list[IntegrationStatus]
    counts: StatusCounts
    roadmap: list[RoadmapItem]
    generated_at: datetime


def _ad_integration() -> IntegrationStatus:
    if settings.ad_ldap_host:
        return IntegrationStatus(
            key="ad",
            label="Active Directory",
            mode="live",
            ready=True,
            detail=f"{settings.ad_ldap_host}:{settings.ad_ldap_port} · {len(settings.ad_ldap_scope_map)} scoped OUs",
        )
    if settings.fixture_mode:
        return IntegrationStatus(
            key="ad",
            label="Active Directory",
            mode="fixture",
            ready=True,
            detail="In-memory fixture tree; no domain controller is contacted",
        )
    return IntegrationStatus(
        key="ad",
        label="Active Directory",
        mode="disabled",
        ready=False,
        detail="No transport configured",
    )


def _snmp_integration(devices: int, last_poll: datetime | None) -> IntegrationStatus:
    if not settings.snmp_enabled:
        return IntegrationStatus(
            key="snmp",
            label="SNMP telemetry",
            mode="disabled",
            ready=False,
            detail=f"{devices} device(s) enrolled, collection disabled",
        )
    return IntegrationStatus(
        key="snmp",
        label="SNMP telemetry",
        mode="live",
        ready=True,
        detail=f"{devices} device(s) · last poll {last_poll.isoformat() if last_poll else 'never'}",
    )


def _winrm_integration(endpoints: int, last_seen: datetime | None) -> IntegrationStatus:
    if not settings.winrm_enabled:
        return IntegrationStatus(
            key="winrm",
            label="Endpoint inventory",
            mode="disabled",
            ready=False,
            detail=f"{endpoints} endpoint(s) enrolled, collection disabled",
        )
    return IntegrationStatus(
        key="winrm",
        label="Endpoint inventory",
        mode="live",
        ready=True,
        detail=f"{endpoints} endpoint(s) · last seen {last_seen.isoformat() if last_seen else 'never'}",
    )


def _oidc_integration() -> IntegrationStatus:
    if settings.oidc_metadata_url:
        return IntegrationStatus(
            key="oidc",
            label="Sign-in",
            mode="live",
            ready=True,
            detail=f"PKCE on · MFA {'required' if settings.oidc_require_mfa else 'optional'}",
        )
    return IntegrationStatus(
        key="oidc",
        label="Sign-in",
        mode="disabled",
        ready=False,
        detail="Fixture sessions only; no identity provider configured",
    )


def _audit_integration(backlog: int) -> IntegrationStatus:
    if not settings.audit_forward_enabled:
        return IntegrationStatus(
            key="audit",
            label="Audit forwarding",
            mode="disabled",
            ready=False,
            detail=f"{backlog} event(s) not yet forwarded; forwarding disabled",
        )
    return IntegrationStatus(
        key="audit",
        label="Audit forwarding",
        mode="live",
        ready=True,
        detail=(
            f"{settings.audit_syslog_protocol.upper()} "
            f"{settings.audit_syslog_host}:{settings.audit_syslog_port} · backlog {backlog}"
        ),
    )


def _retention_integration(partitioned: bool) -> IntegrationStatus:
    detail = f"{settings.telemetry_retention_days}-day window, purged nightly"
    if partitioned:
        detail += (
            " · monthly partitions"
            if settings.maintenance_database_url
            else " · partitioned, maintenance role not configured"
        )
    return IntegrationStatus(
        key="retention",
        label="Telemetry retention",
        mode="live",
        ready=True,
        detail=detail,
    )


@router.get("/status", response_model=SystemStatus)
def get_status(_actor=Depends(require_access("read"))) -> SystemStatus:
    with SessionLocal() as session:
        devices = session.query(func.count(NetworkDevice.id)).scalar() or 0
        interfaces = session.query(func.count(NetworkInterface.id)).scalar() or 0
        samples = session.query(func.count(InterfaceSample.id)).scalar() or 0
        endpoints = session.query(func.count(Endpoint.id)).scalar() or 0
        pending = (
            session.query(func.count(ChangePlan.id))
            .filter(ChangePlan.state == "awaiting_approval")
            .scalar()
            or 0
        )
        audit_events = session.query(func.count(AuditEvent.id)).scalar() or 0
        open_alerts = (
            session.query(func.count(Alert.id))
            .filter(Alert.state.in_(("open", "acknowledged")))
            .scalar()
            or 0
        )
        last_poll = session.query(func.max(NetworkDevice.last_polled_at)).scalar()
        last_seen = session.query(func.max(Endpoint.last_seen_at)).scalar()
        partitioned = is_partitioned(session)
        backlog = backlog_count(session)

    return SystemStatus(
        integrations=[
            _ad_integration(),
            _snmp_integration(int(devices), last_poll),
            _winrm_integration(int(endpoints), last_seen),
            _oidc_integration(),
            _audit_integration(int(backlog)),
            _retention_integration(partitioned),
        ],
        counts=StatusCounts(
            devices=int(devices),
            interfaces=int(interfaces),
            samples=int(samples),
            endpoints=int(endpoints),
            pending_plans=int(pending),
            audit_events=int(audit_events),
            open_alerts=int(open_alerts),
        ),
        roadmap=[RoadmapItem(**item) for item in ROADMAP],
        generated_at=datetime.now(timezone.utc),
    )
