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
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mac_address: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ad_object_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    os_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="enrolled")
    online: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_probe_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    logged_in_user: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uptime_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False)
    pending_reboot: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    hardware_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class EndpointAction(Base):
    """Durable record of one remote control action run against a managed PC."""

    __tablename__ = "endpoint_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("endpoints.id", ondelete="CASCADE"), index=True
    )
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_subject: Mapped[str] = mapped_column(String(255), index=True)
    action: Mapped[str] = mapped_column(String(64))
    parameters: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    outcome: Mapped[str] = mapped_column(String(32))
    detail_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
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


class MaintenanceWindow(Base):
    """Scheduled bulk fleet action executed at a future maintenance time."""

    __tablename__ = "maintenance_windows"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    endpoint_ids: Mapped[list[str]] = mapped_column(JSON)
    action: Mapped[str] = mapped_column(String(64))
    parameters: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    warning_message: Mapped[str | None] = mapped_column(String(240), nullable=True)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    state: Mapped[str] = mapped_column(String(24), default="scheduled", index=True)
    created_by: Mapped[str] = mapped_column(String(255))
    result_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PortBounceRequest(Base):
    """Two-person approved bounce request for an access-classified switch port."""

    __tablename__ = "port_bounce_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(
        ForeignKey("network_devices.id", ondelete="CASCADE"), index=True
    )
    interface_id: Mapped[str] = mapped_column(
        ForeignKey("network_interfaces.id", ondelete="CASCADE"), index=True
    )
    site: Mapped[str] = mapped_column(String(64), index=True)
    reason: Mapped[str] = mapped_column(String(255))
    state: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    requested_by: Mapped[str] = mapped_column(String(255))
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LatencyProbe(Base):
    """One SMB or LDAP latency measurement for local-network diagnostics."""

    __tablename__ = "latency_probes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    probe_type: Mapped[str] = mapped_column(String(16), index=True)
    target: Mapped[str] = mapped_column(String(255))
    site: Mapped[str] = mapped_column(String(64), index=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    probed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class DnsRecord(Base):
    """Internal AD-integrated DNS record managed by DC Admin."""

    __tablename__ = "dns_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    zone: Mapped[str] = mapped_column(String(128), index=True)
    name: Mapped[str] = mapped_column(String(128), index=True)
    record_type: Mapped[str] = mapped_column(String(16))
    value: Mapped[str] = mapped_column(String(255))
    ttl: Mapped[int] = mapped_column(Integer, default=3600)
    site: Mapped[str] = mapped_column(String(64), index=True)
    updated_by: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class DhcpLease(Base):
    """Local-network DHCP lease or static reservation."""

    __tablename__ = "dhcp_leases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scope_name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    ip_address: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    mac_address: Mapped[str] = mapped_column(String(32), index=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reserved: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[str] = mapped_column(String(24), default="active")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class GpoPolicy(Base):
    """Group Policy Object tracked and linked to OUs by DC Admin."""

    __tablename__ = "gpo_policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="enabled")
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class GpoLink(Base):
    """Link between a GPO and an Active Directory OU."""

    __tablename__ = "gpo_links"
    __table_args__ = (UniqueConstraint("gpo_id", "ou_id", name="uq_gpo_links_gpo_ou"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    gpo_id: Mapped[str] = mapped_column(
        ForeignKey("gpo_policies.id", ondelete="CASCADE"), index=True
    )
    ou_id: Mapped[str] = mapped_column(String(64), index=True)
    ou_name: Mapped[str] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    enforced: Mapped[bool] = mapped_column(Boolean, default=False)
    link_order: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class Runbook(Base):
    """Allowlisted PowerShell remediation runbook approved by DC Admin."""

    __tablename__ = "runbooks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    description: Mapped[str] = mapped_column(String(255))
    script_body: Mapped[str] = mapped_column(Text)
    requires_power: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class JitAdminGrant(Base):
    """Time-bound Just-in-Time local Administrator grant on a managed PC."""

    __tablename__ = "jit_admin_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("endpoints.id", ondelete="CASCADE"), index=True
    )
    site: Mapped[str] = mapped_column(String(64), index=True)
    account: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(255))
    granted_by: Mapped[str] = mapped_column(String(255))
    state: Mapped[str] = mapped_column(String(24), default="active", index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class SoftwareBlacklistRule(Base):
    """Banned software pattern flagged during endpoint compliance scans."""

    __tablename__ = "software_blacklist"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    pattern: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    reason: Mapped[str] = mapped_column(String(255))
    severity: Mapped[str] = mapped_column(String(16), default="warning")
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class UsbWhitelistDevice(Base):
    """Approved USB hardware ID allowed on locked-down workstations."""

    __tablename__ = "usb_whitelist"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(128))
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class NotificationChannel(Base):
    """Outbound alert channel (Telegram, Teams, Slack/Webhook, or Email)."""

    __tablename__ = "notification_channels"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    channel_type: Mapped[str] = mapped_column(String(24))
    target: Mapped[str] = mapped_column(String(512))
    min_severity: Mapped[str] = mapped_column(String(16), default="warning")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class ItTicket(Base):
    """Helpdesk support ticket linked to an AD user and/or managed PC."""

    __tablename__ = "it_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    department: Mapped[str] = mapped_column(String(64), default="General")
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)
    requester_name: Mapped[str] = mapped_column(String(128))
    assigned_to: Mapped[str | None] = mapped_column(String(128), nullable=True)
    endpoint_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    site: Mapped[str] = mapped_column(String(64), index=True)
    created_by: Mapped[str] = mapped_column(String(255))
    tracking_code: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AssetRecord(Base):
    """Physical IT asset inventory with room, warranty expiry, and asset tag."""

    __tablename__ = "asset_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    asset_tag: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    device_type: Mapped[str] = mapped_column(String(24), default="pc")
    hostname: Mapped[str] = mapped_column(String(128))
    serial_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    room_location: Mapped[str | None] = mapped_column(String(128), nullable=True)
    department: Mapped[str] = mapped_column(String(64), default="General")
    assigned_user: Mapped[str | None] = mapped_column(String(128), nullable=True)
    warranty_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    site: Mapped[str] = mapped_column(String(64), index=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class FirewallBlock(Base):
    """Gateway (pfSense) IP/MAC block entry for rogue or compromised hosts."""

    __tablename__ = "firewall_blocks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ip_address: Mapped[str] = mapped_column(String(64), index=True)
    mac_address: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(String(255))
    gateway_host: Mapped[str] = mapped_column(String(128), default="192.0.2.3")
    site: Mapped[str] = mapped_column(String(64), index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    blocked_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    unblocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SwitchConfigBackup(Base):
    """Point-in-time running configuration snapshot for a managed switch."""

    __tablename__ = "switch_config_backups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(36), index=True)
    device_name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    config_text: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    captured_by: Mapped[str] = mapped_column(String(255))
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class CertMonitor(Base):
    """Tracked internal TLS / LDAPS / WinRM certificate for expiry alerting."""

    __tablename__ = "cert_monitors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    host: Mapped[str] = mapped_column(String(255), index=True)
    port: Mapped[int] = mapped_column(Integer, default=443)
    site: Mapped[str] = mapped_column(String(64), index=True)
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issuer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    days_remaining: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SwitchPortEntry(Base):
    """Switch port status, bandwidth counters, and MAC-to-port mapping from SNMP/correlation."""

    __tablename__ = "switch_port_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(36), index=True)
    device_name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    port_name: Mapped[str] = mapped_column(String(64))
    admin_status: Mapped[str] = mapped_column(String(16), default="up")
    oper_status: Mapped[str] = mapped_column(String(16), default="up")
    vlan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    speed_mbps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    in_kbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    out_kbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    connected_mac: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    connected_ip: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    connected_hostname: Mapped[str | None] = mapped_column(String(128), nullable=True)
    polled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class BackupSchedule(Base):
    """Automated daily backup & shift-handover digest schedule (e.g. to LAB_NAS)."""

    __tablename__ = "backup_schedules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    site: Mapped[str] = mapped_column(String(64), index=True)
    target_path: Mapped[str] = mapped_column(String(255))
    schedule_cron: Mapped[str] = mapped_column(String(64), default="0 8 * * *")
    include_db: Mapped[bool] = mapped_column(Boolean, default=True)
    include_switch_configs: Mapped[bool] = mapped_column(Boolean, default=True)
    send_digest: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    last_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class BackupRun(Base):
    """Execution history for scheduled or manual NAS/local backups."""

    __tablename__ = "backup_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    schedule_id: Mapped[str] = mapped_column(String(36), index=True)
    schedule_name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    target_path: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24))
    bytes_written: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class PatchAdvisory(Base):
    """Windows/WSUS/CVE patch item tracked for fleet approval and deployment."""

    __tablename__ = "patch_advisories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(32), index=True)
    cve_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(16), default="important")
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    target_site: Mapped[str] = mapped_column(String(64), index=True)
    affected_count: Mapped[int] = mapped_column(Integer, default=0)
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    deployed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class SshHost(Base):
    """Linux/macOS managed server accessed over SSH alongside Windows WinRM fleet."""

    __tablename__ = "ssh_hosts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    ip_address: Mapped[str] = mapped_column(String(64))
    port: Mapped[int] = mapped_column(Integer, default=22)
    username: Mapped[str] = mapped_column(String(64), default="root")
    os_family: Mapped[str] = mapped_column(String(24), default="linux")
    site: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(24), default="online")
    package_count: Mapped[int] = mapped_column(Integer, default=0)
    last_command_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class NetflowRecord(Base):
    """NetFlow/sFlow top-talker bandwidth sample per host and application."""

    __tablename__ = "netflow_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    site: Mapped[str] = mapped_column(String(64), index=True)
    src_ip: Mapped[str] = mapped_column(String(64), index=True)
    dst_ip: Mapped[str] = mapped_column(String(64))
    src_hostname: Mapped[str | None] = mapped_column(String(128), nullable=True)
    application: Mapped[str] = mapped_column(String(64), default="HTTPS")
    protocol: Mapped[str] = mapped_column(String(16), default="TCP")
    mb_transferred: Mapped[float] = mapped_column(Float, default=0.0)
    bandwidth_mbps: Mapped[float] = mapped_column(Float, default=0.0)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class EdrIncident(Base):
    """EDR threat detection event with optional automated network isolation."""

    __tablename__ = "edr_incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[str] = mapped_column(String(48), default="Microsoft Defender for Endpoint")
    site: Mapped[str] = mapped_column(String(64), index=True)
    endpoint_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    hostname: Mapped[str] = mapped_column(String(128))
    threat_name: Mapped[str] = mapped_column(String(160))
    severity: Mapped[str] = mapped_column(String(16), default="high")
    auto_isolated: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class WifiAccessPoint(Base):
    """Wireless Access Point telemetry for Wi-Fi heatmaps and interference monitoring."""

    __tablename__ = "wifi_access_points"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    ip_address: Mapped[str] = mapped_column(String(64))
    zone: Mapped[str] = mapped_column(String(64))
    floor: Mapped[str] = mapped_column(String(32), default="Floor 1")
    site: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="online")
    connected_clients: Mapped[int] = mapped_column(Integer, default=0)
    channel: Mapped[int] = mapped_column(Integer, default=36)
    interference_pct: Mapped[int] = mapped_column(Integer, default=8)
    signal_dbm: Mapped[int] = mapped_column(Integer, default=-54)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class CloudSyncRecord(Base):
    """Hybrid Entra ID / Intune sync status and device compliance posture."""

    __tablename__ = "cloud_sync_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), index=True)
    synced_users: Mapped[int] = mapped_column(Integer, default=0)
    compliant_devices: Mapped[int] = mapped_column(Integer, default=0)
    noncompliant_devices: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="synced")
    summary: Mapped[str] = mapped_column(String(255))
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class WorkflowRun(Base):
    """Onboarding / Offboarding automated wizard execution record."""

    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workflow_type: Mapped[str] = mapped_column(String(24), index=True)
    employee_name: Mapped[str] = mapped_column(String(128))
    sam_account_name: Mapped[str] = mapped_column(String(64))
    department: Mapped[str] = mapped_column(String(64))
    site: Mapped[str] = mapped_column(String(64), index=True)
    steps_summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="completed")
    executed_by: Mapped[str] = mapped_column(String(255))
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )
