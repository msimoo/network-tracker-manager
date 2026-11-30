"""Read-only network telemetry routes.

Collection runs as a bounded poll per registered device. Reads come from the
database, so stored telemetry stays available even when a collector is
disabled; only polling needs a working collector.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func

from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.audit import append_audit_event
from app.csv_export import csv_response
from app.models import (
    AuthSession,
    InterfaceSample,
    NetworkDevice,
    NetworkInterface,
    SnmpCredential,
)
from app.network_collect import DeviceNotFound, poll_device_now
from app.network_fixture import ensure_fixture, poll_device as poll_fixture_device
from app.network_telemetry import as_utc
from app.secrets import SecretBoxError, available as secrets_available, encrypt_secrets
from app.snmp_client import (
    AUTH_PROTOCOLS,
    PRIV_PROTOCOLS,
    SnmpAuthorizationError,
    SnmpError,
    SnmpTimeout,
)

settings = get_settings()
router = APIRouter(prefix="/api/v1/network", tags=["network"])


class SamplePoint(BaseModel):
    collected_at: datetime
    in_mbps: float | None
    out_mbps: float | None
    quality: str


class InterfaceSummary(BaseModel):
    id: str
    device_id: str
    name: str
    if_index: int
    description: str | None
    admin_status: str
    oper_status: str
    speed_mbps: int | None
    classification: str
    latest: SamplePoint | None = None


class DeviceSummary(BaseModel):
    id: str
    name: str
    site: str
    management_address: str
    snmp_port: int
    credential_id: str | None
    credential_name: str | None
    vendor: str | None
    model: str | None
    status: str
    status_detail: str | None
    collector: str
    last_polled_at: datetime | None
    interface_count: int


class DeviceList(BaseModel):
    items: list[DeviceSummary]


class InterfaceList(BaseModel):
    device_id: str
    items: list[InterfaceSummary]


class SampleSeries(BaseModel):
    interface_id: str
    points: list[SamplePoint]


CLASSIFICATIONS = ("access", "uplink", "trunk", "server", "hypervisor", "unknown")


class DeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    site: str = Field(min_length=1, max_length=64)
    management_address: str = Field(min_length=1, max_length=255)
    snmp_port: int = Field(default=161, ge=1, le=65535)
    credential_id: str | None = Field(default=None, max_length=36)
    vendor: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=128)


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    site: str | None = Field(default=None, min_length=1, max_length=64)
    management_address: str | None = Field(default=None, min_length=1, max_length=255)
    snmp_port: int | None = Field(default=None, ge=1, le=65535)
    credential_id: str | None = Field(default=None, max_length=36)


class CredentialCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    auth_protocol: Literal["md5", "sha", "sha224", "sha256", "sha384", "sha512"] = "sha"
    priv_protocol: Literal["des", "3des", "aes128", "aes192", "aes256"] = "aes128"
    auth_key: str = Field(min_length=8, max_length=256)
    priv_key: str = Field(min_length=8, max_length=256)


class CredentialSummary(BaseModel):
    id: str
    name: str
    username: str
    auth_protocol: str
    priv_protocol: str
    device_count: int


class CredentialList(BaseModel):
    configured: bool
    items: list[CredentialSummary]


class InterfaceUpdate(BaseModel):
    classification: Literal["access", "uplink", "trunk", "server", "hypervisor", "unknown"]


class PollResult(BaseModel):
    device_id: str
    collected: int
    polled_at: datetime


def _credential_names(session) -> dict[str, str]:
    return {row.id: row.name for row in session.query(SnmpCredential)}


def _device_summary(device: NetworkDevice, names: dict[str, str], count: int) -> DeviceSummary:
    return DeviceSummary(
        id=device.id,
        name=device.name,
        site=device.site,
        management_address=device.management_address,
        snmp_port=device.snmp_port,
        credential_id=device.credential_id,
        credential_name=names.get(device.credential_id or ""),
        vendor=device.vendor,
        model=device.model,
        status=device.status,
        status_detail=device.status_detail,
        collector=device.collector,
        last_polled_at=as_utc(device.last_polled_at) if device.last_polled_at else None,
        interface_count=count,
    )


def _point(sample: InterfaceSample) -> SamplePoint:
    return SamplePoint(
        collected_at=as_utc(sample.collected_at),
        in_mbps=sample.in_mbps,
        out_mbps=sample.out_mbps,
        quality=sample.quality,
    )


def _sites(actor: AuthSession) -> set[str]:
    return {scope.split(":", 1)[1] for scope in actor.scopes if scope.startswith("site:")}


def _prepare(session) -> None:
    if settings.fixture_mode:
        ensure_fixture(session)


def _load_device(session, actor: AuthSession, device_id: str) -> NetworkDevice:
    device = session.get(NetworkDevice, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Network device not found")
    if device.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target is outside assigned scope",
        )
    return device


def _latest_samples(session, interface_ids: list[str]) -> dict[str, SamplePoint]:
    if not interface_ids:
        return {}
    newest = (
        session.query(
            InterfaceSample.interface_id,
            func.max(InterfaceSample.collected_at).label("collected_at"),
        )
        .filter(InterfaceSample.interface_id.in_(interface_ids))
        .group_by(InterfaceSample.interface_id)
        .subquery()
    )
    rows = (
        session.query(InterfaceSample)
        .join(
            newest,
            and_(
                InterfaceSample.interface_id == newest.c.interface_id,
                InterfaceSample.collected_at == newest.c.collected_at,
            ),
        )
        .all()
    )
    return {row.interface_id: _point(row) for row in rows}


@router.get("/devices", response_model=DeviceList)
def list_devices(actor: AuthSession = Depends(require_access("network.read"))) -> DeviceList:
    sites = _sites(actor)
    with SessionLocal() as session:
        _prepare(session)
        devices = (
            session.query(NetworkDevice)
            .filter(NetworkDevice.site.in_(sites))
            .order_by(NetworkDevice.name)
            .all()
        )
        counts = dict(
            session.query(NetworkInterface.device_id, func.count(NetworkInterface.id))
            .filter(NetworkInterface.device_id.in_([device.id for device in devices]))
            .group_by(NetworkInterface.device_id)
            .all()
        )
        names = _credential_names(session)
    return DeviceList(
        items=[
            _device_summary(device, names, int(counts.get(device.id, 0)))
            for device in devices
        ]
    )


@router.get("/devices/{device_id}/interfaces", response_model=InterfaceList)
def list_interfaces(
    device_id: str,
    actor: AuthSession = Depends(require_access("network.read")),
) -> InterfaceList:
    with SessionLocal() as session:
        _prepare(session)
        device = _load_device(session, actor, device_id)
        interfaces = (
            session.query(NetworkInterface)
            .filter(NetworkInterface.device_id == device.id)
            .order_by(NetworkInterface.if_index)
            .all()
        )
        latest = _latest_samples(session, [interface.id for interface in interfaces])
        items = [
            InterfaceSummary(
                id=interface.id,
                device_id=interface.device_id,
                name=interface.name,
                if_index=interface.if_index,
                description=interface.description,
                admin_status=interface.admin_status,
                oper_status=interface.oper_status,
                speed_mbps=interface.speed_mbps,
                classification=interface.classification,
                latest=latest.get(interface.id),
            )
            for interface in interfaces
        ]
    return InterfaceList(device_id=device_id, items=items)


@router.get("/interfaces/{interface_id}/samples", response_model=SampleSeries)
def list_samples(
    interface_id: str,
    minutes: int = Query(default=60, ge=1, le=1440),
    limit: int = Query(default=600, ge=10, le=2000),
    actor: AuthSession = Depends(require_access("network.read")),
) -> SampleSeries:
    with SessionLocal() as session:
        _prepare(session)
        interface = session.get(NetworkInterface, interface_id)
        if interface is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Network interface not found"
            )
        _load_device(session, actor, interface.device_id)
        since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        rows = (
            session.query(InterfaceSample)
            .filter(
                InterfaceSample.interface_id == interface_id,
                InterfaceSample.collected_at >= since,
            )
            .order_by(InterfaceSample.collected_at.desc())
            .limit(limit)
            .all()
        )
    return SampleSeries(interface_id=interface_id, points=[_point(row) for row in reversed(rows)])


@router.get("/interfaces/{interface_id}/samples.csv")
def export_samples(
    interface_id: str,
    minutes: int = Query(default=1440, ge=1, le=1440),
    actor: AuthSession = Depends(require_access("network.read")),
) -> Response:
    """Export one interface series with its quality flags."""
    with SessionLocal() as session:
        interface = session.get(NetworkInterface, interface_id)
        if interface is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Network interface not found"
            )
        device = _load_device(session, actor, interface.device_id)
        since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        rows = (
            session.query(InterfaceSample)
            .filter(
                InterfaceSample.interface_id == interface_id,
                InterfaceSample.collected_at >= since,
            )
            .order_by(InterfaceSample.collected_at)
            .all()
        )
        name = f"{device.name}-{interface.name}".replace("/", "-")

    return csv_response(
        f"samples-{name}.csv",
        ("collected_at", "in_octets", "out_octets", "in_mbps", "out_mbps", "quality"),
        (
            (
                as_utc(row.collected_at).isoformat(),
                int(row.in_octets),
                int(row.out_octets),
                row.in_mbps,
                row.out_mbps,
                row.quality,
            )
            for row in rows
        ),
    )


@router.post("/devices", response_model=DeviceSummary, status_code=status.HTTP_201_CREATED)
def enroll_device(
    payload: DeviceCreate,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> DeviceSummary:
    if payload.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
        )
    with SessionLocal() as session:
        if session.query(NetworkDevice).filter(NetworkDevice.name == payload.name).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="A device with that name already exists"
            )
        if payload.credential_id and session.get(SnmpCredential, payload.credential_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="SNMP credential not found"
            )
        device = NetworkDevice(
            id=str(uuid4()),
            name=payload.name,
            site=payload.site,
            management_address=payload.management_address,
            snmp_port=payload.snmp_port,
            credential_id=payload.credential_id,
            vendor=payload.vendor,
            model=payload.model,
            status="enrolled",
            collector="snmp",
        )
        session.add(device)
        session.commit()
        summary = _device_summary(device, _credential_names(session), 0)

    append_audit_event(
        actor=actor,
        action="network.device.enroll",
        target_type="network_device",
        target_id=summary.id,
        outcome="succeeded",
        correlation_id=summary.id,
        details={"site": payload.site, "address": payload.management_address},
    )
    return summary


@router.patch("/devices/{device_id}", response_model=DeviceSummary)
def update_device(
    device_id: str,
    payload: DeviceUpdate,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> DeviceSummary:
    fields = payload.model_fields_set
    with SessionLocal() as session:
        device = _load_device(session, actor, device_id)

        if "site" in fields and payload.site and payload.site not in _sites(actor):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Site is outside assigned scope"
            )
        if "name" in fields and payload.name and payload.name != device.name:
            clash = (
                session.query(NetworkDevice)
                .filter(NetworkDevice.name == payload.name, NetworkDevice.id != device.id)
                .first()
            )
            if clash is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A device with that name already exists",
                )
        if "credential_id" in fields and payload.credential_id:
            if session.get(SnmpCredential, payload.credential_id) is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="SNMP credential not found"
                )

        changes: dict[str, str] = {}
        for name in ("name", "site", "management_address", "snmp_port", "credential_id"):
            if name not in fields:
                continue
            new_value = getattr(payload, name)
            current = getattr(device, name)
            if new_value != current:
                changes[name] = f"{current} -> {new_value}"
                setattr(device, name, new_value)
        session.commit()
        counts = (
            session.query(func.count(NetworkInterface.id))
            .filter(NetworkInterface.device_id == device.id)
            .scalar()
            or 0
        )
        summary = _device_summary(device, _credential_names(session), int(counts))

    if changes:
        append_audit_event(
            actor=actor,
            action="network.device.update",
            target_type="network_device",
            target_id=device_id,
            outcome="succeeded",
            correlation_id=device_id,
            details=changes,
        )
    return summary


@router.get("/credentials", response_model=CredentialList)
def list_credentials(
    actor: AuthSession = Depends(require_access("network.read")),
) -> CredentialList:
    with SessionLocal() as session:
        rows = session.query(SnmpCredential).order_by(SnmpCredential.name).all()
        usage = dict(
            session.query(NetworkDevice.credential_id, func.count(NetworkDevice.id))
            .filter(NetworkDevice.credential_id.isnot(None))
            .group_by(NetworkDevice.credential_id)
            .all()
        )
    return CredentialList(
        configured=secrets_available(settings),
        items=[
            CredentialSummary(
                id=row.id,
                name=row.name,
                username=row.username,
                auth_protocol=row.auth_protocol,
                priv_protocol=row.priv_protocol,
                device_count=int(usage.get(row.id, 0)),
            )
            for row in rows
        ],
    )


@router.post("/credentials", response_model=CredentialSummary, status_code=status.HTTP_201_CREATED)
def create_credential(
    payload: CredentialCreate,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> CredentialSummary:
    if payload.auth_protocol not in AUTH_PROTOCOLS or payload.priv_protocol not in PRIV_PROTOCOLS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported SNMP security protocol",
        )
    try:
        token = encrypt_secrets(
            settings, {"auth_key": payload.auth_key, "priv_key": payload.priv_key}
        )
    except SecretBoxError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Credential storage is not configured: {error}",
        ) from error

    with SessionLocal() as session:
        if session.query(SnmpCredential).filter(SnmpCredential.name == payload.name).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="A credential with that name exists"
            )
        credential = SnmpCredential(
            id=str(uuid4()),
            name=payload.name,
            username=payload.username,
            auth_protocol=payload.auth_protocol,
            priv_protocol=payload.priv_protocol,
            secret_token=token,
        )
        session.add(credential)
        session.commit()
        summary = CredentialSummary(
            id=credential.id,
            name=credential.name,
            username=credential.username,
            auth_protocol=credential.auth_protocol,
            priv_protocol=credential.priv_protocol,
            device_count=0,
        )

    append_audit_event(
        actor=actor,
        action="network.credential.create",
        target_type="snmp_credential",
        target_id=summary.id,
        outcome="succeeded",
        correlation_id=summary.id,
        # Never record key material, not even a fingerprint of it.
        details={"username": payload.username, "auth": payload.auth_protocol, "priv": payload.priv_protocol},
    )
    return summary


@router.delete("/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_credential(
    credential_id: str,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> None:
    with SessionLocal() as session:
        credential = session.get(SnmpCredential, credential_id)
        if credential is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="SNMP credential not found"
            )
        in_use = (
            session.query(func.count(NetworkDevice.id))
            .filter(NetworkDevice.credential_id == credential_id)
            .scalar()
            or 0
        )
        if in_use:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{in_use} device(s) still use this credential",
            )
        name = credential.name
        session.delete(credential)
        session.commit()

    append_audit_event(
        actor=actor,
        action="network.credential.delete",
        target_type="snmp_credential",
        target_id=credential_id,
        outcome="succeeded",
        correlation_id=credential_id,
        details={"name": name},
    )


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_device(
    device_id: str,
    actor: AuthSession = Depends(require_access("platform.configure")),
) -> None:
    with SessionLocal() as session:
        device = _load_device(session, actor, device_id)
        interface_ids = [
            row[0]
            for row in session.query(NetworkInterface.id).filter(
                NetworkInterface.device_id == device.id
            )
        ]
        if interface_ids:
            session.query(InterfaceSample).filter(
                InterfaceSample.interface_id.in_(interface_ids)
            ).delete(synchronize_session=False)
        session.query(NetworkInterface).filter(
            NetworkInterface.device_id == device.id
        ).delete(synchronize_session=False)
        session.delete(device)
        session.commit()

    append_audit_event(
        actor=actor,
        action="network.device.remove",
        target_type="network_device",
        target_id=device_id,
        outcome="succeeded",
        correlation_id=device_id,
    )


@router.patch("/interfaces/{interface_id}", response_model=InterfaceSummary)
def set_interface_classification(
    interface_id: str,
    payload: InterfaceUpdate,
    actor: AuthSession = Depends(require_access("network.configure")),
) -> InterfaceSummary:
    with SessionLocal() as session:
        interface = session.get(NetworkInterface, interface_id)
        if interface is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Network interface not found"
            )
        _load_device(session, actor, interface.device_id)
        previous = interface.classification
        interface.classification = payload.classification
        session.commit()
        latest = _latest_samples(session, [interface.id]).get(interface.id)
        summary = InterfaceSummary(
            id=interface.id,
            device_id=interface.device_id,
            name=interface.name,
            if_index=interface.if_index,
            description=interface.description,
            admin_status=interface.admin_status,
            oper_status=interface.oper_status,
            speed_mbps=interface.speed_mbps,
            classification=interface.classification,
            latest=latest,
        )

    append_audit_event(
        actor=actor,
        action="network.interface.classify",
        target_type="network_interface",
        target_id=interface_id,
        outcome="succeeded",
        correlation_id=interface_id,
        details={"from": previous, "to": payload.classification},
    )
    return summary


@router.post("/devices/{device_id}/poll", response_model=PollResult)
def poll_now(
    device_id: str,
    actor: AuthSession = Depends(require_access("network.poll")),
) -> PollResult:
    with SessionLocal() as session:
        _prepare(session)
        device = _load_device(session, actor, device_id)
        collector = device.collector

    if collector == "fixture":
        if not settings.fixture_mode:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Fixture collection is not available",
            )
        with SessionLocal() as session:
            collected = poll_fixture_device(session, device_id)
            polled = session.get(NetworkDevice, device_id)
            polled_at = (
                as_utc(polled.last_polled_at)
                if polled is not None and polled.last_polled_at
                else datetime.now(timezone.utc)
            )
        return PollResult(device_id=device_id, collected=collected, polled_at=polled_at)

    if not settings.snmp_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SNMP collection is not configured",
        )

    try:
        collected = poll_device_now(device_id)
    except DeviceNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except SnmpTimeout as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(error)
        ) from error
    except SnmpAuthorizationError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    except SnmpError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    return PollResult(device_id=device_id, collected=collected, polled_at=datetime.now(timezone.utc))
