"""Security, compliance & incident response: runbooks, JIT admin, blacklist, USB whitelist, signals."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func

from app.ad_directory import DirectoryError, get_directory
from app.audit import append_audit_event
from app.auth import ROLE_PERMISSIONS, require_access
from app.config import get_settings
from app.database import SessionLocal
from app.models import (
    AuditEvent,
    AuthSession,
    Endpoint,
    EndpointAction,
    InventorySnapshot,
    JitAdminGrant,
    Runbook,
    SoftwareBlacklistRule,
    SoftwareItem,
    UsbWhitelistDevice,
)
from app.winrm_client import (
    USB_HWID_RE,
    WinrmError,
    manage_local_admin,
    run_allowlisted_script,
)

settings = get_settings()
router = APIRouter(prefix="/api/v1/security", tags=["security-and-compliance"])


def _sites(actor: AuthSession) -> set[str]:
    return {scope.split(":", 1)[1] for scope in actor.scopes if scope.startswith("site:")}


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _load_endpoint(session, actor: AuthSession, endpoint_id: str) -> Endpoint:
    ep = session.get(Endpoint, endpoint_id)
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")
    if ep.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope"
        )
    return ep


# -- Allowlisted PowerShell Runbooks ----------------------------------------


class RunbookCreate(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    description: str = Field(min_length=2, max_length=255)
    script_body: str = Field(min_length=4, max_length=8000)
    requires_power: bool = False


class RunbookView(BaseModel):
    id: str
    name: str
    description: str
    script_body: str
    requires_power: bool
    created_by: str
    created_at: datetime


class RunbookExecuteRequest(BaseModel):
    endpoint_ids: list[str] = Field(min_length=1)


class RunbookExecutionItem(BaseModel):
    endpoint_id: str
    hostname: str
    outcome: str
    output: str | None = None


class RunbookExecutionResult(BaseModel):
    runbook_id: str
    runbook_name: str
    batch_id: str
    succeeded: int
    failed: int
    results: list[RunbookExecutionItem]


@router.get("/runbooks", response_model=list[RunbookView])
def list_runbooks(_actor: AuthSession = Depends(require_access("endpoint.read"))) -> list[RunbookView]:
    with SessionLocal() as session:
        rows = session.query(Runbook).order_by(Runbook.name).all()
        return [
            RunbookView(
                id=r.id,
                name=r.name,
                description=r.description,
                script_body=r.script_body,
                requires_power=r.requires_power,
                created_by=r.created_by,
                created_at=_as_utc(r.created_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/runbooks", response_model=RunbookView, status_code=status.HTTP_201_CREATED)
def create_runbook(
    payload: RunbookCreate,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> RunbookView:
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        if session.query(Runbook).filter(Runbook.name == payload.name.strip()).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="A runbook with that name already exists"
            )
        rb = Runbook(
            id=str(uuid4()),
            name=payload.name.strip(),
            description=payload.description.strip(),
            script_body=payload.script_body.strip(),
            requires_power=payload.requires_power,
            created_by=actor.subject,
            created_at=now,
        )
        session.add(rb)
        session.commit()
        rb_id = rb.id
    append_audit_event(
        actor=actor,
        action="security.runbook_create",
        target_type="runbook",
        target_id=rb_id,
        outcome="succeeded",
        correlation_id=rb_id,
        details={"name": payload.name.strip()},
    )
    return RunbookView(
        id=rb_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        script_body=payload.script_body.strip(),
        requires_power=payload.requires_power,
        created_by=actor.subject,
        created_at=now,
    )


@router.delete("/runbooks/{runbook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_runbook(
    runbook_id: str,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> None:
    with SessionLocal() as session:
        rb = session.get(Runbook, runbook_id)
        if rb is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
        session.delete(rb)
        session.commit()
    append_audit_event(
        actor=actor,
        action="security.runbook_delete",
        target_type="runbook",
        target_id=runbook_id,
        outcome="succeeded",
        correlation_id=runbook_id,
    )


@router.post("/runbooks/{runbook_id}/execute", response_model=RunbookExecutionResult)
def execute_runbook(
    runbook_id: str,
    payload: RunbookExecuteRequest,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> RunbookExecutionResult:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    if len(payload.endpoint_ids) > settings.endpoint_bulk_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Runbook execution is limited to {settings.endpoint_bulk_max} endpoints",
        )
    with SessionLocal() as session:
        rb = session.get(Runbook, runbook_id)
        if rb is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
        if rb.requires_power and "endpoint.power" not in ROLE_PERMISSIONS.get(actor.role, set()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This runbook requires endpoint.power permission",
            )
        rb_name = rb.name
        script_body = rb.script_body
        endpoints = [_load_endpoint(session, actor, eid) for eid in dict.fromkeys(payload.endpoint_ids)]
        for ep in endpoints:
            session.expunge(ep)

    batch_id = str(uuid4())
    results: list[RunbookExecutionItem] = []
    succeeded = 0
    failed = 0
    for ep in endpoints:
        target_host = ep.ip_address or ep.hostname
        try:
            output = run_allowlisted_script(target_host, script_body)
            outcome = "succeeded"
            succeeded += 1
        except WinrmError as error:
            output = str(error)
            outcome = "failed"
            failed += 1
        with SessionLocal() as session:
            session.add(
                EndpointAction(
                    id=str(uuid4()),
                    endpoint_id=ep.id,
                    batch_id=batch_id,
                    actor_subject=actor.subject,
                    action=f"runbook:{rb_name[:48]}",
                    parameters={"runbook_id": runbook_id},
                    outcome=outcome,
                    output=output[:2000],
                )
            )
            session.commit()
        append_audit_event(
            actor=actor,
            action="security.runbook_execute",
            target_type="endpoint",
            target_id=ep.id,
            outcome=outcome,
            correlation_id=batch_id,
            details={"runbook": rb_name, "hostname": ep.hostname},
        )
        results.append(
            RunbookExecutionItem(
                endpoint_id=ep.id, hostname=ep.hostname, outcome=outcome, output=output
            )
        )
    return RunbookExecutionResult(
        runbook_id=runbook_id,
        runbook_name=rb_name,
        batch_id=batch_id,
        succeeded=succeeded,
        failed=failed,
        results=results,
    )


# -- Zero-Trust Just-in-Time (JIT) Expiring Local Admin ---------------------


class JitGrantCreate(BaseModel):
    endpoint_id: str = Field(min_length=1, max_length=64)
    account: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=5, max_length=255)
    duration_minutes: int = Field(default=60, ge=15, le=480)


class JitGrantView(BaseModel):
    id: str
    endpoint_id: str
    site: str
    account: str
    reason: str
    granted_by: str
    state: str
    expires_at: datetime
    revoked_at: datetime | None = None
    created_at: datetime


def _jit_view(row: JitAdminGrant) -> JitGrantView:
    return JitGrantView(
        id=row.id,
        endpoint_id=row.endpoint_id,
        site=row.site,
        account=row.account,
        reason=row.reason,
        granted_by=row.granted_by,
        state=row.state,
        expires_at=_as_utc(row.expires_at) or datetime.now(timezone.utc),
        revoked_at=_as_utc(row.revoked_at),
        created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
    )


@router.get("/jit-grants", response_model=list[JitGrantView])
def list_jit_grants(
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> list[JitGrantView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(JitAdminGrant)
            .filter(JitAdminGrant.site.in_(sites))
            .order_by(JitAdminGrant.created_at.desc())
            .limit(50)
            .all()
        )
        return [_jit_view(r) for r in rows]


@router.post("/jit-grants", response_model=JitGrantView, status_code=status.HTTP_201_CREATED)
def create_jit_grant(
    payload: JitGrantCreate,
    actor: AuthSession = Depends(require_access("endpoint.power")),
) -> JitGrantView:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        ep = _load_endpoint(session, actor, payload.endpoint_id)
        target_host = ep.ip_address or ep.hostname
        ep_site = ep.site
    try:
        manage_local_admin(target_host, "add", payload.account.strip())
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    now = datetime.now(timezone.utc)
    grant = JitAdminGrant(
        id=str(uuid4()),
        endpoint_id=payload.endpoint_id,
        site=ep_site,
        account=payload.account.strip(),
        reason=payload.reason.strip(),
        granted_by=actor.subject,
        state="active",
        expires_at=now + timedelta(minutes=payload.duration_minutes),
        created_at=now,
    )
    with SessionLocal() as session:
        session.add(grant)
        session.commit()
        view = _jit_view(grant)
    append_audit_event(
        actor=actor,
        action="security.jit_grant",
        target_type="endpoint",
        target_id=payload.endpoint_id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"account": view.account, "minutes": str(payload.duration_minutes)},
    )
    return view


@router.post("/jit-grants/{grant_id}/revoke", response_model=JitGrantView)
def revoke_jit_grant(
    grant_id: str,
    actor: AuthSession = Depends(require_access("endpoint.power")),
) -> JitGrantView:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        grant = session.get(JitAdminGrant, grant_id)
        if grant is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="JIT grant not found")
        ep = _load_endpoint(session, actor, grant.endpoint_id)
        if grant.state != "active":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="JIT grant is not active")
        target_host = ep.ip_address or ep.hostname
        account = grant.account
    try:
        manage_local_admin(target_host, "remove", account)
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    with SessionLocal() as session:
        grant = session.get(JitAdminGrant, grant_id)
        assert grant is not None
        grant.state = "revoked"
        grant.revoked_at = datetime.now(timezone.utc)
        session.commit()
        view = _jit_view(grant)
    append_audit_event(
        actor=actor,
        action="security.jit_revoke",
        target_type="endpoint",
        target_id=view.endpoint_id,
        outcome="succeeded",
        correlation_id=grant_id,
        details={"account": account},
    )
    return view


@router.post("/jit-grants/sweep-expired")
def sweep_expired_jit_grants(
    actor: AuthSession = Depends(require_access("endpoint.power")),
) -> dict[str, int]:
    now = datetime.now(timezone.utc)
    sites = _sites(actor)
    revoked = 0
    failed = 0
    with SessionLocal() as session:
        expired = (
            session.query(JitAdminGrant)
            .filter(
                JitAdminGrant.site.in_(sites),
                JitAdminGrant.state == "active",
                JitAdminGrant.expires_at <= now,
            )
            .all()
        )
        pairs = []
        for g in expired:
            ep = session.get(Endpoint, g.endpoint_id)
            if ep is not None:
                pairs.append((g.id, ep.ip_address or ep.hostname, g.account, ep.id))

    for gid, host, account, ep_id in pairs:
        try:
            manage_local_admin(host, "remove", account)
            with SessionLocal() as session:
                g = session.get(JitAdminGrant, gid)
                if g is not None:
                    g.state = "expired"
                    g.revoked_at = now
                    session.commit()
            append_audit_event(
                actor=actor,
                action="security.jit_expire",
                target_type="endpoint",
                target_id=ep_id,
                outcome="succeeded",
                correlation_id=gid,
                details={"account": account},
            )
            revoked += 1
        except WinrmError:
            failed += 1
    return {"revoked": revoked, "failed": failed}


# -- Software Blacklist & Compliance Scan -----------------------------------


class BlacklistCreate(BaseModel):
    pattern: str = Field(min_length=2, max_length=128)
    reason: str = Field(min_length=3, max_length=255)
    severity: Literal["warning", "critical"] = "warning"


class BlacklistView(BaseModel):
    id: str
    pattern: str
    reason: str
    severity: str
    created_by: str


class BlacklistViolation(BaseModel):
    endpoint_id: str
    hostname: str
    site: str
    software_name: str
    version: str | None
    matched_pattern: str
    severity: str
    reason: str


@router.get("/blacklist", response_model=list[BlacklistView])
def list_blacklist(_actor: AuthSession = Depends(require_access("endpoint.read"))) -> list[BlacklistView]:
    with SessionLocal() as session:
        rows = session.query(SoftwareBlacklistRule).order_by(SoftwareBlacklistRule.pattern).all()
        return [
            BlacklistView(
                id=r.id, pattern=r.pattern, reason=r.reason, severity=r.severity, created_by=r.created_by
            )
            for r in rows
        ]


@router.post("/blacklist", response_model=BlacklistView, status_code=status.HTTP_201_CREATED)
def create_blacklist_rule(
    payload: BlacklistCreate,
    actor: AuthSession = Depends(require_access("alert.configure")),
) -> BlacklistView:
    pattern = payload.pattern.strip()
    with SessionLocal() as session:
        if session.query(SoftwareBlacklistRule).filter(SoftwareBlacklistRule.pattern == pattern).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Blacklist pattern already exists"
            )
        rule = SoftwareBlacklistRule(
            id=str(uuid4()),
            pattern=pattern,
            reason=payload.reason.strip(),
            severity=payload.severity,
            created_by=actor.subject,
        )
        session.add(rule)
        session.commit()
        rule_id = rule.id
    append_audit_event(
        actor=actor,
        action="security.blacklist_create",
        target_type="blacklist_rule",
        target_id=rule_id,
        outcome="succeeded",
        correlation_id=rule_id,
        details={"pattern": pattern},
    )
    return BlacklistView(
        id=rule_id,
        pattern=pattern,
        reason=payload.reason.strip(),
        severity=payload.severity,
        created_by=actor.subject,
    )


@router.delete("/blacklist/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_blacklist_rule(
    rule_id: str,
    actor: AuthSession = Depends(require_access("alert.configure")),
) -> None:
    with SessionLocal() as session:
        rule = session.get(SoftwareBlacklistRule, rule_id)
        if rule is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
        session.delete(rule)
        session.commit()
    append_audit_event(
        actor=actor,
        action="security.blacklist_delete",
        target_type="blacklist_rule",
        target_id=rule_id,
        outcome="succeeded",
        correlation_id=rule_id,
    )


def _scan_blacklist_violations(session, sites: set[str]) -> list[BlacklistViolation]:
    rules = session.query(SoftwareBlacklistRule).all()
    if not rules:
        return []
    endpoints = session.query(Endpoint).filter(Endpoint.site.in_(sites)).all()
    ep_map = {ep.id: ep for ep in endpoints}
    if not ep_map:
        return []
    newest = (
        session.query(
            InventorySnapshot.endpoint_id,
            func.max(InventorySnapshot.collected_at).label("collected_at"),
        )
        .filter(InventorySnapshot.status == "succeeded")
        .group_by(InventorySnapshot.endpoint_id)
        .subquery()
    )
    snaps = (
        session.query(InventorySnapshot)
        .join(
            newest,
            and_(
                InventorySnapshot.endpoint_id == newest.c.endpoint_id,
                InventorySnapshot.collected_at == newest.c.collected_at,
            ),
        )
        .filter(InventorySnapshot.endpoint_id.in_(ep_map.keys()))
        .all()
    )
    violations: list[BlacklistViolation] = []
    for snap in snaps:
        ep = ep_map[snap.endpoint_id]
        items = session.query(SoftwareItem).filter(SoftwareItem.snapshot_id == snap.id).all()
        for item in items:
            lowered = item.name.lower()
            for rule in rules:
                if rule.pattern.lower() in lowered:
                    violations.append(
                        BlacklistViolation(
                            endpoint_id=ep.id,
                            hostname=ep.hostname,
                            site=ep.site,
                            software_name=item.name,
                            version=item.version,
                            matched_pattern=rule.pattern,
                            severity=rule.severity,
                            reason=rule.reason,
                        )
                    )
    return violations


@router.post("/blacklist/scan", response_model=list[BlacklistViolation])
def scan_blacklist(
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> list[BlacklistViolation]:
    with SessionLocal() as session:
        return _scan_blacklist_violations(session, _sites(actor))


# -- USB Hardware Whitelist -------------------------------------------------


class UsbWhitelistCreate(BaseModel):
    device_id: str = Field(min_length=4, max_length=128)
    label: str = Field(min_length=2, max_length=128)


class UsbWhitelistView(BaseModel):
    id: str
    device_id: str
    label: str
    created_by: str


@router.get("/usb-whitelist", response_model=list[UsbWhitelistView])
def list_usb_whitelist(
    _actor: AuthSession = Depends(require_access("endpoint.read")),
) -> list[UsbWhitelistView]:
    with SessionLocal() as session:
        rows = session.query(UsbWhitelistDevice).order_by(UsbWhitelistDevice.label).all()
        return [
            UsbWhitelistView(
                id=r.id, device_id=r.device_id, label=r.label, created_by=r.created_by
            )
            for r in rows
        ]


@router.post("/usb-whitelist", response_model=UsbWhitelistView, status_code=status.HTTP_201_CREATED)
def add_usb_whitelist(
    payload: UsbWhitelistCreate,
    actor: AuthSession = Depends(require_access("endpoint.power")),
) -> UsbWhitelistView:
    cleaned = payload.device_id.strip()
    if not USB_HWID_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid USB hardware ID (example: USB\\VID_1050&PID_0407)",
        )
    with SessionLocal() as session:
        if session.query(UsbWhitelistDevice).filter(UsbWhitelistDevice.device_id == cleaned).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="USB device ID already whitelisted"
            )
        row = UsbWhitelistDevice(
            id=str(uuid4()),
            device_id=cleaned,
            label=payload.label.strip(),
            created_by=actor.subject,
        )
        session.add(row)
        session.commit()
        row_id = row.id
    append_audit_event(
        actor=actor,
        action="security.usb_whitelist_add",
        target_type="usb_device",
        target_id=row_id,
        outcome="succeeded",
        correlation_id=row_id,
        details={"device_id": cleaned, "label": payload.label.strip()},
    )
    return UsbWhitelistView(
        id=row_id, device_id=cleaned, label=payload.label.strip(), created_by=actor.subject
    )


@router.delete("/usb-whitelist/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_usb_whitelist(
    item_id: str,
    actor: AuthSession = Depends(require_access("endpoint.power")),
) -> None:
    with SessionLocal() as session:
        row = session.get(UsbWhitelistDevice, item_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Whitelist item not found")
        session.delete(row)
        session.commit()


# -- AD Threat & Anomaly Signals --------------------------------------------


class ThreatSignal(BaseModel):
    code: str
    severity: Literal["info", "warning", "critical"]
    title: str
    detail: str
    count: int


@router.get("/threat-signals", response_model=list[ThreatSignal])
def get_threat_signals(
    actor: AuthSession = Depends(require_access("audit.read")),
) -> list[ThreatSignal]:
    signals: list[ThreatSignal] = []
    sites = _sites(actor)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

    try:
        counts = get_directory().summary(set(actor.scopes))
        if counts.locked_users > 0:
            signals.append(
                ThreatSignal(
                    code="ad_locked_accounts",
                    severity="warning" if counts.locked_users < 5 else "critical",
                    title="Locked Active Directory accounts",
                    detail=f"{counts.locked_users} user account(s) currently locked out in scope.",
                    count=counts.locked_users,
                )
            )
    except DirectoryError:
        pass

    with SessionLocal() as session:
        rejected_24h = (
            session.query(func.count(AuditEvent.id))
            .filter(AuditEvent.outcome == "rejected", AuditEvent.created_at >= cutoff)
            .scalar()
            or 0
        )
        if rejected_24h > 0:
            signals.append(
                ThreatSignal(
                    code="audit_rejected_actions",
                    severity="warning" if rejected_24h < 5 else "critical",
                    title="Rejected privileged attempts (24h)",
                    detail=f"{rejected_24h} privileged or out-of-scope action(s) were blocked in the last 24h.",
                    count=int(rejected_24h),
                )
            )

        quarantined_count = (
            session.query(func.count(Endpoint.id))
            .filter(Endpoint.site.in_(sites), Endpoint.quarantined.is_(True))
            .scalar()
            or 0
        )
        if quarantined_count > 0:
            signals.append(
                ThreatSignal(
                    code="quarantined_endpoints",
                    severity="critical",
                    title="Quarantined workstations",
                    detail=f"{quarantined_count} PC(s) are currently isolated in network quarantine.",
                    count=int(quarantined_count),
                )
            )

        overdue_jit = (
            session.query(func.count(JitAdminGrant.id))
            .filter(
                JitAdminGrant.site.in_(sites),
                JitAdminGrant.state == "active",
                JitAdminGrant.expires_at <= datetime.now(timezone.utc),
            )
            .scalar()
            or 0
        )
        if overdue_jit > 0:
            signals.append(
                ThreatSignal(
                    code="overdue_jit_grants",
                    severity="warning",
                    title="Expired JIT local admin grants awaiting sweep",
                    detail=f"{overdue_jit} temporary local admin grant(s) have passed expiry.",
                    count=int(overdue_jit),
                )
            )

        violations = _scan_blacklist_violations(session, sites)
        if violations:
            signals.append(
                ThreatSignal(
                    code="blacklisted_software",
                    severity="critical"
                    if any(v.severity == "critical" for v in violations)
                    else "warning",
                    title="Blacklisted software detected",
                    detail=f"{len(violations)} banned application installation(s) detected across fleet snapshots.",
                    count=len(violations),
                )
            )

    return signals
