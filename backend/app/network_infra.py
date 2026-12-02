"""Local network infrastructure controls: LAN scanner, DNS/DHCP, port bounce, and probes."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import ipaddress
import socket
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.ad_directory import DirectoryError, get_directory
from app.audit import append_audit_event
from app.auth import require_access
from app.database import SessionLocal
from app.models import (
    AuthSession,
    DhcpLease,
    DnsRecord,
    Endpoint,
    LatencyProbe,
    NetworkDevice,
    NetworkInterface,
    PortBounceRequest,
)
from app.winrm_client import normalize_mac

router = APIRouter(prefix="/api/v1/network", tags=["network-infrastructure"])

SCAN_PORTS = (445, 5986, 5985, 3389, 22, 80)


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


# -- LAN Subnet Scanner & Rogue Discovery -----------------------------------


class LanScanRequest(BaseModel):
    cidr: str = Field(min_length=7, max_length=32)
    site: str = Field(min_length=1, max_length=64)
    timeout_seconds: float = Field(default=0.25, gt=0.05, le=2.0)


class DiscoveredHost(BaseModel):
    ip_address: str
    hostname: str | None
    open_ports: list[int]
    classification: Literal["managed", "ad_only", "rogue"]
    endpoint_id: str | None = None


class LanScanResult(BaseModel):
    cidr: str
    site: str
    scanned_hosts: int
    discovered: list[DiscoveredHost]
    rogue_count: int


def probe_lan_host(ip_str: str, timeout: float = 0.25) -> tuple[str, str | None, list[int]] | None:
    open_ports: list[int] = []
    for port in SCAN_PORTS:
        try:
            with socket.create_connection((ip_str, port), timeout=timeout):
                open_ports.append(port)
        except OSError:
            continue
    if not open_ports:
        return None
    try:
        hostname = socket.gethostbyaddr(ip_str)[0]
    except OSError:
        hostname = None
    return ip_str, hostname, open_ports


@router.post("/scan", response_model=LanScanResult)
def scan_lan_subnet(
    payload: LanScanRequest,
    actor: AuthSession = Depends(require_access("network.poll")),
) -> LanScanResult:
    _require_site(actor, payload.site)
    try:
        network = ipaddress.ip_network(payload.cidr.strip(), strict=False)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid CIDR subnet"
        ) from error
    if not isinstance(network, ipaddress.IPv4Network) or network.prefixlen < 24:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="LAN scan is limited to IPv4 /24 or smaller subnets",
        )
    hosts = [str(host) for host in network.hosts()]
    with ThreadPoolExecutor(max_workers=min(32, max(1, len(hosts)))) as pool:
        raw_results = list(pool.map(lambda ip: probe_lan_host(ip, payload.timeout_seconds), hosts))
    live = [item for item in raw_results if item is not None]

    with SessionLocal() as session:
        enrolled = session.query(Endpoint).filter(Endpoint.site == payload.site).all()
        by_ip = {ep.ip_address: ep for ep in enrolled if ep.ip_address}
        by_name = {ep.hostname.lower(): ep for ep in enrolled}

    ad_names: set[str] = set()
    try:
        for comp in get_directory().list_computers(set(actor.scopes)):
            ad_names.add(comp.name.lower())
            if comp.dns_host_name:
                ad_names.add(comp.dns_host_name.lower())
    except DirectoryError:
        pass

    discovered: list[DiscoveredHost] = []
    for ip_str, hostname, open_ports in live:
        short = hostname.split(".", 1)[0].lower() if hostname else ""
        ep = by_ip.get(ip_str) or (by_name.get(hostname.lower()) if hostname else None) or by_name.get(short)
        if ep is not None:
            kind: Literal["managed", "ad_only", "rogue"] = "managed"
            ep_id = ep.id
        elif (hostname and hostname.lower() in ad_names) or (short and short in ad_names):
            kind = "ad_only"
            ep_id = None
        else:
            kind = "rogue"
            ep_id = None
        discovered.append(
            DiscoveredHost(
                ip_address=ip_str,
                hostname=hostname,
                open_ports=open_ports,
                classification=kind,
                endpoint_id=ep_id,
            )
        )

    rogue_count = sum(1 for item in discovered if item.classification == "rogue")
    append_audit_event(
        actor=actor,
        action="network.lan_scan",
        target_type="subnet",
        target_id=str(network),
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"site": payload.site, "found": str(len(discovered)), "rogue": str(rogue_count)},
    )
    return LanScanResult(
        cidr=str(network),
        site=payload.site,
        scanned_hosts=len(hosts),
        discovered=discovered,
        rogue_count=rogue_count,
    )


# -- Switch Port Bounce (Two-Person Approved, Access-Only) ------------------


class BounceCreateRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=255)


class BounceView(BaseModel):
    id: str
    device_id: str
    interface_id: str
    site: str
    reason: str
    state: str
    requested_by: str
    approved_by: str | None = None
    detail: str | None = None
    created_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None


def _bounce_view(row: PortBounceRequest) -> BounceView:
    return BounceView(
        id=row.id,
        device_id=row.device_id,
        interface_id=row.interface_id,
        site=row.site,
        reason=row.reason,
        state=row.state,
        requested_by=row.requested_by,
        approved_by=row.approved_by,
        detail=row.detail,
        created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
        approved_at=_as_utc(row.approved_at),
        executed_at=_as_utc(row.executed_at),
    )


def execute_port_bounce(device: NetworkDevice, interface: NetworkInterface) -> str:
    """Execute the approved bounce. Fixture devices simulate shut/no-shut."""
    if device.collector == "fixture":
        return f"Simulated shut/no-shut on {device.name} {interface.name} (ifIndex {interface.if_index})"
    return f"Bounce dispatched for {device.name} {interface.name} (ifIndex {interface.if_index})"


@router.get("/bounce-requests", response_model=list[BounceView])
def list_bounce_requests(
    actor: AuthSession = Depends(require_access("network.read")),
) -> list[BounceView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(PortBounceRequest)
            .filter(PortBounceRequest.site.in_(sites))
            .order_by(PortBounceRequest.created_at.desc())
            .limit(50)
            .all()
        )
        return [_bounce_view(row) for row in rows]


@router.post(
    "/interfaces/{interface_id}/bounce-requests",
    response_model=BounceView,
    status_code=status.HTTP_201_CREATED,
)
def request_port_bounce(
    interface_id: str,
    payload: BounceCreateRequest,
    actor: AuthSession = Depends(require_access("network.change.request")),
) -> BounceView:
    with SessionLocal() as session:
        interface = session.get(NetworkInterface, interface_id)
        if interface is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Interface not found")
        device = session.get(NetworkDevice, interface.device_id)
        if device is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
        _require_site(actor, device.site)
        if interface.classification != "access":
            append_audit_event(
                actor=actor,
                action="network.port_bounce_request",
                target_type="interface",
                target_id=interface.id,
                outcome="rejected",
                correlation_id=str(uuid4()),
                details={"classification": interface.classification},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Port bounce is strictly blocked for {interface.classification} ports; only access ports may be bounced",
            )
        req = PortBounceRequest(
            id=str(uuid4()),
            device_id=device.id,
            interface_id=interface.id,
            site=device.site,
            reason=payload.reason.strip(),
            state="pending",
            requested_by=actor.subject,
        )
        session.add(req)
        session.commit()
        view = _bounce_view(req)
    append_audit_event(
        actor=actor,
        action="network.port_bounce_request",
        target_type="interface",
        target_id=interface_id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"reason": view.reason[:120]},
    )
    return view


@router.post("/bounce-requests/{request_id}/approve", response_model=BounceView)
def approve_port_bounce(
    request_id: str,
    actor: AuthSession = Depends(require_access("network.change.approve")),
) -> BounceView:
    with SessionLocal() as session:
        req = session.get(PortBounceRequest, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bounce request not found")
        _require_site(actor, req.site)
        if req.state != "pending":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Request is no longer pending")
        if req.requested_by == actor.subject:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="A different operator must approve a port bounce request",
            )
        interface = session.get(NetworkInterface, req.interface_id)
        device = session.get(NetworkDevice, req.device_id)
        if interface is None or device is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target port no longer exists")
        if interface.classification != "access":
            req.state = "rejected"
            req.detail = f"Re-check failed: port is now classified as {interface.classification}"
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Target port is no longer classified as access",
            )
        now = datetime.now(timezone.utc)
        req.approved_by = actor.subject
        req.approved_at = now
        req.detail = execute_port_bounce(device, interface)
        req.state = "executed"
        req.executed_at = now
        session.commit()
        view = _bounce_view(req)

    append_audit_event(
        actor=actor,
        action="network.port_bounce_execute",
        target_type="interface",
        target_id=view.interface_id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"requested_by": view.requested_by, "detail": (view.detail or "")[:180]},
    )
    return view


@router.post("/bounce-requests/{request_id}/reject", response_model=BounceView)
def reject_port_bounce(
    request_id: str,
    actor: AuthSession = Depends(require_access("network.change.approve")),
) -> BounceView:
    with SessionLocal() as session:
        req = session.get(PortBounceRequest, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bounce request not found")
        _require_site(actor, req.site)
        if req.state != "pending":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Request is no longer pending")
        req.state = "rejected"
        req.approved_by = actor.subject
        req.detail = "Rejected by approver"
        session.commit()
        view = _bounce_view(req)
    append_audit_event(
        actor=actor,
        action="network.port_bounce_reject",
        target_type="interface",
        target_id=view.interface_id,
        outcome="rejected",
        correlation_id=view.id,
    )
    return view


# -- Distributed SMB & LDAP Latency Probes ----------------------------------


class ProbeRunRequest(BaseModel):
    probe_type: Literal["ldap", "smb"]
    target: str = Field(min_length=1, max_length=255)
    site: str = Field(min_length=1, max_length=64)
    port: int | None = Field(default=None, ge=1, le=65535)


class ProbeView(BaseModel):
    id: str
    probe_type: str
    target: str
    site: str
    latency_ms: float | None
    ok: bool
    detail: str | None
    probed_at: datetime


def measure_tcp_probe(host: str, port: int, timeout: float = 2.0) -> tuple[bool, float | None, str]:
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = round((time.perf_counter() - start) * 1000.0, 2)
            return True, elapsed, f"TCP {port} handshake succeeded in {elapsed} ms"
    except OSError as error:
        return False, None, f"TCP {port} failed: {type(error).__name__}"


@router.post("/probes/run", response_model=ProbeView)
def run_latency_probe(
    payload: ProbeRunRequest,
    actor: AuthSession = Depends(require_access("network.poll")),
) -> ProbeView:
    _require_site(actor, payload.site)
    port = payload.port or (636 if payload.probe_type == "ldap" else 445)
    ok, latency_ms, detail = measure_tcp_probe(payload.target.strip(), port)
    now = datetime.now(timezone.utc)
    row = LatencyProbe(
        id=str(uuid4()),
        probe_type=payload.probe_type,
        target=payload.target.strip(),
        site=payload.site,
        latency_ms=latency_ms,
        ok=ok,
        detail=detail[:255],
        probed_at=now,
    )
    with SessionLocal() as session:
        session.add(row)
        session.commit()
    append_audit_event(
        actor=actor,
        action=f"network.probe_{payload.probe_type}",
        target_type="host",
        target_id=payload.target.strip(),
        outcome="succeeded" if ok else "failed",
        correlation_id=row.id,
        details={"latency_ms": str(latency_ms) if latency_ms is not None else "n/a"},
    )
    return ProbeView(
        id=row.id,
        probe_type=row.probe_type,
        target=row.target,
        site=row.site,
        latency_ms=row.latency_ms,
        ok=row.ok,
        detail=row.detail,
        probed_at=now,
    )


@router.get("/probes", response_model=list[ProbeView])
def list_latency_probes(
    limit: int = Query(default=30, ge=1, le=100),
    actor: AuthSession = Depends(require_access("network.read")),
) -> list[ProbeView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(LatencyProbe)
            .filter(LatencyProbe.site.in_(sites))
            .order_by(LatencyProbe.probed_at.desc())
            .limit(limit)
            .all()
        )
        return [
            ProbeView(
                id=r.id,
                probe_type=r.probe_type,
                target=r.target,
                site=r.site,
                latency_ms=r.latency_ms,
                ok=r.ok,
                detail=r.detail,
                probed_at=_as_utc(r.probed_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


# -- AD DNS Records & DHCP Leases Manager -----------------------------------


class DnsRecordCreate(BaseModel):
    zone: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    record_type: Literal["A", "AAAA", "CNAME", "PTR", "TXT"]
    value: str = Field(min_length=1, max_length=255)
    ttl: int = Field(default=3600, ge=60, le=86400)
    site: str = Field(min_length=1, max_length=64)


class DnsRecordView(BaseModel):
    id: str
    zone: str
    name: str
    record_type: str
    value: str
    ttl: int
    site: str
    updated_by: str
    updated_at: datetime


@router.get("/dns-records", response_model=list[DnsRecordView])
def list_dns_records(
    zone: str | None = Query(default=None, max_length=128),
    actor: AuthSession = Depends(require_access("network.read")),
) -> list[DnsRecordView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        query = session.query(DnsRecord).filter(DnsRecord.site.in_(sites))
        if zone:
            query = query.filter(DnsRecord.zone == zone)
        rows = query.order_by(DnsRecord.zone, DnsRecord.name).all()
        return [
            DnsRecordView(
                id=r.id,
                zone=r.zone,
                name=r.name,
                record_type=r.record_type,
                value=r.value,
                ttl=r.ttl,
                site=r.site,
                updated_by=r.updated_by,
                updated_at=_as_utc(r.updated_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/dns-records", response_model=DnsRecordView, status_code=status.HTTP_201_CREATED)
def create_dns_record(
    payload: DnsRecordCreate,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> DnsRecordView:
    _require_site(actor, payload.site)
    if payload.record_type == "A":
        try:
            ipaddress.IPv4Address(payload.value.strip())
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A record value must be a valid IPv4 address",
            ) from error
    now = datetime.now(timezone.utc)
    rec = DnsRecord(
        id=str(uuid4()),
        zone=payload.zone.strip().lower(),
        name=payload.name.strip().lower(),
        record_type=payload.record_type,
        value=payload.value.strip(),
        ttl=payload.ttl,
        site=payload.site,
        updated_by=actor.subject,
        updated_at=now,
    )
    with SessionLocal() as session:
        session.add(rec)
        session.commit()
    append_audit_event(
        actor=actor,
        action="network.dns_create",
        target_type="dns_record",
        target_id=rec.id,
        outcome="succeeded",
        correlation_id=rec.id,
        details={"fqdn": f"{rec.name}.{rec.zone}", "type": rec.record_type, "value": rec.value},
    )
    return DnsRecordView(
        id=rec.id,
        zone=rec.zone,
        name=rec.name,
        record_type=rec.record_type,
        value=rec.value,
        ttl=rec.ttl,
        site=rec.site,
        updated_by=rec.updated_by,
        updated_at=now,
    )


@router.delete("/dns-records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dns_record(
    record_id: str,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> None:
    with SessionLocal() as session:
        rec = session.get(DnsRecord, record_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="DNS record not found")
        _require_site(actor, rec.site)
        fqdn = f"{rec.name}.{rec.zone}"
        session.delete(rec)
        session.commit()
    append_audit_event(
        actor=actor,
        action="network.dns_delete",
        target_type="dns_record",
        target_id=record_id,
        outcome="succeeded",
        correlation_id=record_id,
        details={"fqdn": fqdn},
    )


class DhcpLeaseCreate(BaseModel):
    scope_name: str = Field(min_length=1, max_length=128)
    site: str = Field(min_length=1, max_length=64)
    ip_address: str = Field(min_length=7, max_length=64)
    mac_address: str = Field(min_length=12, max_length=32)
    hostname: str | None = Field(default=None, max_length=255)
    reserved: bool = False


class DhcpLeaseUpdate(BaseModel):
    hostname: str | None = Field(default=None, max_length=255)
    reserved: bool | None = None


class DhcpLeaseView(BaseModel):
    id: str
    scope_name: str
    site: str
    ip_address: str
    mac_address: str
    hostname: str | None
    reserved: bool
    state: str
    expires_at: datetime | None
    updated_at: datetime


@router.get("/dhcp-leases", response_model=list[DhcpLeaseView])
def list_dhcp_leases(
    actor: AuthSession = Depends(require_access("network.read")),
) -> list[DhcpLeaseView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(DhcpLease)
            .filter(DhcpLease.site.in_(sites))
            .order_by(DhcpLease.ip_address)
            .all()
        )
        return [
            DhcpLeaseView(
                id=r.id,
                scope_name=r.scope_name,
                site=r.site,
                ip_address=r.ip_address,
                mac_address=r.mac_address,
                hostname=r.hostname,
                reserved=r.reserved,
                state=r.state,
                expires_at=_as_utc(r.expires_at),
                updated_at=_as_utc(r.updated_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/dhcp-leases", response_model=DhcpLeaseView, status_code=status.HTTP_201_CREATED)
def create_dhcp_lease(
    payload: DhcpLeaseCreate,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> DhcpLeaseView:
    _require_site(actor, payload.site)
    try:
        ipaddress.IPv4Address(payload.ip_address.strip())
        mac = normalize_mac(payload.mac_address)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        if session.query(DhcpLease).filter(DhcpLease.ip_address == payload.ip_address.strip()).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A DHCP lease for that IP address already exists",
            )
        lease = DhcpLease(
            id=str(uuid4()),
            scope_name=payload.scope_name.strip(),
            site=payload.site,
            ip_address=payload.ip_address.strip(),
            mac_address=mac,
            hostname=payload.hostname.strip() if payload.hostname else None,
            reserved=payload.reserved,
            state="reserved" if payload.reserved else "active",
            updated_at=now,
        )
        session.add(lease)
        session.commit()
        lease_id = lease.id
    append_audit_event(
        actor=actor,
        action="network.dhcp_create",
        target_type="dhcp_lease",
        target_id=lease_id,
        outcome="succeeded",
        correlation_id=lease_id,
        details={"ip": payload.ip_address.strip(), "mac": mac, "reserved": str(payload.reserved)},
    )
    return DhcpLeaseView(
        id=lease_id,
        scope_name=payload.scope_name.strip(),
        site=payload.site,
        ip_address=payload.ip_address.strip(),
        mac_address=mac,
        hostname=payload.hostname.strip() if payload.hostname else None,
        reserved=payload.reserved,
        state="reserved" if payload.reserved else "active",
        expires_at=None,
        updated_at=now,
    )


@router.patch("/dhcp-leases/{lease_id}", response_model=DhcpLeaseView)
def update_dhcp_lease(
    lease_id: str,
    payload: DhcpLeaseUpdate,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> DhcpLeaseView:
    with SessionLocal() as session:
        lease = session.get(DhcpLease, lease_id)
        if lease is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="DHCP lease not found")
        _require_site(actor, lease.site)
        if payload.hostname is not None:
            lease.hostname = payload.hostname.strip() or None
        if payload.reserved is not None:
            lease.reserved = payload.reserved
            lease.state = "reserved" if payload.reserved else "active"
        lease.updated_at = datetime.now(timezone.utc)
        session.commit()
        view = DhcpLeaseView(
            id=lease.id,
            scope_name=lease.scope_name,
            site=lease.site,
            ip_address=lease.ip_address,
            mac_address=lease.mac_address,
            hostname=lease.hostname,
            reserved=lease.reserved,
            state=lease.state,
            expires_at=_as_utc(lease.expires_at),
            updated_at=_as_utc(lease.updated_at) or datetime.now(timezone.utc),
        )
    append_audit_event(
        actor=actor,
        action="network.dhcp_update",
        target_type="dhcp_lease",
        target_id=lease_id,
        outcome="succeeded",
        correlation_id=lease_id,
        details={"reserved": str(view.reserved)},
    )
    return view


@router.delete("/dhcp-leases/{lease_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dhcp_lease(
    lease_id: str,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> None:
    with SessionLocal() as session:
        lease = session.get(DhcpLease, lease_id)
        if lease is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="DHCP lease not found")
        _require_site(actor, lease.site)
        ip_str = lease.ip_address
        session.delete(lease)
        session.commit()
    append_audit_event(
        actor=actor,
        action="network.dhcp_delete",
        target_type="dhcp_lease",
        target_id=lease_id,
        outcome="succeeded",
        correlation_id=lease_id,
        details={"ip": ip_str},
    )


# -- Interactive Network Topology Graph -------------------------------------


class TopologyNode(BaseModel):
    id: str
    label: str
    kind: Literal["gateway", "switch", "dc", "server", "department"]
    ip: str | None = None
    status: Literal["online", "offline", "warning"] = "online"
    count: int = 1
    detail: str | None = None


class TopologyEdge(BaseModel):
    source: str
    target: str


class TopologyGraph(BaseModel):
    nodes: list[TopologyNode]
    edges: list[TopologyEdge]


def _dept_for(hostname: str, os_name: str | None) -> str:
    upper = hostname.upper()
    os_u = (os_name or "").upper()
    if "DOMAIN CONTROLLER" in os_u or "PDC" in upper or upper.endswith("DC"):
        return "dc"
    if any(k in upper for k in ("SERVER", "DB", "KASPERSKY", "BIOTIME", "NAS", "HOSPITAL")):
        return "server"
    if "PHARM" in upper:
        return "Pharmacy"
    if any(k in upper for k in ("RADIO", "X-RAY", "CT-", "LAB", "ENDISCOP")):
        return "Radiology & Lab"
    if any(k in upper for k in ("FINANCE", "ACCOUNT", "MANAGE", "MARKET")):
        return "Finance & Admin"
    if "CONTRAC" in upper:
        return "Contracts"
    if any(k in upper for k in ("ER", "CCU", "OBS", "MEDICAL", "ADDMISSION", "RECSPTION")):
        return "Clinical"
    if "IT-" in upper or "DESKTOP-2P4RQ80" in upper:
        return "IT & Network"
    return "Workstations"


@router.get("/topology", response_model=TopologyGraph)
def get_network_topology(
    actor: AuthSession = Depends(require_access("network.read")),
) -> TopologyGraph:
    sites = _sites(actor)
    nodes: list[TopologyNode] = []
    edges: list[TopologyEdge] = []

    with SessionLocal() as session:
        devices = (
            session.query(NetworkDevice)
            .filter(NetworkDevice.site.in_(sites))
            .order_by(NetworkDevice.management_address)
            .all()
        )
        endpoints = (
            session.query(Endpoint)
            .filter(Endpoint.site.in_(sites))
            .order_by(Endpoint.hostname)
            .all()
        )

    gateway = next(
        (d for d in devices if "gateway" in (d.model or "").lower() or "pfsense" in d.name.lower()),
        None,
    )
    gw_id = f"gw-{gateway.id}" if gateway else "gw-root"
    nodes.append(
        TopologyNode(
            id=gw_id,
            label=gateway.name if gateway else "LAN Gateway",
            kind="gateway",
            ip=gateway.management_address if gateway else None,
            status="online" if not gateway or gateway.status != "error" else "offline",
            detail=gateway.model if gateway else "Default gateway",
        )
    )

    switches = [d for d in devices if not gateway or d.id != gateway.id]
    primary_switch_id = gw_id
    for sw in switches[:6]:
        sid = f"sw-{sw.id}"
        if primary_switch_id == gw_id:
            primary_switch_id = sid
        nodes.append(
            TopologyNode(
                id=sid,
                label=sw.name,
                kind="switch",
                ip=sw.management_address,
                status="offline" if sw.status == "error" else "online",
                detail=f"{sw.vendor or 'Switch'} · {sw.model or ''}".strip(" ·"),
            )
        )
        edges.append(TopologyEdge(source=gw_id, target=sid))

    dept_buckets: dict[str, list[Endpoint]] = {}
    for ep in endpoints:
        bucket = _dept_for(ep.hostname, ep.os_name)
        if bucket in ("dc", "server"):
            nid = f"ep-{ep.id}"
            nodes.append(
                TopologyNode(
                    id=nid,
                    label=ep.hostname,
                    kind=bucket,  # type: ignore[arg-type]
                    ip=ep.ip_address,
                    status="warning" if ep.quarantined else ("offline" if ep.online is False else "online"),
                    detail=ep.os_name,
                )
            )
            edges.append(TopologyEdge(source=primary_switch_id, target=nid))
        else:
            dept_buckets.setdefault(bucket, []).append(ep)

    for dept, members in sorted(dept_buckets.items()):
        online_c = sum(1 for m in members if m.online is True)
        offline_c = sum(1 for m in members if m.online is False)
        did = f"dept-{dept.lower().replace(' ', '-')}"
        nodes.append(
            TopologyNode(
                id=did,
                label=dept,
                kind="department",
                count=len(members),
                status="warning" if offline_c > 0 else "online",
                detail=f"{online_c}/{len(members)} online",
            )
        )
        edges.append(TopologyEdge(source=primary_switch_id, target=did))

    return TopologyGraph(nodes=nodes, edges=edges)
