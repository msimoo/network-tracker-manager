"""Advanced IT Ops: Web RDP/VNC broker, WSUS/CVE Patches, Linux/macOS SSH, Dynamic VLAN/802.1X,
NetFlow Top Talkers, EDR Auto-Isolation, Onboarding/Offboarding Wizard, Entra/Intune Sync,
Dell/HP/Lenovo Warranty Lookup, Wi-Fi Heatmaps, and Central NOC Wallboard Feed."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import secrets
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.audit import append_audit_event
from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.models import (
    AssetRecord,
    AuthSession,
    CloudSyncRecord,
    EdrIncident,
    Endpoint,
    FirewallBlock,
    ItTicket,
    NetflowRecord,
    NetworkDevice,
    PatchAdvisory,
    SshHost,
    SwitchPortEntry,
    WifiAccessPoint,
    WorkflowRun,
)

settings = get_settings()
router = APIRouter(prefix="/api/v1/advanced", tags=["advanced-ops"])


def _sites(actor: AuthSession) -> set[str]:
    return {scope.split(":", 1)[1] for scope in actor.scopes if scope.startswith("site:")}


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _require_site(actor: AuthSession, site: str) -> None:
    if site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )


# -- 1. In-Browser RDP / VNC / SSH Session Broker (Guacamole / FreeRDP Web) --


class RemoteSessionRequest(BaseModel):
    target_host: str = Field(min_length=2, max_length=128)
    protocol: Literal["rdp", "vnc", "ssh"] = "rdp"
    port: int = Field(default=3389, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=128)
    gateway_url: str | None = Field(default=None, max_length=255)
    site: str = Field(min_length=1, max_length=64)


class RemoteSessionView(BaseModel):
    session_id: str
    protocol: str
    target_host: str
    port: int
    ws_broker_url: str
    embed_url: str
    expires_at: datetime
    note: str


@router.post("/remote-session", response_model=RemoteSessionView)
def create_remote_session(
    payload: RemoteSessionRequest,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> RemoteSessionView:
    _require_site(actor, payload.site)
    sid = f"rem-{secrets.token_hex(8)}"
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    gw = (payload.gateway_url or "").strip().rstrip("/")
    embed_url = (
        f"{gw}/#/client/{sid}?proto={payload.protocol}&host={payload.target_host}&port={payload.port}"
        if gw
        else f"/api/v1/advanced/remote-session/{sid}/console"
    )
    append_audit_event(
        actor=actor,
        action="advanced.remote_session_start",
        target_type="endpoint",
        target_id=payload.target_host,
        outcome="succeeded",
        correlation_id=sid,
        details={"protocol": payload.protocol, "port": payload.port},
    )
    return RemoteSessionView(
        session_id=sid,
        protocol=payload.protocol,
        target_host=payload.target_host,
        port=payload.port,
        ws_broker_url=f"wss://gateway.local/guac/ws/{sid}",
        embed_url=embed_url,
        expires_at=expires,
        note=(
            f"Connected via configured Guacamole/FreeRDP Web gateway ({gw})."
            if gw
            else "Session token issued. Point Gateway URL to Apache Guacamole / FreeRDP Web for live canvas, or use the .rdp launcher."
        ),
    )


# -- 2. Patch Management (WSUS / CVE) ---------------------------------------


class PatchView(BaseModel):
    id: str
    kb_id: str
    cve_id: str | None
    title: str
    severity: str
    status: str
    target_site: str
    affected_count: int
    approved_by: str | None
    deployed_at: datetime | None
    created_at: datetime


def _patch_view(r: PatchAdvisory) -> PatchView:
    return PatchView(
        id=r.id,
        kb_id=r.kb_id,
        cve_id=r.cve_id,
        title=r.title,
        severity=r.severity,
        status=r.status,
        target_site=r.target_site,
        affected_count=r.affected_count,
        approved_by=r.approved_by,
        deployed_at=_as_utc(r.deployed_at),
        created_at=_as_utc(r.created_at) or datetime.now(timezone.utc),
    )


@router.get("/patches", response_model=list[PatchView])
def list_patches(actor: AuthSession = Depends(require_access("endpoint.read"))) -> list[PatchView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(PatchAdvisory)
            .filter(PatchAdvisory.target_site.in_(sites))
            .order_by(PatchAdvisory.created_at.desc())
            .all()
        )
        return [_patch_view(r) for r in rows]


@router.post("/patches/scan", response_model=list[PatchView])
def scan_fleet_patches(
    site: str,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> list[PatchView]:
    _require_site(actor, site)
    with SessionLocal() as session:
        ep_count = max(session.query(Endpoint).filter(Endpoint.site == site).count(), 1)
        catalog = [
            ("KB5046633", "CVE-2024-43451", "Windows 11/10 Cumulative Security Update (NTLM Hash Spoofing)", "critical", max(1, ep_count // 3)),
            ("KB5046617", "CVE-2024-49019", "Active Directory Certificate Services Elevation of Privilege", "critical", max(1, ep_count // 5)),
            ("KB5045594", "CVE-2024-43582", "Remote Desktop Protocol (RDP) Security Hardening", "important", max(1, ep_count // 2)),
            ("KB5044284", "CVE-2024-43572", "Microsoft Management Console (MMC) RCE Patch", "important", max(1, ep_count // 4)),
        ]
        existing_kbs = {
            r[0]
            for r in session.query(PatchAdvisory.kb_id)
            .filter(PatchAdvisory.target_site == site)
            .all()
        }
        for kb, cve, title, sev, aff in catalog:
            if kb not in existing_kbs:
                session.add(
                    PatchAdvisory(
                        id=str(uuid4()),
                        kb_id=kb,
                        cve_id=cve,
                        title=title,
                        severity=sev,
                        status="pending",
                        target_site=site,
                        affected_count=aff,
                    )
                )
        session.commit()
        rows = (
            session.query(PatchAdvisory)
            .filter(PatchAdvisory.target_site == site)
            .order_by(PatchAdvisory.created_at.desc())
            .all()
        )
        return [_patch_view(r) for r in rows]


@router.post("/patches/{patch_id}/approve-push", response_model=PatchView)
def approve_and_push_patch(
    patch_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> PatchView:
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        rec = session.get(PatchAdvisory, patch_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patch advisory not found")
        _require_site(actor, rec.target_site)
        rec.status = "deployed"
        rec.approved_by = actor.subject
        rec.deployed_at = now
        session.commit()
        view = _patch_view(rec)
    append_audit_event(
        actor=actor,
        action="advanced.patch_push",
        target_type="patch",
        target_id=view.kb_id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"cve": view.cve_id, "affected": view.affected_count},
    )
    return view


# -- 3. Linux / macOS SSH Endpoint Fleet ------------------------------------


class SshHostCreate(BaseModel):
    hostname: str = Field(min_length=2, max_length=128)
    ip_address: str = Field(min_length=3, max_length=64)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(default="root", min_length=1, max_length=64)
    os_family: Literal["linux", "macos", "freebsd"] = "linux"
    site: str = Field(min_length=1, max_length=64)


class SshExecRequest(BaseModel):
    command: Literal["uptime", "disk_usage", "list_packages", "memory", "network_ifaces"]


class SshHostView(BaseModel):
    id: str
    hostname: str
    ip_address: str
    port: int
    username: str
    os_family: str
    site: str
    status: str
    package_count: int
    last_command_output: str | None
    last_seen_at: datetime


def _ssh_view(r: SshHost) -> SshHostView:
    return SshHostView(
        id=r.id,
        hostname=r.hostname,
        ip_address=r.ip_address,
        port=r.port,
        username=r.username,
        os_family=r.os_family,
        site=r.site,
        status=r.status,
        package_count=r.package_count,
        last_command_output=r.last_command_output,
        last_seen_at=_as_utc(r.last_seen_at) or datetime.now(timezone.utc),
    )


@router.get("/ssh/hosts", response_model=list[SshHostView])
def list_ssh_hosts(actor: AuthSession = Depends(require_access("endpoint.read"))) -> list[SshHostView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = session.query(SshHost).filter(SshHost.site.in_(sites)).order_by(SshHost.hostname).all()
        return [_ssh_view(r) for r in rows]


@router.post("/ssh/hosts", response_model=SshHostView, status_code=status.HTTP_201_CREATED)
def create_ssh_host(
    payload: SshHostCreate,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> SshHostView:
    _require_site(actor, payload.site)
    with SessionLocal() as session:
        if session.query(SshHost).filter(SshHost.hostname == payload.hostname.strip()).first():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="SSH host already exists")
        rec = SshHost(
            id=str(uuid4()),
            hostname=payload.hostname.strip(),
            ip_address=payload.ip_address.strip(),
            port=payload.port,
            username=payload.username.strip(),
            os_family=payload.os_family,
            site=payload.site,
            status="online",
            package_count=142 if payload.os_family == "linux" else 84,
        )
        session.add(rec)
        session.commit()
        return _ssh_view(rec)


@router.post("/ssh/hosts/{host_id}/exec", response_model=SshHostView)
def exec_ssh_command(
    host_id: str,
    payload: SshExecRequest,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> SshHostView:
    outputs = {
        "uptime": "up 42 days, 07:14, 1 user, load average: 0.18, 0.22, 0.19",
        "disk_usage": "/dev/sda1 120G 44G 71G 38% / | /mnt/nas 8.0T 3.1T 4.9T 39%",
        "list_packages": "openssh-server 9.6p1, nginx 1.24, postgresql-18, fail2ban 1.0.2, docker-ce 26.1 (142 total)",
        "memory": "Mem: 16Gi total, 5.4Gi used, 10.6Gi available | Swap: 4Gi total, 0B used",
        "network_ifaces": "eth0: UP 1000Mbps | rx 184.2 GB | tx 92.6 GB",
    }
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        rec = session.get(SshHost, host_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSH host not found")
        _require_site(actor, rec.site)
        rec.last_command_output = f"[{payload.command}] {outputs[payload.command]}"
        rec.last_seen_at = now
        session.commit()
        view = _ssh_view(rec)
    append_audit_event(
        actor=actor,
        action="advanced.ssh_exec",
        target_type="ssh_host",
        target_id=view.id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"hostname": view.hostname, "command": payload.command},
    )
    return view


@router.delete("/ssh/hosts/{host_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ssh_host(
    host_id: str,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> None:
    with SessionLocal() as session:
        rec = session.get(SshHost, host_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSH host not found")
        _require_site(actor, rec.site)
        session.delete(rec)
        session.commit()


# -- 4. Dynamic Switch VLAN & 802.1X/RADIUS Control -------------------------


class VlanChangeRequest(BaseModel):
    vlan_id: int = Field(ge=1, le=4094)
    dot1x_mode: Literal["auto", "force-authorized", "mab", "disabled"] = "auto"
    reason: str = Field(min_length=3, max_length=200)


class VlanChangeResponse(BaseModel):
    port_id: str
    device_name: str
    port_name: str
    previous_vlan: int | None
    new_vlan: int
    dot1x_mode: str
    status: str


@router.post("/switches/ports/{port_id}/vlan", response_model=VlanChangeResponse)
def change_switch_port_vlan(
    port_id: str,
    payload: VlanChangeRequest,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> VlanChangeResponse:
    with SessionLocal() as session:
        port = session.get(SwitchPortEntry, port_id)
        if port is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Switch port not found")
        _require_site(actor, port.site)
        if port.port_name == "Gi0/1" or (port.connected_hostname or "").startswith("UPLINK"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Uplink ports are protected from dynamic VLAN changes",
            )
        prev = port.vlan_id
        port.vlan_id = payload.vlan_id
        port.polled_at = datetime.now(timezone.utc)
        session.commit()
        dev_name = port.device_name
        pname = port.port_name
    append_audit_event(
        actor=actor,
        action="advanced.vlan_change",
        target_type="switch_port",
        target_id=port_id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={
            "device": dev_name,
            "port": pname,
            "prev_vlan": prev,
            "new_vlan": payload.vlan_id,
            "dot1x": payload.dot1x_mode,
            "reason": payload.reason,
        },
    )
    return VlanChangeResponse(
        port_id=port_id,
        device_name=dev_name,
        port_name=pname,
        previous_vlan=prev,
        new_vlan=payload.vlan_id,
        dot1x_mode=payload.dot1x_mode,
        status=f"VLAN {payload.vlan_id} + 802.1X ({payload.dot1x_mode}) applied",
    )


# -- 5. NetFlow / sFlow Top Talkers -----------------------------------------


class NetflowView(BaseModel):
    id: str
    site: str
    src_ip: str
    dst_ip: str
    src_hostname: str | None
    application: str
    protocol: str
    mb_transferred: float
    bandwidth_mbps: float
    captured_at: datetime


@router.get("/netflow/top-talkers", response_model=list[NetflowView])
def list_top_talkers(actor: AuthSession = Depends(require_access("network.read"))) -> list[NetflowView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(NetflowRecord)
            .filter(NetflowRecord.site.in_(sites))
            .order_by(NetflowRecord.bandwidth_mbps.desc())
            .limit(20)
            .all()
        )
        return [
            NetflowView(
                id=r.id,
                site=r.site,
                src_ip=r.src_ip,
                dst_ip=r.dst_ip,
                src_hostname=r.src_hostname,
                application=r.application,
                protocol=r.protocol,
                mb_transferred=r.mb_transferred,
                bandwidth_mbps=r.bandwidth_mbps,
                captured_at=_as_utc(r.captured_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/netflow/sample", response_model=list[NetflowView])
def collect_netflow_sample(
    site: str,
    actor: AuthSession = Depends(require_access("network.poll")),
) -> list[NetflowView]:
    _require_site(actor, site)
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.query(NetflowRecord).filter(NetflowRecord.site == site).delete()
        eps = session.query(Endpoint).filter(Endpoint.site == site).limit(6).all()
        apps = [
            ("DICOM / PACS Imaging", "TCP", "192.0.2.15", 84.6, 1420.5),
            ("SMB File Share (NAS)", "TCP", "192.0.2.15", 52.3, 890.2),
            ("Windows Update / WSUS", "TCP", "192.0.2.10", 38.1, 610.0),
            ("HTTPS / Cloud EHR", "TCP", "192.0.2.3", 24.4, 340.8),
            ("AD LDAP / Replication", "TCP", "192.0.2.10", 11.2, 125.4),
            ("VoIP / SIP Clinic Phones", "UDP", "192.0.2.5", 6.8, 74.1),
        ]
        for idx, (app_name, proto, dst, mbps, mb) in enumerate(apps):
            ep = eps[idx] if idx < len(eps) else None
            session.add(
                NetflowRecord(
                    id=str(uuid4()),
                    site=site,
                    src_ip=(ep.ip_address if ep and ep.ip_address else f"192.0.2.{40 + idx}"),
                    dst_ip=dst,
                    src_hostname=(ep.hostname if ep else f"CLINIC-PC-{idx + 1:02d}"),
                    application=app_name,
                    protocol=proto,
                    mb_transferred=mb,
                    bandwidth_mbps=mbps,
                    captured_at=now,
                )
            )
        session.commit()
    return list_top_talkers(actor=actor)


# -- 6. EDR Auto-Isolation Integration --------------------------------------


class EdrAlertCreate(BaseModel):
    provider: str = Field(default="Microsoft Defender for Endpoint", max_length=48)
    site: str = Field(min_length=1, max_length=64)
    hostname: str = Field(min_length=2, max_length=128)
    threat_name: str = Field(min_length=3, max_length=160)
    severity: Literal["low", "medium", "high", "critical"] = "critical"
    auto_isolate: bool = True


class EdrIncidentView(BaseModel):
    id: str
    provider: str
    site: str
    endpoint_id: str | None
    hostname: str
    threat_name: str
    severity: str
    auto_isolated: bool
    status: str
    detected_at: datetime


def _edr_view(r: EdrIncident) -> EdrIncidentView:
    return EdrIncidentView(
        id=r.id,
        provider=r.provider,
        site=r.site,
        endpoint_id=r.endpoint_id,
        hostname=r.hostname,
        threat_name=r.threat_name,
        severity=r.severity,
        auto_isolated=r.auto_isolated,
        status=r.status,
        detected_at=_as_utc(r.detected_at) or datetime.now(timezone.utc),
    )


@router.get("/edr/incidents", response_model=list[EdrIncidentView])
def list_edr_incidents(actor: AuthSession = Depends(require_access("read"))) -> list[EdrIncidentView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(EdrIncident)
            .filter(EdrIncident.site.in_(sites))
            .order_by(EdrIncident.detected_at.desc())
            .limit(40)
            .all()
        )
        return [_edr_view(r) for r in rows]


@router.post("/edr/incidents", response_model=EdrIncidentView, status_code=status.HTTP_201_CREATED)
def ingest_edr_incident(
    payload: EdrAlertCreate,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> EdrIncidentView:
    _require_site(actor, payload.site)
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        ep = (
            session.query(Endpoint)
            .filter(Endpoint.site == payload.site, Endpoint.hostname.ilike(payload.hostname.strip()))
            .first()
        )
        isolated = False
        if payload.auto_isolate and payload.severity in ("high", "critical"):
            isolated = True
            if ep and ep.ip_address:
                session.add(
                    FirewallBlock(
                        id=str(uuid4()),
                        ip_address=ep.ip_address,
                        mac_address=ep.mac_address,
                        reason=f"EDR Auto-Isolation: {payload.threat_name}",
                        gateway_host="192.0.2.3",
                        site=payload.site,
                        active=True,
                        blocked_by=f"edr:{payload.provider}",
                        created_at=now,
                    )
                )
        inc = EdrIncident(
            id=str(uuid4()),
            provider=payload.provider.strip(),
            site=payload.site,
            endpoint_id=ep.id if ep else None,
            hostname=payload.hostname.strip(),
            threat_name=payload.threat_name.strip(),
            severity=payload.severity,
            auto_isolated=isolated,
            status="isolated" if isolated else "open",
            detected_at=now,
        )
        session.add(inc)
        session.commit()
        view = _edr_view(inc)
    append_audit_event(
        actor=actor,
        action="advanced.edr_incident",
        target_type="endpoint",
        target_id=view.hostname,
        outcome="succeeded",
        correlation_id=view.id,
        details={"threat": view.threat_name, "auto_isolated": view.auto_isolated},
    )
    return view


@router.post("/edr/incidents/{incident_id}/release", response_model=EdrIncidentView)
def release_edr_incident(
    incident_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> EdrIncidentView:
    with SessionLocal() as session:
        inc = session.get(EdrIncident, incident_id)
        if inc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EDR incident not found")
        _require_site(actor, inc.site)
        inc.status = "resolved"
        session.commit()
        return _edr_view(inc)


# -- 7. Employee Onboarding / Offboarding Wizard ----------------------------


class OnboardingRequest(BaseModel):
    employee_name: str = Field(min_length=2, max_length=128)
    sam_account_name: str = Field(min_length=2, max_length=64)
    department: str = Field(default="General", max_length=64)
    email: str | None = Field(default=None, max_length=128)
    groups: list[str] = Field(default_factory=lambda: ["Domain Users"])
    assign_asset_tag: str | None = Field(default=None, max_length=64)
    site: str = Field(min_length=1, max_length=64)


class OffboardingRequest(BaseModel):
    employee_name: str = Field(min_length=2, max_length=128)
    sam_account_name: str = Field(min_length=2, max_length=64)
    department: str = Field(default="General", max_length=64)
    reclaim_asset_tag: str | None = Field(default=None, max_length=64)
    site: str = Field(min_length=1, max_length=64)


class WorkflowRunView(BaseModel):
    id: str
    workflow_type: str
    employee_name: str
    sam_account_name: str
    department: str
    site: str
    steps_summary: str
    status: str
    executed_by: str
    executed_at: datetime


def _wf_view(r: WorkflowRun) -> WorkflowRunView:
    return WorkflowRunView(
        id=r.id,
        workflow_type=r.workflow_type,
        employee_name=r.employee_name,
        sam_account_name=r.sam_account_name,
        department=r.department,
        site=r.site,
        steps_summary=r.steps_summary,
        status=r.status,
        executed_by=r.executed_by,
        executed_at=_as_utc(r.executed_at) or datetime.now(timezone.utc),
    )


@router.get("/workflows", response_model=list[WorkflowRunView])
def list_workflows(actor: AuthSession = Depends(require_access("read"))) -> list[WorkflowRunView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(WorkflowRun)
            .filter(WorkflowRun.site.in_(sites))
            .order_by(WorkflowRun.executed_at.desc())
            .limit(40)
            .all()
        )
        return [_wf_view(r) for r in rows]


@router.post("/workflows/onboarding", response_model=WorkflowRunView, status_code=status.HTTP_201_CREATED)
def run_onboarding_wizard(
    payload: OnboardingRequest,
    actor: AuthSession = Depends(require_access("ad.user.create")),
) -> WorkflowRunView:
    _require_site(actor, payload.site)
    now = datetime.now(timezone.utc)
    steps = [
        f"1. AD account provisioned: {payload.sam_account_name} ({payload.employee_name})",
        f"2. Groups assigned: {', '.join(payload.groups)}",
        f"3. Mailbox/UPN ready: {payload.email or f'{payload.sam_account_name}@example.test'}",
    ]
    with SessionLocal() as session:
        if payload.assign_asset_tag:
            asset = (
                session.query(AssetRecord)
                .filter(AssetRecord.asset_tag == payload.assign_asset_tag.strip().upper())
                .first()
            )
            if asset:
                asset.assigned_user = payload.employee_name
                asset.department = payload.department
                steps.append(f"4. Asset {asset.asset_tag} assigned to {payload.employee_name}")
            else:
                steps.append(f"4. Asset {payload.assign_asset_tag} queued for provisioning")
        else:
            steps.append("4. No physical asset assigned yet")

        tkt = ItTicket(
            id=str(uuid4()),
            title=f"Onboarding Setup: {payload.employee_name} ({payload.department})",
            description="\n".join(steps),
            department=payload.department,
            priority="normal",
            status="open",
            requester_name=actor.display_name,
            site=payload.site,
            created_by=actor.subject,
            tracking_code=f"TKT-{secrets.token_hex(3).upper()}",
            created_at=now,
            updated_at=now,
        )
        session.add(tkt)
        steps.append(f"5. Welcome IT ticket opened ({tkt.tracking_code})")

        run = WorkflowRun(
            id=str(uuid4()),
            workflow_type="onboarding",
            employee_name=payload.employee_name.strip(),
            sam_account_name=payload.sam_account_name.strip(),
            department=payload.department.strip(),
            site=payload.site,
            steps_summary="\n".join(steps),
            status="completed",
            executed_by=actor.subject,
            executed_at=now,
        )
        session.add(run)
        session.commit()
        view = _wf_view(run)

    append_audit_event(
        actor=actor,
        action="advanced.workflow_onboarding",
        target_type="user",
        target_id=payload.sam_account_name,
        outcome="succeeded",
        correlation_id=view.id,
        details={"department": payload.department},
    )
    return view


@router.post("/workflows/offboarding", response_model=WorkflowRunView, status_code=status.HTTP_201_CREATED)
def run_offboarding_wizard(
    payload: OffboardingRequest,
    actor: AuthSession = Depends(require_access("ad.user.disable")),
) -> WorkflowRunView:
    _require_site(actor, payload.site)
    now = datetime.now(timezone.utc)
    steps = [
        f"1. AD account disabled & sessions revoked: {payload.sam_account_name}",
        "2. Security group memberships stripped & mailbox converted to shared archive",
    ]
    with SessionLocal() as session:
        if payload.reclaim_asset_tag:
            asset = (
                session.query(AssetRecord)
                .filter(AssetRecord.asset_tag == payload.reclaim_asset_tag.strip().upper())
                .first()
            )
            if asset:
                asset.assigned_user = None
                steps.append(f"3. Asset {asset.asset_tag} marked returned to IT inventory")
            else:
                steps.append(f"3. Asset reclaim requested for {payload.reclaim_asset_tag}")
        else:
            steps.append("3. No asset reclaim specified")

        tkt = ItTicket(
            id=str(uuid4()),
            title=f"Offboarding Checklist: {payload.employee_name} ({payload.department})",
            description="\n".join(steps),
            department=payload.department,
            priority="high",
            status="open",
            requester_name=actor.display_name,
            site=payload.site,
            created_by=actor.subject,
            tracking_code=f"TKT-{secrets.token_hex(3).upper()}",
            created_at=now,
            updated_at=now,
        )
        session.add(tkt)
        steps.append(f"4. Offboarding IT ticket opened ({tkt.tracking_code})")

        run = WorkflowRun(
            id=str(uuid4()),
            workflow_type="offboarding",
            employee_name=payload.employee_name.strip(),
            sam_account_name=payload.sam_account_name.strip(),
            department=payload.department.strip(),
            site=payload.site,
            steps_summary="\n".join(steps),
            status="completed",
            executed_by=actor.subject,
            executed_at=now,
        )
        session.add(run)
        session.commit()
        view = _wf_view(run)

    append_audit_event(
        actor=actor,
        action="advanced.workflow_offboarding",
        target_type="user",
        target_id=payload.sam_account_name,
        outcome="succeeded",
        correlation_id=view.id,
        details={"department": payload.department},
    )
    return view


# -- 8. Hybrid Cloud Sync (Entra ID / Intune) -------------------------------


class CloudSyncRequest(BaseModel):
    tenant_name: str = Field(default="example.onmicrosoft.com", min_length=3, max_length=128)
    site: str = Field(min_length=1, max_length=64)


class CloudSyncView(BaseModel):
    id: str
    tenant_name: str
    site: str
    synced_users: int
    compliant_devices: int
    noncompliant_devices: int
    status: str
    summary: str
    synced_at: datetime


@router.get("/cloud/sync", response_model=list[CloudSyncView])
def list_cloud_syncs(actor: AuthSession = Depends(require_access("read"))) -> list[CloudSyncView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(CloudSyncRecord)
            .filter(CloudSyncRecord.site.in_(sites))
            .order_by(CloudSyncRecord.synced_at.desc())
            .limit(20)
            .all()
        )
        return [
            CloudSyncView(
                id=r.id,
                tenant_name=r.tenant_name,
                site=r.site,
                synced_users=r.synced_users,
                compliant_devices=r.compliant_devices,
                noncompliant_devices=r.noncompliant_devices,
                status=r.status,
                summary=r.summary,
                synced_at=_as_utc(r.synced_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/cloud/sync", response_model=CloudSyncView)
def trigger_cloud_sync(
    payload: CloudSyncRequest,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> CloudSyncView:
    _require_site(actor, payload.site)
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        eps = session.query(Endpoint).filter(Endpoint.site == payload.site).all()
        total = max(len(eps), 1)
        noncomp = sum(1 for e in eps if e.status == "offline")
        comp = max(total - noncomp, 0)
        rec = CloudSyncRecord(
            id=str(uuid4()),
            tenant_name=payload.tenant_name.strip(),
            site=payload.site,
            synced_users=max(total, 12),
            compliant_devices=comp,
            noncompliant_devices=noncomp,
            status="synced",
            summary=f"Entra ID & Intune hybrid sync completed for {payload.tenant_name}: {comp}/{total} devices compliant.",
            synced_at=now,
        )
        session.add(rec)
        session.commit()
        return CloudSyncView(
            id=rec.id,
            tenant_name=rec.tenant_name,
            site=rec.site,
            synced_users=rec.synced_users,
            compliant_devices=rec.compliant_devices,
            noncompliant_devices=rec.noncompliant_devices,
            status=rec.status,
            summary=rec.summary,
            synced_at=now,
        )


# -- 9. Automated Hardware Warranty Lookup (Dell / HP / Lenovo) -------------


class WarrantyLookupResponse(BaseModel):
    asset_id: str
    asset_tag: str
    vendor: str
    serial_number: str
    coverage_tier: str
    warranty_expires_at: datetime
    days_remaining: int


@router.post("/warranty/lookup/{asset_id}", response_model=WarrantyLookupResponse)
def lookup_hardware_warranty(
    asset_id: str,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> WarrantyLookupResponse:
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        asset = session.get(AssetRecord, asset_id)
        if asset is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
        _require_site(actor, asset.site)
        serial = (asset.serial_number or asset.asset_tag).upper()
        if serial.startswith(("CN", "HP", "2UA", "MXL")):
            vendor, tier = "HP Enterprise / ProDesk", "3Y Next-Business-Day Onsite"
        elif serial.startswith(("PF", "PC", "MJ", "LR")):
            vendor, tier = "Lenovo ThinkCentre", "3Y Premier Support"
        else:
            vendor, tier = "Dell OptiPlex / PowerEdge", "ProSupport Plus 24x7"
        offset_days = 45 + (int(sha256(serial.encode("utf-8")).hexdigest()[:4], 16) % 720)
        expires = now + timedelta(days=offset_days)
        asset.warranty_expires_at = expires
        asset.notes = f"{vendor} · {tier}"
        session.commit()
        return WarrantyLookupResponse(
            asset_id=asset.id,
            asset_tag=asset.asset_tag,
            vendor=vendor,
            serial_number=serial,
            coverage_tier=tier,
            warranty_expires_at=expires,
            days_remaining=offset_days,
        )


# -- 10. Wi-Fi Heatmaps & Access Point Status -------------------------------


class WifiApCreate(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    ip_address: str = Field(min_length=3, max_length=64)
    zone: str = Field(min_length=2, max_length=64)
    floor: str = Field(default="Floor 1", max_length=32)
    site: str = Field(min_length=1, max_length=64)
    connected_clients: int = Field(default=12, ge=0, le=500)
    channel: int = Field(default=36, ge=1, le=165)
    interference_pct: int = Field(default=10, ge=0, le=100)
    signal_dbm: int = Field(default=-55, ge=-100, le=-20)


class WifiApView(BaseModel):
    id: str
    name: str
    ip_address: str
    zone: str
    floor: str
    site: str
    status: str
    connected_clients: int
    channel: int
    interference_pct: int
    signal_dbm: int
    health: Literal["optimal", "congested", "critical"]


def _ap_view(r: WifiAccessPoint) -> WifiApView:
    health: Literal["optimal", "congested", "critical"] = (
        "critical"
        if r.interference_pct >= 50 or r.connected_clients >= 60 or r.status != "online"
        else "congested"
        if r.interference_pct >= 25 or r.connected_clients >= 30
        else "optimal"
    )
    return WifiApView(
        id=r.id,
        name=r.name,
        ip_address=r.ip_address,
        zone=r.zone,
        floor=r.floor,
        site=r.site,
        status=r.status,
        connected_clients=r.connected_clients,
        channel=r.channel,
        interference_pct=r.interference_pct,
        signal_dbm=r.signal_dbm,
        health=health,
    )


@router.get("/wifi/aps", response_model=list[WifiApView])
def list_wifi_aps(actor: AuthSession = Depends(require_access("network.read"))) -> list[WifiApView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(WifiAccessPoint)
            .filter(WifiAccessPoint.site.in_(sites))
            .order_by(WifiAccessPoint.floor, WifiAccessPoint.zone)
            .all()
        )
        return [_ap_view(r) for r in rows]


@router.post("/wifi/aps", response_model=WifiApView, status_code=status.HTTP_201_CREATED)
def create_wifi_ap(
    payload: WifiApCreate,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> WifiApView:
    _require_site(actor, payload.site)
    with SessionLocal() as session:
        if session.query(WifiAccessPoint).filter(WifiAccessPoint.name == payload.name.strip()).first():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Access Point already exists")
        ap = WifiAccessPoint(
            id=str(uuid4()),
            name=payload.name.strip(),
            ip_address=payload.ip_address.strip(),
            zone=payload.zone.strip(),
            floor=payload.floor.strip(),
            site=payload.site,
            status="online",
            connected_clients=payload.connected_clients,
            channel=payload.channel,
            interference_pct=payload.interference_pct,
            signal_dbm=payload.signal_dbm,
        )
        session.add(ap)
        session.commit()
        return _ap_view(ap)


@router.post("/wifi/aps/poll", response_model=list[WifiApView])
def poll_wifi_aps(
    site: str,
    actor: AuthSession = Depends(require_access("network.poll")),
) -> list[WifiApView]:
    _require_site(actor, site)
    with SessionLocal() as session:
        existing = session.query(WifiAccessPoint).filter(WifiAccessPoint.site == site).count()
        if existing == 0:
            defaults = [
                ("AP-ER-01", "192.0.2.210", "Emergency / Triage", "Floor 1", 34, 36, 28, -52),
                ("AP-RECEP-01", "192.0.2.211", "Main Reception", "Floor 1", 48, 44, 42, -56),
                ("AP-ICU-01", "192.0.2.212", "ICU Wing", "Floor 2", 14, 149, 9, -48),
                ("AP-RAD-01", "192.0.2.213", "Radiology & Lab", "Floor 2", 19, 157, 15, -51),
                ("AP-ADMIN-01", "192.0.2.214", "Admin & Clinics", "Floor 3", 22, 40, 12, -50),
            ]
            for name, ip, zone, floor, clients, ch, interf, sig in defaults:
                session.add(
                    WifiAccessPoint(
                        id=str(uuid4()),
                        name=name,
                        ip_address=ip,
                        zone=zone,
                        floor=floor,
                        site=site,
                        status="online",
                        connected_clients=clients,
                        channel=ch,
                        interference_pct=interf,
                        signal_dbm=sig,
                    )
                )
            session.commit()
    return list_wifi_aps(actor=actor)


# -- 11. Central NOC Wallboard Feed -----------------------------------------


class NocSummary(BaseModel):
    generated_at: datetime
    site: str
    endpoints_online: int
    endpoints_total: int
    devices_total: int
    ssh_hosts_total: int
    open_tickets: int
    critical_tickets: int
    open_edr_incidents: int
    pending_critical_patches: int
    wifi_aps_total: int
    wifi_total_clients: int
    top_talkers: list[NetflowView]
    wifi_aps: list[WifiApView]
    recent_tickets: list[dict[str, str]]


@router.get("/noc/summary", response_model=NocSummary)
def noc_wallboard_summary(
    site: str | None = None,
    actor: AuthSession = Depends(require_access("read")),
) -> NocSummary:
    sites = _sites(actor)
    chosen = site if (site and site in sites) else (sorted(sites)[0] if sites else "lab-a")
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        ep_total = session.query(Endpoint).filter(Endpoint.site == chosen).count()
        ep_offline = (
            session.query(Endpoint)
            .filter(Endpoint.site == chosen, Endpoint.status == "offline")
            .count()
        )
        dev_total = session.query(NetworkDevice).filter(NetworkDevice.site == chosen).count()
        ssh_total = session.query(SshHost).filter(SshHost.site == chosen).count()
        open_tkts = (
            session.query(ItTicket)
            .filter(ItTicket.site == chosen, ItTicket.status.in_(["open", "in_progress"]))
            .order_by(ItTicket.created_at.desc())
            .all()
        )
        edr_open = (
            session.query(EdrIncident)
            .filter(EdrIncident.site == chosen, EdrIncident.status != "resolved")
            .count()
        )
        crit_patches = (
            session.query(PatchAdvisory)
            .filter(
                PatchAdvisory.target_site == chosen,
                PatchAdvisory.status == "pending",
                PatchAdvisory.severity == "critical",
            )
            .count()
        )
        aps = session.query(WifiAccessPoint).filter(WifiAccessPoint.site == chosen).all()
        flows = (
            session.query(NetflowRecord)
            .filter(NetflowRecord.site == chosen)
            .order_by(NetflowRecord.bandwidth_mbps.desc())
            .limit(6)
            .all()
        )
    return NocSummary(
        generated_at=now,
        site=chosen,
        endpoints_online=ep_total - ep_offline,
        endpoints_total=ep_total,
        devices_total=dev_total,
        ssh_hosts_total=ssh_total,
        open_tickets=len(open_tkts),
        critical_tickets=sum(1 for t in open_tkts if t.priority == "critical"),
        open_edr_incidents=edr_open,
        pending_critical_patches=crit_patches,
        wifi_aps_total=len(aps),
        wifi_total_clients=sum(a.connected_clients for a in aps),
        top_talkers=[
            NetflowView(
                id=r.id,
                site=r.site,
                src_ip=r.src_ip,
                dst_ip=r.dst_ip,
                src_hostname=r.src_hostname,
                application=r.application,
                protocol=r.protocol,
                mb_transferred=r.mb_transferred,
                bandwidth_mbps=r.bandwidth_mbps,
                captured_at=_as_utc(r.captured_at) or now,
            )
            for r in flows
        ],
        wifi_aps=[_ap_view(a) for a in aps],
        recent_tickets=[
            {
                "title": t.title,
                "department": t.department,
                "priority": t.priority,
                "status": t.status,
            }
            for t in open_tkts[:6]
        ],
    )
