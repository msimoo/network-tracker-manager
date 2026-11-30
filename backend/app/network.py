"""Read-only network telemetry routes.

Collection runs as a bounded poll per registered device. Reads come from the
database, so stored telemetry stays available even when a collector is
disabled; only polling needs a working collector.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func

from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.audit import append_audit_event
from app.models import AuthSession, InterfaceSample, NetworkDevice, NetworkInterface
from app.network_collect import DeviceNotFound, poll_device_now
from app.network_fixture import ensure_fixture, poll_device as poll_fixture_device
from app.network_telemetry import as_utc
from app.snmp_client import SnmpAuthorizationError, SnmpError, SnmpTimeout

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
    vendor: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=128)


class InterfaceUpdate(BaseModel):
    classification: Literal["access", "uplink", "trunk", "server", "hypervisor", "unknown"]


class PollResult(BaseModel):
    device_id: str
    collected: int
    polled_at: datetime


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
    return DeviceList(
        items=[
            DeviceSummary(
                id=device.id,
                name=device.name,
                site=device.site,
                management_address=device.management_address,
                snmp_port=device.snmp_port,
                vendor=device.vendor,
                model=device.model,
                status=device.status,
                status_detail=device.status_detail,
                collector=device.collector,
                last_polled_at=as_utc(device.last_polled_at) if device.last_polled_at else None,
                interface_count=int(counts.get(device.id, 0)),
            )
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
        device = NetworkDevice(
            id=str(uuid4()),
            name=payload.name,
            site=payload.site,
            management_address=payload.management_address,
            snmp_port=payload.snmp_port,
            vendor=payload.vendor,
            model=payload.model,
            status="enrolled",
            collector="snmp",
        )
        session.add(device)
        session.commit()
        summary = DeviceSummary(
            id=device.id,
            name=device.name,
            site=device.site,
            management_address=device.management_address,
            snmp_port=device.snmp_port,
            vendor=device.vendor,
            model=device.model,
            status=device.status,
            status_detail=None,
            collector=device.collector,
            last_polled_at=None,
            interface_count=0,
        )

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
