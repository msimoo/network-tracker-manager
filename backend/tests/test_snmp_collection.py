import asyncio
import socket
from datetime import datetime, timedelta, timezone

from app.database import Base, SessionLocal, engine
from app.models import InterfaceSample, NetworkDevice, NetworkInterface
from app.network_collect import store_snapshot
from app.snmp_client import (
    DeviceSnapshot,
    InterfaceSnapshot,
    SnmpAuthorizationError,
    SnmpCredentials,
    SnmpError,
    SnmpTimeout,
    collect_async,
)
from scripts.snmp_simulator import SimulatedSwitch

AUTH_KEY = "authkey12345"
PRIV_KEY = "privkey12345"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    with SessionLocal() as session:
        session.query(InterfaceSample).delete()
        session.query(NetworkInterface).delete()
        session.query(NetworkDevice).delete()
        session.commit()


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def credentials(**overrides) -> SnmpCredentials:
    values = {
        "username": "adnms-probe",
        "auth_key": AUTH_KEY,
        "priv_key": PRIV_KEY,
        "timeout": 2.0,
        "retries": 0,
    }
    values.update(overrides)
    return SnmpCredentials(**values)


def test_collects_interfaces_from_a_live_snmpv3_agent() -> None:
    port = free_udp_port()

    async def scenario() -> DeviceSnapshot:
        switch = SimulatedSwitch(port=port, auth_key=AUTH_KEY, priv_key=PRIV_KEY)
        await switch.start()
        try:
            await asyncio.sleep(0.3)
            return await collect_async("127.0.0.1", port, credentials())
        finally:
            switch.stop()

    snapshot = asyncio.run(scenario())

    assert snapshot.uptime_seconds is not None
    assert [item.if_index for item in snapshot.interfaces] == [1, 2, 48]
    uplink = snapshot.interfaces[2]
    assert uplink.name == "Gi1/0/48"
    assert uplink.speed_mbps == 10000
    assert uplink.admin_status == "up"
    assert uplink.oper_status == "up"
    # Counters start above 2**32 so a 32-bit read would be visibly wrong.
    assert uplink.in_octets > 5_000_000_000_000
    assert uplink.out_octets > 900_000_000_000


def test_counters_advance_between_polls() -> None:
    port = free_udp_port()

    async def scenario() -> tuple[DeviceSnapshot, DeviceSnapshot]:
        switch = SimulatedSwitch(port=port, auth_key=AUTH_KEY, priv_key=PRIV_KEY)
        await switch.start()
        try:
            first = await collect_async("127.0.0.1", port, credentials())
            await asyncio.sleep(1.2)
            second = await collect_async("127.0.0.1", port, credentials())
            return first, second
        finally:
            switch.stop()

    first, second = asyncio.run(scenario())

    before = {item.if_index: item for item in first.interfaces}
    after = {item.if_index: item for item in second.interfaces}
    assert after[48].in_octets > before[48].in_octets
    assert after[48].out_octets > before[48].out_octets


def test_rejects_wrong_credentials() -> None:
    port = free_udp_port()

    async def scenario() -> Exception:
        switch = SimulatedSwitch(port=port, auth_key=AUTH_KEY, priv_key=PRIV_KEY)
        await switch.start()
        try:
            await asyncio.sleep(0.3)
            await collect_async("127.0.0.1", port, credentials(auth_key="wrong-auth-key", timeout=1.0))
        except Exception as error:  # noqa: BLE001 - asserted below
            return error
        finally:
            switch.stop()
        raise AssertionError("collection unexpectedly succeeded")

    error = asyncio.run(scenario())

    assert isinstance(error, (SnmpAuthorizationError, SnmpTimeout, SnmpError))


def test_times_out_against_a_closed_port() -> None:
    port = free_udp_port()

    try:
        asyncio.run(collect_async("127.0.0.1", port, credentials(timeout=0.3)))
    except SnmpError as error:
        assert isinstance(error, SnmpTimeout)
    else:
        raise AssertionError("collection unexpectedly succeeded")


def test_store_snapshot_upserts_interfaces_and_derives_rates() -> None:
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=1)
    with SessionLocal() as session:
        device = NetworkDevice(
            id="dev-snmp-1",
            name="SIM-SW-01",
            site="lab-a",
            management_address="127.0.0.1",
            snmp_port=1161,
            collector="snmp",
            status="enrolled",
        )
        session.add(device)
        session.commit()

        first = DeviceSnapshot(
            address="127.0.0.1",
            uptime_seconds=1000,
            interfaces=[
                InterfaceSnapshot(1, "Gi1/0/1", "Desk port", "up", "up", 1000, 100_000_000, 50_000_000)
            ],
        )
        store_snapshot(session, device, first, collected_at=start)

        second = DeviceSnapshot(
            address="127.0.0.1",
            uptime_seconds=1060,
            interfaces=[
                InterfaceSnapshot(1, "Gi1/0/1", "Desk port", "up", "up", 1000, 175_000_000, 125_000_000)
            ],
        )
        store_snapshot(session, device, second, collected_at=start + timedelta(seconds=60))

        interfaces = session.query(NetworkInterface).all()
        samples = session.query(InterfaceSample).order_by(InterfaceSample.collected_at).all()

    assert len(interfaces) == 1
    assert interfaces[0].name == "Gi1/0/1"
    assert interfaces[0].description == "Desk port"
    assert [sample.quality for sample in samples] == ["baseline", "ok"]
    assert samples[1].in_mbps == 10.0
    assert samples[1].out_mbps == 10.0


def test_store_snapshot_preserves_operator_classification() -> None:
    observed_at = datetime.now(timezone.utc).replace(microsecond=0)
    snapshot = DeviceSnapshot(
        address="127.0.0.1",
        uptime_seconds=100,
        interfaces=[InterfaceSnapshot(1, "Gi1/0/1", "Desk port", "up", "up", 1000, 1, 1)],
    )
    with SessionLocal() as session:
        device = NetworkDevice(
            id="dev-snmp-2",
            name="SIM-SW-02",
            site="lab-a",
            management_address="127.0.0.1",
            snmp_port=1161,
            collector="snmp",
            status="enrolled",
        )
        session.add(device)
        session.commit()
        store_snapshot(session, device, snapshot, collected_at=observed_at)

        row = session.query(NetworkInterface).one()
        row.classification = "access"
        session.commit()

        store_snapshot(session, device, snapshot, collected_at=observed_at + timedelta(seconds=60))
        session.refresh(row)

    assert row.classification == "access"
