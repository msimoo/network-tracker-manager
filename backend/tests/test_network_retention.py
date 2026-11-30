from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from app.database import Base, SessionLocal, engine
from app.models import InterfaceSample, NetworkDevice, NetworkInterface
from app.network_retention import (
    PARTITION_PREFIX,
    drop_expired_partitions,
    ensure_partitions,
    is_partitioned,
    month_start,
    next_month,
    partition_name,
    purge_samples,
)

INTERFACE_ID = "if-retention-1"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    with SessionLocal() as session:
        session.query(InterfaceSample).delete()
        session.query(NetworkInterface).delete()
        session.query(NetworkDevice).delete()
        session.add(
            NetworkDevice(
                id="dev-retention",
                name="RETENTION-SW",
                site="lab-a",
                management_address="10.0.0.9",
                status="enrolled",
                collector="snmp",
            )
        )
        session.flush()
        session.add(
            NetworkInterface(
                id=INTERFACE_ID,
                device_id="dev-retention",
                if_index=1,
                name="Gi1/0/1",
                admin_status="up",
                oper_status="up",
                speed_mbps=1000,
                classification="access",
            )
        )
        session.commit()


def sample(days_ago: float) -> InterfaceSample:
    return InterfaceSample(
        id=str(uuid4()),
        interface_id=INTERFACE_ID,
        collected_at=datetime.now(timezone.utc) - timedelta(days=days_ago),
        in_octets=Decimal(1),
        out_octets=Decimal(1),
        quality="ok",
    )


def test_removes_only_samples_outside_the_window() -> None:
    with SessionLocal() as session:
        session.add_all([sample(120), sample(95), sample(91), sample(30), sample(0.01)])
        session.commit()

        removed = purge_samples(session, retention_days=90)
        remaining = session.query(InterfaceSample).count()

    assert removed == 3
    assert remaining == 2


def test_purges_in_batches_without_missing_rows() -> None:
    with SessionLocal() as session:
        session.add_all([sample(200 + index) for index in range(7)])
        session.commit()

        removed = purge_samples(session, retention_days=90, batch_size=2)
        remaining = session.query(InterfaceSample).count()

    assert removed == 7
    assert remaining == 0


def test_nothing_to_do_returns_zero() -> None:
    with SessionLocal() as session:
        session.add(sample(5))
        session.commit()

        assert purge_samples(session, retention_days=90) == 0


def test_partition_names_follow_the_month() -> None:
    assert partition_name(month_start(datetime(2026, 11, 30).date())) == f"{PARTITION_PREFIX}2026_11"
    assert partition_name(month_start(datetime(2026, 1, 5).date())) == f"{PARTITION_PREFIX}2026_01"


def test_month_arithmetic_crosses_the_year_boundary() -> None:
    december = datetime(2026, 12, 15).date()

    assert next_month(month_start(december)) == datetime(2027, 1, 1).date()
    assert month_start(december) == datetime(2026, 12, 1).date()


def test_sqlite_is_not_treated_as_partitioned() -> None:
    with SessionLocal() as session:
        assert is_partitioned(session) is False
        assert ensure_partitions(session) == []
        assert drop_expired_partitions(session, retention_days=90) == []
