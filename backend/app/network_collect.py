"""Persist SNMP snapshots and orchestrate a single device poll."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.models import NetworkDevice, NetworkInterface
from app.network_telemetry import CounterReading, ingest_samples
from app.snmp_client import DeviceSnapshot, SnmpError, collect_device, credentials_from_settings


class DeviceNotFound(Exception):
    pass


def store_snapshot(
    session: Session,
    device: NetworkDevice,
    snapshot: DeviceSnapshot,
    collected_at: datetime | None = None,
) -> int:
    """Upsert discovered interfaces and append one sample each.

    Interface identity is the SNMP ``ifIndex``. Classification is left alone on
    update: it is an operator decision, not something discovery may overwrite.
    """
    observed_at = collected_at or datetime.now(timezone.utc).replace(microsecond=0)
    existing = {
        row.if_index: row
        for row in session.query(NetworkInterface).filter(NetworkInterface.device_id == device.id)
    }

    collected = 0
    for item in snapshot.interfaces:
        row = existing.get(item.if_index)
        if row is None:
            row = NetworkInterface(
                id=str(uuid4()),
                device_id=device.id,
                if_index=item.if_index,
                name=item.name,
                classification="unknown",
            )
            session.add(row)
            session.flush()

        row.name = item.name
        row.description = item.description
        row.admin_status = item.admin_status
        row.oper_status = item.oper_status
        row.speed_mbps = item.speed_mbps

        ingest_samples(
            session,
            row.id,
            [
                CounterReading(
                    observed_at=observed_at,
                    in_octets=item.in_octets,
                    out_octets=item.out_octets,
                    uptime_seconds=snapshot.uptime_seconds,
                )
            ],
        )
        collected += 1

    device.last_polled_at = observed_at
    device.status = "ok"
    device.status_detail = None
    session.commit()
    return collected


def _mark_failed(device_id: str, message: str) -> None:
    with SessionLocal() as session:
        device = session.get(NetworkDevice, device_id)
        if device is not None:
            device.status = "error"
            device.status_detail = message[:255]
            session.commit()


def poll_device_now(device_id: str) -> int:
    """Collect one device over SNMPv3 and store the result.

    The connection is released while the network call runs, so a slow or
    unreachable device cannot pin a database session.
    """
    credentials = credentials_from_settings(get_settings())

    with SessionLocal() as session:
        device = session.get(NetworkDevice, device_id)
        if device is None:
            raise DeviceNotFound("Network device not found")
        address, port = device.management_address, device.snmp_port

    try:
        snapshot = collect_device(address, port, credentials)
    except SnmpError as error:
        _mark_failed(device_id, str(error))
        raise

    with SessionLocal() as session:
        device = session.get(NetworkDevice, device_id)
        if device is None:
            raise DeviceNotFound("Network device not found")
        return store_snapshot(session, device, snapshot)
