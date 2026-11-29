"""Deterministic fixture network used until SNMP collection is available.

The seeded history deliberately includes a collection gap and an agent restart
so the chart and quality flags can be reviewed without lab hardware.
"""

from datetime import datetime, timedelta, timezone
from math import sin

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import InterfaceSample, NetworkDevice, NetworkInterface
from app.network_telemetry import CounterReading, as_utc, ingest_samples

POLL_INTERVAL_SECONDS = 60
HISTORY_POINTS = 40
GAP_START = 20
GAP_LENGTH = 6
RESET_INDEX = 30

FIXTURE_DEVICES = (
    {
        "id": "10000000-0000-0000-0000-000000000001",
        "name": "LAB-CORE-01",
        "site": "lab-a",
        "management_address": "10.20.0.11",
        "vendor": "Cisco",
        "model": "Catalyst 9300",
    },
    {
        "id": "10000000-0000-0000-0000-000000000002",
        "name": "LAB-ACCESS-02",
        "site": "lab-b",
        "management_address": "10.30.0.12",
        "vendor": "Aruba",
        "model": "CX 6300",
    },
)

FIXTURE_INTERFACES = (
    {
        "id": "20000000-0000-0000-0000-000000000001",
        "device_id": "10000000-0000-0000-0000-000000000001",
        "if_index": 1,
        "name": "Gi1/0/1",
        "description": "Desk port 101",
        "speed_mbps": 1000,
        "classification": "access",
        "base_mbps": 14.5,
        "amplitude_mbps": 6.0,
    },
    {
        "id": "20000000-0000-0000-0000-000000000002",
        "device_id": "10000000-0000-0000-0000-000000000001",
        "if_index": 2,
        "name": "Gi1/0/2",
        "description": "Desk port 102",
        "speed_mbps": 1000,
        "classification": "access",
        "base_mbps": 3.2,
        "amplitude_mbps": 1.4,
    },
    {
        "id": "20000000-0000-0000-0000-000000000003",
        "device_id": "10000000-0000-0000-0000-000000000001",
        "if_index": 48,
        "name": "Gi1/0/48",
        "description": "Uplink to distribution",
        "speed_mbps": 10000,
        "classification": "uplink",
        "base_mbps": 180.0,
        "amplitude_mbps": 40.0,
    },
    {
        "id": "20000000-0000-0000-0000-000000000004",
        "device_id": "10000000-0000-0000-0000-000000000002",
        "if_index": 1,
        "name": "Gi0/1",
        "description": "Warehouse desk",
        "speed_mbps": 1000,
        "classification": "access",
        "base_mbps": 6.8,
        "amplitude_mbps": 2.5,
    },
    {
        "id": "20000000-0000-0000-0000-000000000005",
        "device_id": "10000000-0000-0000-0000-000000000002",
        "if_index": 2,
        "name": "Gi0/2",
        "description": "Meeting room",
        "speed_mbps": 1000,
        "classification": "access",
        "base_mbps": 0.9,
        "amplitude_mbps": 0.4,
    },
    {
        "id": "20000000-0000-0000-0000-000000000006",
        "device_id": "10000000-0000-0000-0000-000000000002",
        "if_index": 24,
        "name": "Gi0/24",
        "description": "Hypervisor host",
        "speed_mbps": 10000,
        "classification": "hypervisor",
        "base_mbps": 22.4,
        "amplitude_mbps": 8.0,
    },
)


def _rate_at(interface: dict[str, object], index: int) -> float:
    base = float(interface["base_mbps"])
    amplitude = float(interface["amplitude_mbps"])
    return round(base + amplitude * sin(index / 3.5) + amplitude * 0.2 * sin(index / 1.3), 3)


def _history(interface: dict[str, object], now: datetime) -> list[CounterReading]:
    interval = POLL_INTERVAL_SECONDS
    in_octets = 5_000_000_000_000
    out_octets = 900_000_000_000
    uptime = 900_000
    readings: list[CounterReading] = []

    for index in range(HISTORY_POINTS):
        if GAP_START <= index < GAP_START + GAP_LENGTH:
            continue
        observed_at = now - timedelta(seconds=interval * (HISTORY_POINTS - index))
        if index == RESET_INDEX:
            in_octets = 100_000
            out_octets = 20_000
            uptime = 45
        else:
            in_octets += int(_rate_at(interface, index) * 1_000_000 / 8 * interval)
            out_octets += int(_rate_at(interface, index) * 0.4 * 1_000_000 / 8 * interval)
            uptime += interval
        readings.append(
            CounterReading(
                observed_at=observed_at,
                in_octets=in_octets,
                out_octets=out_octets,
                uptime_seconds=uptime,
            )
        )
    return readings


def ensure_fixture(session: Session) -> None:
    """Seed devices, interfaces, and history once."""
    if session.query(NetworkDevice.id).first() is not None:
        return

    try:
        for device in FIXTURE_DEVICES:
            session.add(NetworkDevice(status="enrolled", collector="fixture", **device))
        session.flush()

        now = datetime.now(timezone.utc).replace(microsecond=0)
        for interface in FIXTURE_INTERFACES:
            session.add(
                NetworkInterface(
                    id=interface["id"],
                    device_id=interface["device_id"],
                    if_index=interface["if_index"],
                    name=interface["name"],
                    description=interface["description"],
                    admin_status="up",
                    oper_status="up",
                    speed_mbps=interface["speed_mbps"],
                    classification=interface["classification"],
                )
            )
            session.flush()
            ingest_samples(session, str(interface["id"]), _history(interface, now))
        session.commit()
    except IntegrityError:
        # A concurrent request seeded first; its rows are authoritative.
        session.rollback()


def poll_device(session: Session, device_id: str) -> int:
    """Append one simulated poll for every interface on the device."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    interfaces = (
        session.query(NetworkInterface)
        .filter(NetworkInterface.device_id == device_id)
        .all()
    )
    collected = 0
    for interface in interfaces:
        fixture = next(item for item in FIXTURE_INTERFACES if item["id"] == interface.id)
        previous = (
            session.query(InterfaceSample)
            .filter(InterfaceSample.interface_id == interface.id)
            .order_by(InterfaceSample.collected_at.desc())
            .first()
        )
        if previous is None:
            continue
        elapsed = (now - as_utc(previous.collected_at)).total_seconds()
        if elapsed <= 0:
            continue
        index = int(now.timestamp() // POLL_INTERVAL_SECONDS)
        in_delta = int(_rate_at(fixture, index) * 1_000_000 / 8 * elapsed)
        out_delta = int(_rate_at(fixture, index) * 0.4 * 1_000_000 / 8 * elapsed)
        result = ingest_samples(
            session,
            interface.id,
            [
                CounterReading(
                    observed_at=now,
                    in_octets=int(previous.in_octets) + in_delta,
                    out_octets=int(previous.out_octets) + out_delta,
                    uptime_seconds=(previous.uptime_seconds or 0) + int(elapsed),
                )
            ],
        )
        collected += result.inserted

    device = session.get(NetworkDevice, device_id)
    if device is not None:
        device.last_polled_at = now
    session.commit()
    return collected
