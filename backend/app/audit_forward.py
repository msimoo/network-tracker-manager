"""Forward audit events to an external syslog receiver.

The audit table stays immutable; forwarding state lives in ``audit_deliveries``
and is the only thing that changes. Each message carries the event ID so the
receiver can deduplicate a re-delivery after a crash between "sent" and
"recorded as sent".
"""

import socket
import ssl
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AuditDelivery, AuditEvent

settings = get_settings()

SYSLOG_SEVERITY = 6  # informational
SYSLOG_FACILITY = 13  # log audit
PRI = SYSLOG_FACILITY * 8 + SYSLOG_SEVERITY


class ForwardingError(Exception):
    """Delivery failed; the batch is retried on the next run."""


@dataclass(frozen=True)
class DeliveryResult:
    sent: int
    failed: int
    skipped: int = 0


class SyslogSink(Protocol):
    def send(self, messages: list[str]) -> None: ...


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def format_event(event: AuditEvent) -> str:
    """RFC 5424 message with the event ID and correlation ID in structured data."""
    created = event.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    timestamp = created.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    host = socket.gethostname()[:255] or "ad-nms"
    structured = (
        f'[adnms@32473 event_id="{_escape(event.id)}" '
        f'action="{_escape(event.action)}" '
        f'outcome="{_escape(event.outcome)}" '
        f'actor="{_escape(event.actor_subject)}" '
        f'target="{_escape(event.target_type)}:{_escape(event.target_id)}" '
        f'correlation="{_escape(event.correlation_id)}"]'
    )
    return f"<{PRI}>1 {timestamp} {host} ad-nms - - {structured}"


class UdpSyslogSink:
    def __init__(self, host: str, port: int, timeout: float = 5.0) -> None:
        self._address = (host, port)
        self._timeout = timeout

    def send(self, messages: list[str]) -> None:
        # One datagram per event: syslog receivers expect one message per
        # datagram, and a large batch would risk truncation at 64 KiB.
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(self._timeout)
                for message in messages:
                    sock.sendto(message.encode("utf-8"), self._address)
        except OSError as error:
            raise ForwardingError("Syslog delivery failed") from error


class TcpSyslogSink:
    """TCP, optionally wrapped in TLS with a required certificate."""

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float = 5.0,
        ca_bundle: str | None = None,
        use_tls: bool = False,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout
        self._ca_bundle = ca_bundle
        self._use_tls = use_tls

    def send(self, messages: list[str]) -> None:
        payload = "".join(message + "\n" for message in messages).encode("utf-8")
        try:
            with socket.create_connection((self._host, self._port), timeout=self._timeout) as raw:
                if self._use_tls:
                    context = ssl.create_default_context(cafile=self._ca_bundle)
                    with context.wrap_socket(raw, server_hostname=self._host) as tls:
                        tls.sendall(payload)
                else:
                    raw.sendall(payload)
        except (OSError, ssl.SSLError) as error:
            raise ForwardingError("Syslog delivery failed") from error


def build_sink() -> SyslogSink | None:
    if not settings.audit_forward_enabled or not settings.audit_syslog_host:
        return None
    host = settings.audit_syslog_host
    port = settings.audit_syslog_port
    if settings.audit_syslog_protocol == "udp":
        return UdpSyslogSink(host, port)
    return TcpSyslogSink(
        host,
        port,
        ca_bundle=settings.audit_syslog_ca_bundle,
        use_tls=settings.audit_syslog_protocol == "tls",
    )


def backlog_count(session: Session) -> int:
    """Events that have not been confirmed delivered."""
    return (
        session.query(AuditEvent.id)
        .outerjoin(AuditDelivery, AuditDelivery.event_id == AuditEvent.id)
        .filter(or_(AuditDelivery.id.is_(None), AuditDelivery.status != "sent"))
        .count()
    )


def forward_pending(session: Session, sink: SyslogSink, batch_size: int = 100) -> DeliveryResult:
    """Send undelivered events, recording one delivery row per event."""
    rows = (
        session.query(AuditEvent, AuditDelivery)
        .outerjoin(AuditDelivery, AuditDelivery.event_id == AuditEvent.id)
        .filter(or_(AuditDelivery.id.is_(None), AuditDelivery.status != "sent"))
        .order_by(AuditEvent.created_at)
        .limit(batch_size)
        .all()
    )
    if not rows:
        return DeliveryResult(sent=0, failed=0)

    deliveries: list[tuple[AuditEvent, AuditDelivery]] = []
    for event, delivery in rows:
        if delivery is None:
            delivery = AuditDelivery(
                id=str(uuid4()),
                event_id=event.id,
                status="pending",
                attempts=0,
            )
            session.add(delivery)
        deliveries.append((event, delivery))
    session.flush()

    messages = [format_event(event) for event, _ in deliveries]
    try:
        sink.send(messages)
    except ForwardingError as error:
        now = datetime.now(timezone.utc)
        for _, delivery in deliveries:
            delivery.status = "failed"
            delivery.attempts += 1
            delivery.last_error = str(error)[:255]
            delivery.updated_at = now
        session.commit()
        return DeliveryResult(sent=0, failed=len(deliveries))

    now = datetime.now(timezone.utc)
    for _, delivery in deliveries:
        delivery.status = "sent"
        delivery.attempts += 1
        delivery.last_error = None
        delivery.sent_at = now
        delivery.updated_at = now
    session.commit()
    return DeliveryResult(sent=len(deliveries), failed=0)
