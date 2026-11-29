"""Counter-rate derivation for SNMP interface telemetry.

Rates come from 64-bit octet counters, so a decrease is a counter reset or an
agent restart, not a wrap. Every rule that suppresses a point records why, so
the UI can render a gap instead of a misleading zero.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import InterfaceSample

BASELINE = "baseline"
OK = "ok"
GAP = "gap"
COUNTER_RESET = "counter_reset"
DUPLICATE = "duplicate"
OUT_OF_ORDER = "out_of_order"

MAX_GAP_SECONDS = 300


def as_utc(value: datetime) -> datetime:
    """Normalize a timestamp so naive values are treated as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class CounterReading:
    observed_at: datetime
    in_octets: int
    out_octets: int
    uptime_seconds: int | None = None


@dataclass(frozen=True)
class Rate:
    in_mbps: float | None
    out_mbps: float | None
    quality: str


@dataclass(frozen=True)
class IngestResult:
    inserted: int
    skipped: int
    qualities: list[str]


def _mbps(delta_octets: int, elapsed_seconds: float) -> float:
    return round(8 * delta_octets / elapsed_seconds / 1_000_000, 3)


def derive_rate(
    previous: CounterReading | None,
    current: CounterReading,
    max_gap_seconds: int = MAX_GAP_SECONDS,
) -> Rate:
    """Derive inbound and outbound Mbps between two readings.

    The first observation only establishes a baseline. Duplicate, reversed,
    gapped, and reset observations deliberately produce no rate.
    """
    if previous is None:
        return Rate(None, None, BASELINE)

    elapsed = (as_utc(current.observed_at) - as_utc(previous.observed_at)).total_seconds()
    if elapsed == 0:
        return Rate(None, None, DUPLICATE)
    if elapsed < 0:
        return Rate(None, None, OUT_OF_ORDER)
    if elapsed > max_gap_seconds:
        return Rate(None, None, GAP)

    if (
        current.uptime_seconds is not None
        and previous.uptime_seconds is not None
        and current.uptime_seconds < previous.uptime_seconds
    ):
        return Rate(None, None, COUNTER_RESET)

    if current.in_octets < previous.in_octets or current.out_octets < previous.out_octets:
        return Rate(None, None, COUNTER_RESET)

    return Rate(
        _mbps(current.in_octets - previous.in_octets, elapsed),
        _mbps(current.out_octets - previous.out_octets, elapsed),
        OK,
    )


def ingest_samples(
    session: Session,
    interface_id: str,
    readings: list[CounterReading],
    max_gap_seconds: int = MAX_GAP_SECONDS,
) -> IngestResult:
    """Persist readings once each, deriving a rate against the prior point.

    A re-delivered poll is dropped rather than duplicated, and an observation
    older than the newest stored point is kept with an ``out_of_order`` flag
    and no rate.
    """
    inserted = 0
    skipped = 0
    qualities: list[str] = []

    for reading in sorted(readings, key=lambda item: as_utc(item.observed_at)):
        observed_at = as_utc(reading.observed_at)
        if _sample_at(session, interface_id, observed_at) is not None:
            skipped += 1
            continue

        newer = (
            session.query(InterfaceSample.id)
            .filter(
                InterfaceSample.interface_id == interface_id,
                InterfaceSample.collected_at > observed_at,
            )
            .first()
        )
        if newer is not None:
            rate = Rate(None, None, OUT_OF_ORDER)
        else:
            previous = (
                session.query(InterfaceSample)
                .filter(
                    InterfaceSample.interface_id == interface_id,
                    InterfaceSample.collected_at < observed_at,
                )
                .order_by(InterfaceSample.collected_at.desc())
                .first()
            )
            rate = derive_rate(
                _reading_of(previous) if previous is not None else None,
                reading,
                max_gap_seconds,
            )

        session.add(
            InterfaceSample(
                id=str(uuid4()),
                interface_id=interface_id,
                collected_at=observed_at,
                in_octets=Decimal(reading.in_octets),
                out_octets=Decimal(reading.out_octets),
                uptime_seconds=reading.uptime_seconds,
                in_mbps=rate.in_mbps,
                out_mbps=rate.out_mbps,
                quality=rate.quality,
            )
        )
        session.flush()
        inserted += 1
        qualities.append(rate.quality)

    return IngestResult(inserted=inserted, skipped=skipped, qualities=qualities)


def _sample_at(session: Session, interface_id: str, observed_at: datetime) -> str | None:
    return session.query(InterfaceSample.id).filter(
        InterfaceSample.interface_id == interface_id,
        InterfaceSample.collected_at == observed_at,
    ).scalar()


def _reading_of(sample: InterfaceSample) -> CounterReading:
    return CounterReading(
        observed_at=as_utc(sample.collected_at),
        in_octets=int(sample.in_octets),
        out_octets=int(sample.out_octets),
        uptime_seconds=sample.uptime_seconds,
    )
