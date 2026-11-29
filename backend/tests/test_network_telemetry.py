from datetime import datetime, timedelta, timezone

from app.database import Base, SessionLocal, engine
from app.models import InterfaceSample, NetworkDevice, NetworkInterface
from app.network_telemetry import (
    BASELINE,
    COUNTER_RESET,
    DUPLICATE,
    GAP,
    OK,
    OUT_OF_ORDER,
    CounterReading,
    derive_rate,
    ingest_samples,
)

INTERFACE_ID = "if-test-1"
START = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)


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
                id="dev-test-1",
                name="TEST-SW-01",
                site="lab-a",
                management_address="10.0.0.1",
                status="enrolled",
            )
        )
        session.flush()
        session.add(
            NetworkInterface(
                id=INTERFACE_ID,
                device_id="dev-test-1",
                if_index=1,
                name="Gi1/0/1",
                admin_status="up",
                oper_status="up",
                speed_mbps=1000,
                classification="access",
            )
        )
        session.commit()


def reading(seconds: int, in_octets: int, out_octets: int, uptime: int = 1000) -> CounterReading:
    return CounterReading(
        observed_at=START + timedelta(seconds=seconds),
        in_octets=in_octets,
        out_octets=out_octets,
        uptime_seconds=uptime,
    )


def test_first_observation_only_establishes_a_baseline() -> None:
    rate = derive_rate(None, reading(0, 100_000_000, 100_000_000))

    assert rate.quality == BASELINE
    assert rate.in_mbps is None
    assert rate.out_mbps is None


def test_plan_fixture_yields_ten_megabits() -> None:
    rate = derive_rate(
        reading(0, 100_000_000, 50_000_000),
        reading(60, 175_000_000, 125_000_000),
    )

    assert rate.quality == OK
    assert rate.in_mbps == 10.0
    assert rate.out_mbps == 10.0


def test_uses_actual_elapsed_time_between_polls() -> None:
    rate = derive_rate(
        reading(0, 100_000_000, 0),
        reading(45, 156_250_000, 0),
    )

    assert rate.in_mbps == 10.0


def test_counter_decrease_is_a_reset_not_a_rate() -> None:
    rate = derive_rate(
        reading(0, 18_000_000_000, 5_000),
        reading(60, 400, 100),
    )

    assert rate.quality == COUNTER_RESET
    assert rate.in_mbps is None


def test_agent_restart_is_a_reset_even_when_counters_keep_rising() -> None:
    rate = derive_rate(
        reading(0, 100_000, 100_000, uptime=900_000),
        reading(60, 100_000_000, 100_000_000, uptime=30),
    )

    assert rate.quality == COUNTER_RESET


def test_elapsed_beyond_the_gap_threshold_produces_no_point() -> None:
    rate = derive_rate(
        reading(0, 100_000_000, 0),
        reading(420, 1_000_000_000, 0),
    )

    assert rate.quality == GAP
    assert rate.in_mbps is None


def test_duplicate_and_reversed_timestamps_produce_no_point() -> None:
    previous = reading(60, 175_000_000, 0)

    assert derive_rate(previous, reading(60, 200_000_000, 0)).quality == DUPLICATE
    assert derive_rate(previous, reading(30, 200_000_000, 0)).quality == OUT_OF_ORDER


def test_full_64_bit_counters_stay_exact() -> None:
    rate = derive_rate(
        reading(0, 18_000_000_000_000, 0),
        reading(60, 18_000_000_600_000, 0),
    )

    assert rate.in_mbps == 0.08


def test_ingest_persists_a_replayed_poll_once() -> None:
    sample = reading(0, 100_000_000, 50_000_000)
    with SessionLocal() as session:
        first = ingest_samples(session, INTERFACE_ID, [sample])
        second = ingest_samples(session, INTERFACE_ID, [sample])
        session.commit()
        stored = session.query(InterfaceSample).count()

    assert (first.inserted, first.skipped) == (1, 0)
    assert (second.inserted, second.skipped) == (0, 1)
    assert stored == 1


def test_ingest_flags_late_observations_without_a_rate() -> None:
    with SessionLocal() as session:
        ingest_samples(session, INTERFACE_ID, [reading(0, 100_000_000, 0)])
        ingest_samples(session, INTERFACE_ID, [reading(120, 250_000_000, 0)])
        late = ingest_samples(session, INTERFACE_ID, [reading(60, 160_000_000, 0)])
        session.commit()
        points = (
            session.query(InterfaceSample)
            .order_by(InterfaceSample.collected_at)
            .all()
        )

    assert late.inserted == 1
    assert [point.quality for point in points] == [BASELINE, OUT_OF_ORDER, OK]
    assert points[1].in_mbps is None
    assert points[2].in_mbps == 10.0
