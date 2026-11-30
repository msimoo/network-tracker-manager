from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db_base import Base


class FixtureResult(Base):
    __tablename__ = "fixture_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject: Mapped[str] = mapped_column(String(255), index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32))
    scopes: Mapped[list[str]] = mapped_column(JSON)
    csrf_digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class AdOperation(Base):
    """Durable intent and outcome for a single scoped directory write.

    The record exists before the write is attempted, so a crash mid-flight
    leaves an ``intent_recorded`` row for reconciliation instead of an
    unrecorded external change. ``request_key`` gives duplicate-submission
    protection. No credential material is ever stored here.
    """

    __tablename__ = "ad_operations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    actor_subject: Mapped[str] = mapped_column(String(255), index=True)
    action: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str] = mapped_column(String(64))
    target_dn: Mapped[str] = mapped_column(String(512))
    outcome: Mapped[str] = mapped_column(String(32))
    detail_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class AuditDelivery(Base):
    """Delivery state for one audit event forwarded to external syslog.

    Kept separate from the immutable audit row: the event is never rewritten,
    only its delivery status changes. The receiver deduplicates on event_id.
    """

    __tablename__ = "audit_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_id: Mapped[str] = mapped_column(
        ForeignKey("audit_events.id", ondelete="CASCADE"), unique=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SnmpCredential(Base):
    """A named SNMPv3 authPriv profile shared by one or more devices.

    The auth and privacy keys are stored only as an encrypted token produced by
    :mod:`app.secrets`; the plaintext never reaches the database or the API.
    """

    __tablename__ = "snmp_credentials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    username: Mapped[str] = mapped_column(String(128))
    auth_protocol: Mapped[str] = mapped_column(String(16), default="sha")
    priv_protocol: Mapped[str] = mapped_column(String(16), default="aes128")
    secret_token: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class NetworkDevice(Base):
    """A registered switch or router enrolled for read-only polling."""

    __tablename__ = "network_devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    management_address: Mapped[str] = mapped_column(String(255))
    snmp_port: Mapped[int] = mapped_column(Integer, default=161)
    # Null means "use the server-wide collector credentials".
    credential_id: Mapped[str | None] = mapped_column(
        ForeignKey("snmp_credentials.id", ondelete="SET NULL"), nullable=True, index=True
    )
    vendor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="enrolled")
    status_detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # "snmp" for enrolled hardware, "fixture" for the simulated lab devices.
    collector: Mapped[str] = mapped_column(String(16), default="snmp")
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NetworkInterface(Base):
    """A physical port with its stable SNMP identity and local classification."""

    __tablename__ = "network_interfaces"
    __table_args__ = (UniqueConstraint("device_id", "if_index", name="uq_network_interfaces_device_index"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(
        ForeignKey("network_devices.id", ondelete="CASCADE"), index=True
    )
    if_index: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    admin_status: Mapped[str] = mapped_column(String(16), default="up")
    oper_status: Mapped[str] = mapped_column(String(16), default="up")
    speed_mbps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Access, uplink, trunk, server, hypervisor or unknown. Later switch actions
    # may only target ports classified as access.
    classification: Mapped[str] = mapped_column(String(32), default="unknown")


class InterfaceSample(Base):
    """One counter observation for one interface.

    Octet counts use ``numeric(20, 0)`` so the full unsigned 64-bit counter
    range fits. ``quality`` explains why a rate is absent rather than leaving
    a zero in the chart. The unique key makes re-delivered polls idempotent.
    """

    __tablename__ = "interface_samples"
    __table_args__ = (
        UniqueConstraint("interface_id", "collected_at", name="uq_interface_samples_point"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    interface_id: Mapped[str] = mapped_column(
        ForeignKey("network_interfaces.id", ondelete="CASCADE"), index=True
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    in_octets: Mapped[Decimal] = mapped_column(Numeric(20, 0))
    out_octets: Mapped[Decimal] = mapped_column(Numeric(20, 0))
    uptime_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    in_mbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    out_mbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality: Mapped[str] = mapped_column(String(24))


class Endpoint(Base):
    """A registered Windows workstation or server."""

    __tablename__ = "endpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), index=True)
    site: Mapped[str] = mapped_column(String(64), index=True)
    os_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="enrolled")
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class InventorySnapshot(Base):
    """One inventory collection attempt, kept even when it fails."""

    __tablename__ = "inventory_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("endpoints.id", ondelete="CASCADE"), index=True
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    source_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    os_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    item_count: Mapped[int] = mapped_column(Integer, default=0)


class SoftwareItem(Base):
    """One installed application from a snapshot, with its registry view."""

    __tablename__ = "inventory_software"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("inventory_snapshots.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    registry_view: Mapped[str] = mapped_column(String(8), default="64")


class ChangePlan(Base):
    """A reviewed batch of scoped directory changes.

    The accepted target list is frozen at creation together with a canonical
    digest; approval binds to that digest so a plan cannot change after it has
    been reviewed. Execution re-reads every target before writing.
    """

    __tablename__ = "change_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    action: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(32), index=True)
    requested_by: Mapped[str] = mapped_column(String(255), index=True)
    requested_by_role: Mapped[str] = mapped_column(String(32))
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scope_snapshot: Mapped[list[str]] = mapped_column(JSON)
    parameters: Mapped[dict[str, int]] = mapped_column(JSON)
    accepted: Mapped[list[dict[str, str]]] = mapped_column(JSON)
    excluded: Mapped[list[dict[str, str]]] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    result_summary: Mapped[dict[str, int] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlanResult(Base):
    """Per-target outcome for one executed plan."""

    __tablename__ = "plan_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("change_plans.id", ondelete="CASCADE"), index=True)
    target_id: Mapped[str] = mapped_column(String(64))
    target_name: Mapped[str] = mapped_column(String(255))
    outcome: Mapped[str] = mapped_column(String(32))
    detail_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str | None] = mapped_column(String(64))
    actor_subject: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str] = mapped_column(String(255))
    outcome: Mapped[str] = mapped_column(String(32))
    correlation_id: Mapped[str] = mapped_column(String(36), index=True)
    details: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class AlertRule(Base):
    """Operator-tunable definition of one alert condition."""

    __tablename__ = "alert_rules"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(String(255))
    severity: Mapped[str] = mapped_column(String(16), default="warning")
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class Alert(Base):
    """One episode of one alert condition against one subject.

    ``fingerprint`` identifies the condition and subject, so a repeated
    evaluation updates the open episode instead of creating duplicates.
    Resolving closes the episode; a later recurrence starts a new one, which
    keeps the history readable instead of overwriting it.
    """

    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(200), index=True)
    rule_key: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="warning")
    state: Mapped[str] = mapped_column(String(16), default="open", index=True)
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(64), index=True)
    subject_label: Mapped[str] = mapped_column(String(255))
    site: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    summary: Mapped[str] = mapped_column(String(255))
    detail: Mapped[str | None] = mapped_column(String(512), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(64), nullable=True)

