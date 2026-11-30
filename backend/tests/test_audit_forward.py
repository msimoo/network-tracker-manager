from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.audit_forward import (
    DeliveryResult,
    ForwardingError,
    backlog_count,
    build_sink,
    format_event,
    forward_pending,
)
from app.database import Base, SessionLocal, engine
from app.models import AuditDelivery, AuditEvent


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    with SessionLocal() as session:
        session.query(AuditDelivery).delete()
        session.query(AuditEvent).delete()
        session.commit()


class RecordingSink:
    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    def send(self, messages: list[str]) -> None:
        self.batches.append(list(messages))


class FailingSink:
    def send(self, messages: list[str]) -> None:
        raise ForwardingError("Syslog delivery failed")


def add_event(action: str = "unlock", outcome: str = "succeeded") -> str:
    event_id = str(uuid4())
    with SessionLocal() as session:
        session.add(
            AuditEvent(
                id=event_id,
                session_id=None,
                actor_subject="m.omer",
                action=action,
                target_type="ad_user",
                target_id="00000000-0000-0000-0000-000000000201",
                outcome=outcome,
                correlation_id=str(uuid4()),
                details={},
                created_at=datetime.now(timezone.utc),
            )
        )
        session.commit()
    return event_id


def test_formats_rfc5424_with_event_identity() -> None:
    add_event()
    with SessionLocal() as session:
        event = session.query(AuditEvent).one()
        message = format_event(event)

    assert message.startswith("<110>1 ")
    assert f'event_id="{event.id}"' in message
    assert 'action="unlock"' in message
    assert 'outcome="succeeded"' in message
    assert 'actor="m.omer"' in message
    assert "ad-nms" in message


def test_forwards_and_marks_delivered() -> None:
    event_id = add_event()
    sink = RecordingSink()

    with SessionLocal() as session:
        result = forward_pending(session, sink)
        assert result == DeliveryResult(sent=1, failed=0)
        assert backlog_count(session) == 0

        again = forward_pending(session, sink)
        assert again.sent == 0

        delivery = session.query(AuditDelivery).filter(AuditDelivery.event_id == event_id).one()
        assert delivery.status == "sent"
        assert delivery.attempts == 1
        assert delivery.sent_at is not None

    assert len(sink.batches) == 1
    assert f'event_id="{event_id}"' in sink.batches[0][0]


def test_failure_is_recorded_and_retried() -> None:
    add_event()

    with SessionLocal() as session:
        failed = forward_pending(session, FailingSink())
        assert failed == DeliveryResult(sent=0, failed=1)
        delivery = session.query(AuditDelivery).one()
        assert delivery.status == "failed"
        assert delivery.attempts == 1
        assert delivery.last_error == "Syslog delivery failed"
        assert backlog_count(session) == 1

        retried = forward_pending(session, RecordingSink())
        assert retried.sent == 1
        session.refresh(delivery)
        assert delivery.status == "sent"
        assert delivery.attempts == 2
        assert delivery.last_error is None


def test_batch_size_bounds_one_run() -> None:
    for index in range(5):
        add_event(action=f"action-{index}")
    sink = RecordingSink()

    with SessionLocal() as session:
        first = forward_pending(session, sink, batch_size=2)
        assert first.sent == 2
        assert backlog_count(session) == 3

        second = forward_pending(session, sink, batch_size=10)
        assert second.sent == 3
        assert backlog_count(session) == 0

    assert [len(batch) for batch in sink.batches] == [2, 3]


def test_nothing_to_forward_is_a_no_op() -> None:
    sink = RecordingSink()
    with SessionLocal() as session:
        assert forward_pending(session, sink) == DeliveryResult(sent=0, failed=0)

    assert sink.batches == []


def test_sink_is_absent_until_forwarding_is_enabled(monkeypatch) -> None:
    monkeypatch.setattr("app.audit_forward.settings.audit_forward_enabled", False)
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_host", "syslog.example.test")

    assert build_sink() is None


def test_sink_selects_the_configured_protocol(monkeypatch) -> None:
    monkeypatch.setattr("app.audit_forward.settings.audit_forward_enabled", True)
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_host", "syslog.example.test")
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_port", 6514)
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_protocol", "tls")
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_ca_bundle", "ca.pem")

    sink = build_sink()

    assert type(sink).__name__ == "TcpSyslogSink"
    assert sink._use_tls is True
    assert sink._port == 6514


@pytest.mark.parametrize("protocol", ["udp", "tcp"])
def test_plain_protocols_do_not_use_tls(monkeypatch, protocol: str) -> None:
    monkeypatch.setattr("app.audit_forward.settings.audit_forward_enabled", True)
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_host", "syslog.example.test")
    monkeypatch.setattr("app.audit_forward.settings.audit_syslog_protocol", protocol)

    sink = build_sink()

    if protocol == "udp":
        assert type(sink).__name__ == "UdpSyslogSink"
    else:
        assert sink._use_tls is False
