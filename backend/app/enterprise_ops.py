"""Enterprise IT ops: tickets, assets, gateway blocks, switch config backups, certs, print/SMB, DB backup, live WS."""

import asyncio
from datetime import datetime, timezone
import difflib
from hashlib import sha256
import html
import ipaddress
import json
import socket
import ssl
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from app.audit import append_audit_event
from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.models import (
    AlertRule,
    AssetRecord,
    AuthSession,
    CertMonitor,
    DhcpLease,
    DnsRecord,
    Endpoint,
    FirewallBlock,
    GpoPolicy,
    ItTicket,
    NetworkDevice,
    Runbook,
    SwitchConfigBackup,
)
from app.winrm_client import WinrmError, control_service, normalize_mac

settings = get_settings()
router = APIRouter(prefix="/api/v1/ops", tags=["enterprise-ops"])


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


# -- 1. IT Helpdesk Ticketing -----------------------------------------------


class TicketCreate(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    department: str = Field(default="General", max_length=64)
    priority: Literal["low", "normal", "high", "critical"] = "normal"
    requester_name: str = Field(min_length=2, max_length=128)
    endpoint_id: str | None = None
    site: str = Field(min_length=1, max_length=64)


class TicketUpdate(BaseModel):
    status: Literal["open", "in_progress", "resolved", "closed"] | None = None
    assigned_to: str | None = Field(default=None, max_length=128)
    priority: Literal["low", "normal", "high", "critical"] | None = None


class TicketView(BaseModel):
    id: str
    title: str
    description: str | None
    department: str
    priority: str
    status: str
    requester_name: str
    assigned_to: str | None
    endpoint_id: str | None
    site: str
    created_by: str
    created_at: datetime
    resolved_at: datetime | None = None


def _ticket_view(row: ItTicket) -> TicketView:
    return TicketView(
        id=row.id,
        title=row.title,
        description=row.description,
        department=row.department,
        priority=row.priority,
        status=row.status,
        requester_name=row.requester_name,
        assigned_to=row.assigned_to,
        endpoint_id=row.endpoint_id,
        site=row.site,
        created_by=row.created_by,
        created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
        resolved_at=_as_utc(row.resolved_at),
    )


@router.get("/tickets", response_model=list[TicketView])
def list_tickets(actor: AuthSession = Depends(require_access("read"))) -> list[TicketView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(ItTicket)
            .filter(ItTicket.site.in_(sites))
            .order_by(ItTicket.created_at.desc())
            .limit(100)
            .all()
        )
        return [_ticket_view(r) for r in rows]


@router.post("/tickets", response_model=TicketView, status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: TicketCreate,
    actor: AuthSession = Depends(require_access("read")),
) -> TicketView:
    _require_site(actor, payload.site)
    now = datetime.now(timezone.utc)
    ticket = ItTicket(
        id=str(uuid4()),
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        department=payload.department.strip(),
        priority=payload.priority,
        status="open",
        requester_name=payload.requester_name.strip(),
        endpoint_id=payload.endpoint_id,
        site=payload.site,
        created_by=actor.subject,
        created_at=now,
        updated_at=now,
    )
    with SessionLocal() as session:
        session.add(ticket)
        session.commit()
        view = _ticket_view(ticket)
    append_audit_event(
        actor=actor,
        action="ops.ticket_create",
        target_type="ticket",
        target_id=view.id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"title": view.title[:120], "department": view.department},
    )
    return view


@router.patch("/tickets/{ticket_id}", response_model=TicketView)
def update_ticket(
    ticket_id: str,
    payload: TicketUpdate,
    actor: AuthSession = Depends(require_access("read")),
) -> TicketView:
    with SessionLocal() as session:
        ticket = session.get(ItTicket, ticket_id)
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
        _require_site(actor, ticket.site)
        now = datetime.now(timezone.utc)
        if payload.status is not None:
            ticket.status = payload.status
            if payload.status in ("resolved", "closed") and ticket.resolved_at is None:
                ticket.resolved_at = now
        if payload.assigned_to is not None:
            ticket.assigned_to = payload.assigned_to.strip() or None
        if payload.priority is not None:
            ticket.priority = payload.priority
        ticket.updated_at = now
        session.commit()
        return _ticket_view(ticket)


# -- 2. IT Asset & Warranty Tracker + Printable Asset Label -----------------


class AssetCreate(BaseModel):
    asset_tag: str = Field(min_length=2, max_length=64)
    device_type: Literal["pc", "server", "switch", "printer", "ap"] = "pc"
    hostname: str = Field(min_length=1, max_length=128)
    serial_number: str | None = Field(default=None, max_length=128)
    room_location: str | None = Field(default=None, max_length=128)
    department: str = Field(default="General", max_length=64)
    assigned_user: str | None = Field(default=None, max_length=128)
    warranty_expires_at: datetime | None = None
    site: str = Field(min_length=1, max_length=64)
    notes: str | None = Field(default=None, max_length=255)


class AssetView(BaseModel):
    id: str
    asset_tag: str
    device_type: str
    hostname: str
    serial_number: str | None
    room_location: str | None
    department: str
    assigned_user: str | None
    warranty_expires_at: datetime | None
    site: str
    notes: str | None


def _asset_view(row: AssetRecord) -> AssetView:
    return AssetView(
        id=row.id,
        asset_tag=row.asset_tag,
        device_type=row.device_type,
        hostname=row.hostname,
        serial_number=row.serial_number,
        room_location=row.room_location,
        department=row.department,
        assigned_user=row.assigned_user,
        warranty_expires_at=_as_utc(row.warranty_expires_at),
        site=row.site,
        notes=row.notes,
    )


@router.get("/assets", response_model=list[AssetView])
def list_assets(actor: AuthSession = Depends(require_access("endpoint.read"))) -> list[AssetView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(AssetRecord)
            .filter(AssetRecord.site.in_(sites))
            .order_by(AssetRecord.asset_tag)
            .all()
        )
        return [_asset_view(r) for r in rows]


@router.post("/assets", response_model=AssetView, status_code=status.HTTP_201_CREATED)
def create_asset(
    payload: AssetCreate,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> AssetView:
    _require_site(actor, payload.site)
    tag = payload.asset_tag.strip().upper()
    with SessionLocal() as session:
        if session.query(AssetRecord).filter(AssetRecord.asset_tag == tag).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="An asset with that tag already exists"
            )
        rec = AssetRecord(
            id=str(uuid4()),
            asset_tag=tag,
            device_type=payload.device_type,
            hostname=payload.hostname.strip(),
            serial_number=payload.serial_number.strip() if payload.serial_number else None,
            room_location=payload.room_location.strip() if payload.room_location else None,
            department=payload.department.strip(),
            assigned_user=payload.assigned_user.strip() if payload.assigned_user else None,
            warranty_expires_at=payload.warranty_expires_at,
            site=payload.site,
            notes=payload.notes.strip() if payload.notes else None,
        )
        session.add(rec)
        session.commit()
        return _asset_view(rec)


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(
    asset_id: str,
    actor: AuthSession = Depends(require_access("endpoint.change")),
) -> None:
    with SessionLocal() as session:
        rec = session.get(AssetRecord, asset_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
        _require_site(actor, rec.site)
        session.delete(rec)
        session.commit()


@router.get("/assets/{asset_id}/label.html")
def printable_asset_label(
    asset_id: str,
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> Response:
    with SessionLocal() as session:
        rec = session.get(AssetRecord, asset_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
        _require_site(actor, rec.site)
        view = _asset_view(rec)
    digest = sha256(view.asset_tag.encode("utf-8")).hexdigest()
    bars = "".join(
        f'<rect x="{4 + i * 3}" y="4" width="{2 if int(ch, 16) % 2 == 0 else 1}" height="28" fill="#0f1c24"/>'
        for i, ch in enumerate(digest[:48])
    )
    # Deterministic QR-style visual matrix + deep-link URL for mobile scanner quick-jump
    qr_cells = []
    for row in range(11):
        for col in range(11):
            is_finder = (row < 3 and col < 3) or (row < 3 and col >= 8) or (row >= 8 and col < 3)
            bit = is_finder or ((int(digest[(row * 11 + col) % len(digest)], 16) + row + col) % 2 == 0)
            if bit:
                qr_cells.append(f'<rect x="{col * 5}" y="{row * 5}" width="5" height="5" fill="#0f1c24"/>')
    qr_svg = f'<svg width="55" height="55" viewBox="0 0 55 55">{"".join(qr_cells)}</svg>'
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>Asset Label {html.escape(view.asset_tag)}</title>
<style>body{{font-family:Segoe UI,sans-serif;margin:20px}} .card{{width:340px;border:2px solid #0f1c24;border-radius:8px;padding:12px}}
.top{{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}}
h2{{margin:0 0 4px;font-size:16px}} p{{margin:2px 0;font-size:12px}} .url{{font-size:10px;color:#52606d;margin-top:4px}} @media print{{button{{display:none}}}}</style></head>
<body><button onclick="window.print()" style="margin-bottom:12px">Print Label</button>
<div class="card"><div class="top"><div><h2>{html.escape(view.asset_tag)} · {html.escape(view.hostname)}</h2>
<p><strong>Dept:</strong> {html.escape(view.department)} · <strong>Room:</strong> {html.escape(view.room_location or '—')}</p>
<p><strong>Serial:</strong> {html.escape(view.serial_number or '—')} · <strong>User:</strong> {html.escape(view.assigned_user or '—')}</p></div>{qr_svg}</div>
<svg width="160" height="36" viewBox="0 0 160 36">{bars}</svg>
<p class="url">Scan or open: /?asset={html.escape(view.asset_tag)}</p></div></body></html>"""
    return Response(content=doc, media_type="text/html; charset=utf-8")


# -- 3. pfSense Gateway IP/MAC Blocklist ------------------------------------


class FirewallBlockCreate(BaseModel):
    ip_address: str = Field(min_length=7, max_length=64)
    mac_address: str | None = Field(default=None, max_length=32)
    reason: str = Field(min_length=4, max_length=255)
    gateway_host: str = Field(default="192.0.2.3", max_length=128)
    site: str = Field(min_length=1, max_length=64)


class FirewallBlockView(BaseModel):
    id: str
    ip_address: str
    mac_address: str | None
    reason: str
    gateway_host: str
    site: str
    active: bool
    blocked_by: str
    created_at: datetime


@router.get("/firewall-blocks", response_model=list[FirewallBlockView])
def list_firewall_blocks(
    actor: AuthSession = Depends(require_access("network.read")),
) -> list[FirewallBlockView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(FirewallBlock)
            .filter(FirewallBlock.site.in_(sites))
            .order_by(FirewallBlock.created_at.desc())
            .all()
        )
        return [
            FirewallBlockView(
                id=r.id,
                ip_address=r.ip_address,
                mac_address=r.mac_address,
                reason=r.reason,
                gateway_host=r.gateway_host,
                site=r.site,
                active=r.active,
                blocked_by=r.blocked_by,
                created_at=_as_utc(r.created_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/firewall-blocks", response_model=FirewallBlockView, status_code=status.HTTP_201_CREATED)
def create_firewall_block(
    payload: FirewallBlockCreate,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> FirewallBlockView:
    _require_site(actor, payload.site)
    try:
        ipaddress.IPv4Address(payload.ip_address.strip())
        mac = normalize_mac(payload.mac_address) if payload.mac_address else None
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    now = datetime.now(timezone.utc)
    rec = FirewallBlock(
        id=str(uuid4()),
        ip_address=payload.ip_address.strip(),
        mac_address=mac,
        reason=payload.reason.strip(),
        gateway_host=payload.gateway_host.strip(),
        site=payload.site,
        active=True,
        blocked_by=actor.subject,
        created_at=now,
    )
    with SessionLocal() as session:
        session.add(rec)
        session.commit()
        rec_id = rec.id
    append_audit_event(
        actor=actor,
        action="ops.firewall_block",
        target_type="ip",
        target_id=payload.ip_address.strip(),
        outcome="succeeded",
        correlation_id=rec_id,
        details={"gateway": payload.gateway_host.strip(), "reason": payload.reason.strip()[:120]},
    )
    return FirewallBlockView(
        id=rec_id,
        ip_address=payload.ip_address.strip(),
        mac_address=mac,
        reason=payload.reason.strip(),
        gateway_host=payload.gateway_host.strip(),
        site=payload.site,
        active=True,
        blocked_by=actor.subject,
        created_at=now,
    )


@router.post("/firewall-blocks/{block_id}/unblock", response_model=FirewallBlockView)
def unblock_firewall(
    block_id: str,
    actor: AuthSession = Depends(require_access("network.infra.manage")),
) -> FirewallBlockView:
    with SessionLocal() as session:
        rec = session.get(FirewallBlock, block_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Block entry not found")
        _require_site(actor, rec.site)
        rec.active = False
        rec.unblocked_at = datetime.now(timezone.utc)
        session.commit()
        view = FirewallBlockView(
            id=rec.id,
            ip_address=rec.ip_address,
            mac_address=rec.mac_address,
            reason=rec.reason,
            gateway_host=rec.gateway_host,
            site=rec.site,
            active=rec.active,
            blocked_by=rec.blocked_by,
            created_at=_as_utc(rec.created_at) or datetime.now(timezone.utc),
        )
    append_audit_event(
        actor=actor,
        action="ops.firewall_unblock",
        target_type="ip",
        target_id=view.ip_address,
        outcome="succeeded",
        correlation_id=block_id,
    )
    return view


# -- 4. Switch Running-Config Backup & Diff ---------------------------------


class SwitchBackupCreate(BaseModel):
    device_id: str = Field(min_length=1, max_length=36)
    config_text: str = Field(min_length=5, max_length=200_000)


class SwitchBackupView(BaseModel):
    id: str
    device_id: str
    device_name: str
    site: str
    sha256: str
    captured_by: str
    captured_at: datetime


class SwitchDiffView(BaseModel):
    device_id: str
    previous_at: datetime | None
    latest_at: datetime
    changed: bool
    diff: str


@router.get("/switch-backups", response_model=list[SwitchBackupView])
def list_switch_backups(
    actor: AuthSession = Depends(require_access("network.read")),
) -> list[SwitchBackupView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(SwitchConfigBackup)
            .filter(SwitchConfigBackup.site.in_(sites))
            .order_by(SwitchConfigBackup.captured_at.desc())
            .limit(50)
            .all()
        )
        return [
            SwitchBackupView(
                id=r.id,
                device_id=r.device_id,
                device_name=r.device_name,
                site=r.site,
                sha256=r.sha256,
                captured_by=r.captured_by,
                captured_at=_as_utc(r.captured_at) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


@router.post("/switch-backups", response_model=SwitchBackupView, status_code=status.HTTP_201_CREATED)
def create_switch_backup(
    payload: SwitchBackupCreate,
    actor: AuthSession = Depends(require_access("network.configure")),
) -> SwitchBackupView:
    with SessionLocal() as session:
        dev = session.get(NetworkDevice, payload.device_id)
        if dev is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Network device not found")
        _require_site(actor, dev.site)
        now = datetime.now(timezone.utc)
        digest = sha256(payload.config_text.encode("utf-8")).hexdigest()
        rec = SwitchConfigBackup(
            id=str(uuid4()),
            device_id=dev.id,
            device_name=dev.name,
            site=dev.site,
            config_text=payload.config_text,
            sha256=digest,
            captured_by=actor.subject,
            captured_at=now,
        )
        session.add(rec)
        session.commit()
        view = SwitchBackupView(
            id=rec.id,
            device_id=rec.device_id,
            device_name=rec.device_name,
            site=rec.site,
            sha256=rec.sha256,
            captured_by=rec.captured_by,
            captured_at=now,
        )
    append_audit_event(
        actor=actor,
        action="ops.switch_backup",
        target_type="network_device",
        target_id=view.device_id,
        outcome="succeeded",
        correlation_id=view.id,
        details={"sha256": view.sha256[:12]},
    )
    return view


@router.get("/switch-backups/{device_id}/diff", response_model=SwitchDiffView)
def diff_switch_backups(
    device_id: str,
    actor: AuthSession = Depends(require_access("network.read")),
) -> SwitchDiffView:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = (
            session.query(SwitchConfigBackup)
            .filter(SwitchConfigBackup.device_id == device_id, SwitchConfigBackup.site.in_(sites))
            .order_by(SwitchConfigBackup.captured_at.desc())
            .limit(2)
            .all()
        )
        if not rows:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No switch backups yet")
        latest = rows[0]
        if len(rows) == 1:
            return SwitchDiffView(
                device_id=device_id,
                previous_at=None,
                latest_at=_as_utc(latest.captured_at) or datetime.now(timezone.utc),
                changed=False,
                diff="Only one backup snapshot exists; capture another to compare changes.",
            )
        prev = rows[1]
        lines = list(
            difflib.unified_diff(
                prev.config_text.splitlines(),
                latest.config_text.splitlines(),
                fromfile="previous",
                tofile="latest",
                lineterm="",
            )
        )
        return SwitchDiffView(
            device_id=device_id,
            previous_at=_as_utc(prev.captured_at),
            latest_at=_as_utc(latest.captured_at) or datetime.now(timezone.utc),
            changed=bool(lines),
            diff="\n".join(lines) if lines else "No configuration changes.",
        )


# -- 5. Print Queue Purge & SMB Share Audit ---------------------------------


@router.post("/print-queue/{endpoint_id}/purge")
def purge_print_queue(
    endpoint_id: str,
    actor: AuthSession = Depends(require_access("endpoint.control")),
) -> dict[str, str]:
    if not settings.winrm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WinRM collection is not configured",
        )
    with SessionLocal() as session:
        ep = session.get(Endpoint, endpoint_id)
        if ep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")
        _require_site(actor, ep.site)
        target_host = ep.ip_address or ep.hostname
    try:
        out = control_service(target_host, "Spooler", "restart")
    except WinrmError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    append_audit_event(
        actor=actor,
        action="ops.print_queue_purge",
        target_type="endpoint",
        target_id=endpoint_id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"output": out[:120]},
    )
    return {"endpoint_id": endpoint_id, "detail": f"Print Spooler restarted ({out})"}


# -- 6. Internal SSL / LDAPS Certificate Expiry Monitor ---------------------


class CertCreate(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=443, ge=1, le=65535)
    site: str = Field(min_length=1, max_length=64)


class CertView(BaseModel):
    id: str
    host: str
    port: int
    site: str
    subject: str | None
    issuer: str | None
    expires_at: datetime | None
    days_remaining: int | None
    status: str
    last_error: str | None
    checked_at: datetime | None


def inspect_tls_cert(host: str, port: int, timeout: float = 2.5) -> tuple[str | None, str | None, datetime | None]:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
            if not cert:
                return host, "Self-signed / Unverified", None
            subj = dict(x[0] for x in cert.get("subject", ())).get("commonName") or host
            iss = dict(x[0] for x in cert.get("issuer", ())).get("commonName") or "Unknown"
            not_after = cert.get("notAfter")
            expires = (
                datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
                if not_after
                else None
            )
            return subj, iss, expires


def _cert_view(r: CertMonitor) -> CertView:
    return CertView(
        id=r.id,
        host=r.host,
        port=r.port,
        site=r.site,
        subject=r.subject,
        issuer=r.issuer,
        expires_at=_as_utc(r.expires_at),
        days_remaining=r.days_remaining,
        status=r.status,
        last_error=r.last_error,
        checked_at=_as_utc(r.checked_at),
    )


@router.get("/certs", response_model=list[CertView])
def list_certs(actor: AuthSession = Depends(require_access("network.read"))) -> list[CertView]:
    sites = _sites(actor)
    with SessionLocal() as session:
        rows = session.query(CertMonitor).filter(CertMonitor.site.in_(sites)).order_by(CertMonitor.host).all()
        return [_cert_view(r) for r in rows]


@router.post("/certs", response_model=CertView, status_code=status.HTTP_201_CREATED)
def add_cert_monitor(
    payload: CertCreate,
    actor: AuthSession = Depends(require_access("network.configure")),
) -> CertView:
    _require_site(actor, payload.site)
    rec = CertMonitor(
        id=str(uuid4()),
        host=payload.host.strip(),
        port=payload.port,
        site=payload.site,
        status="pending",
    )
    with SessionLocal() as session:
        session.add(rec)
        session.commit()
        return _cert_view(rec)


@router.post("/certs/{cert_id}/check", response_model=CertView)
def check_cert_now(
    cert_id: str,
    actor: AuthSession = Depends(require_access("network.poll")),
) -> CertView:
    with SessionLocal() as session:
        rec = session.get(CertMonitor, cert_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate monitor not found")
        _require_site(actor, rec.site)
        host, port = rec.host, rec.port

    now = datetime.now(timezone.utc)
    try:
        subject, issuer, expires_at = inspect_tls_cert(host, port)
        days = (expires_at - now).days if expires_at else None
        state = (
            "expired"
            if days is not None and days < 0
            else "expiring"
            if days is not None and days <= 30
            else "ok"
        )
        err = None
    except Exception as error:  # noqa: BLE001
        subject = issuer = None
        expires_at = None
        days = None
        state = "error"
        err = f"{type(error).__name__}"

    with SessionLocal() as session:
        rec = session.get(CertMonitor, cert_id)
        assert rec is not None
        rec.subject = subject
        rec.issuer = issuer
        rec.expires_at = expires_at
        rec.days_remaining = days
        rec.status = state
        rec.last_error = err
        rec.checked_at = now
        session.commit()
        return _cert_view(rec)


@router.delete("/certs/{cert_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cert_monitor(
    cert_id: str,
    actor: AuthSession = Depends(require_access("network.configure")),
) -> None:
    with SessionLocal() as session:
        rec = session.get(CertMonitor, cert_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate monitor not found")
        _require_site(actor, rec.site)
        session.delete(rec)
        session.commit()


# -- 7. Automated AD-NMS Configuration & Inventory Snapshot Backup ----------


@router.get("/db-backup.json")
def download_db_backup(
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> Response:
    with SessionLocal() as session:
        payload = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "exported_by": actor.subject,
            "counts": {
                "endpoints": session.query(Endpoint).count(),
                "network_devices": session.query(NetworkDevice).count(),
                "dns_records": session.query(DnsRecord).count(),
                "dhcp_leases": session.query(DhcpLease).count(),
                "gpos": session.query(GpoPolicy).count(),
                "runbooks": session.query(Runbook).count(),
                "tickets": session.query(ItTicket).count(),
                "assets": session.query(AssetRecord).count(),
                "alert_rules": session.query(AlertRule).count(),
            },
            "endpoints": [
                {"hostname": e.hostname, "site": e.site, "ip": e.ip_address, "mac": e.mac_address, "os": e.os_name}
                for e in session.query(Endpoint).all()
            ],
            "network_devices": [
                {"name": d.name, "site": d.site, "ip": d.management_address, "vendor": d.vendor, "model": d.model}
                for d in session.query(NetworkDevice).all()
            ],
            "dns_records": [
                {"zone": r.zone, "name": r.name, "type": r.record_type, "value": r.value, "ttl": r.ttl}
                for r in session.query(DnsRecord).all()
            ],
            "dhcp_leases": [
                {"ip": l.ip_address, "mac": l.mac_address, "hostname": l.hostname, "reserved": l.reserved}
                for l in session.query(DhcpLease).all()
            ],
        }
    append_audit_event(
        actor=actor,
        action="ops.db_backup",
        target_type="database",
        target_id="ad_nms",
        outcome="succeeded",
        correlation_id=str(uuid4()),
    )
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="ad-nms-backup.json"'},
    )


# -- 8. Real-Time WebSocket Live Feed ---------------------------------------


@router.websocket("/ws/live")
async def live_status_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        while True:
            with SessionLocal() as session:
                online = session.query(Endpoint).filter(Endpoint.online.is_(True)).count()
                total = session.query(Endpoint).count()
                open_tickets = session.query(ItTicket).filter(ItTicket.status == "open").count()
            await websocket.send_json(
                {
                    "type": "heartbeat",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "endpoints_online": online,
                    "endpoints_total": total,
                    "open_tickets": open_tickets,
                }
            )
            await asyncio.sleep(15)
    except WebSocketDisconnect:
        return
