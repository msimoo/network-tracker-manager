"""Alert evaluation, lifecycle, scoping, and rule tuning."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import alerts as engine
from app.database import Base, SessionLocal, engine as db_engine
from app.main import app
from app.models import (
    Alert,
    AlertRule,
    AuditEvent,
    AuthSession,
    Endpoint,
    InterfaceSample,
    NetworkDevice,
    NetworkInterface,
)

client = TestClient(app)

DEVICE = "dev-alert-1"
PORT = "if-alert-1"
ENDPOINT = "ep-alert-1"


def setup_module() -> None:
    Base.metadata.create_all(db_engine)


def teardown_module() -> None:
    Base.metadata.drop_all(db_engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(Alert).delete()
        session.query(AlertRule).delete()
        session.query(InterfaceSample).delete()
        session.query(NetworkInterface).delete()
        session.query(NetworkDevice).delete()
        session.query(Endpoint).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.commit()


def authenticate(
    role: str = "platform_admin",
    scopes: list[str] | None = None,
    subject: str = "fixture-user",
) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "role": role,
            "subject": subject,
            "scopes": scopes if scopes is not None else ["site:lab-a"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def seed_device(
    *,
    status: str = "ok",
    oper: str = "up",
    site: str = "lab-a",
    last_polled_at: datetime | None = None,
) -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="ALERT-SW-01",
                site=site,
                management_address="10.0.0.9",
                status=status,
                status_detail="SNMP request timed out" if status == "error" else None,
                collector="snmp",
                last_polled_at=last_polled_at,
            )
        )
        session.add(
            NetworkInterface(
                id=PORT,
                device_id=DEVICE,
                if_index=1,
                name="Gi1/0/1",
                admin_status="up",
                oper_status=oper,
                speed_mbps=1000,
                classification="access",
            )
        )
        session.commit()


def seed_endpoint(*, last_seen_at: datetime | None = None, status: str = "ok") -> None:
    with SessionLocal() as session:
        session.add(
            Endpoint(
                id=ENDPOINT,
                hostname="ALERT-CLIENT-01",
                site="lab-a",
                status=status,
                last_error="WinRM connection refused" if status == "error" else None,
                last_seen_at=last_seen_at,
            )
        )
        session.commit()


def evaluate() -> None:
    with SessionLocal() as session:
        device = session.get(NetworkDevice, DEVICE)
        engine.evaluate_device(session, device)
        session.commit()


def alerts() -> list[Alert]:
    with SessionLocal() as session:
        return session.query(Alert).order_by(Alert.first_seen).all()


def test_port_down_opens_one_episode_and_counts_repeats() -> None:
    seed_device(oper="down")

    evaluate()
    evaluate()

    rows = alerts()
    assert len(rows) == 1
    assert rows[0].rule_key == engine.PORT_DOWN
    assert rows[0].state == engine.OPEN
    assert rows[0].occurrences == 2
    assert rows[0].severity == "warning"
    assert "Gi1/0/1" in rows[0].summary


def test_condition_clear_resolves_and_recurrence_opens_a_new_episode() -> None:
    seed_device(oper="down")
    evaluate()

    with SessionLocal() as session:
        session.get(NetworkInterface, PORT).oper_status = "up"
        session.commit()
    evaluate()

    rows = alerts()
    assert len(rows) == 1
    assert rows[0].state == engine.RESOLVED
    assert rows[0].resolution == "link_up"

    with SessionLocal() as session:
        session.get(NetworkInterface, PORT).oper_status = "down"
        session.commit()
    evaluate()

    rows = alerts()
    assert len(rows) == 2
    assert [row.state for row in rows] == [engine.RESOLVED, engine.OPEN]
    # A recurrence is a new episode with its own timeline.
    assert rows[1].first_seen >= rows[0].resolved_at


def test_acknowledged_alert_stays_acknowledged_while_the_condition_persists() -> None:
    seed_device(oper="down")
    evaluate()
    csrf = authenticate()
    alert_id = alerts()[0].id

    response = client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200
    assert response.json()["state"] == "acknowledged"

    evaluate()

    row = alerts()[0]
    assert row.state == engine.ACKNOWLEDGED
    assert row.occurrences == 2
    assert row.acknowledged_by == "fixture-user"


def test_utilisation_rule_compares_against_link_speed() -> None:
    seed_device()
    with SessionLocal() as session:
        session.add(
            InterfaceSample(
                id="s-alert-1",
                interface_id=PORT,
                collected_at=datetime.now(timezone.utc).replace(microsecond=0),
                in_octets=Decimal(1),
                out_octets=Decimal(1),
                in_mbps=900.0,
                out_mbps=10.0,
                quality="ok",
            )
        )
        session.commit()

    evaluate()

    rows = [row for row in alerts() if row.rule_key == engine.PORT_UTILISATION]
    assert len(rows) == 1
    assert rows[0].value == pytest.approx(90.0)
    assert rows[0].threshold == pytest.approx(85.0)

    csrf = authenticate()
    response = client.patch(
        "/api/v1/alerts/rules/port_utilisation",
        json={"threshold": 95},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    assert response.json()["threshold"] == 95

    evaluate()

    row = next(row for row in alerts() if row.rule_key == engine.PORT_UTILISATION)
    assert row.state == engine.RESOLVED


def test_unreachable_device_opens_a_critical_alert_with_the_reason() -> None:
    seed_device(status="error")

    evaluate()

    row = next(row for row in alerts() if row.rule_key == engine.DEVICE_UNREACHABLE)
    assert row.severity == "critical"
    assert row.state == engine.OPEN
    assert row.detail == "SNMP request timed out"


def test_sweep_opens_stale_alerts_for_never_collected_subjects() -> None:
    seed_device()
    seed_endpoint()

    with SessionLocal() as session:
        result = engine.sweep(session)
        session.commit()

    assert result["opened"] == 2
    keys = {row.rule_key for row in alerts()}
    assert keys == {engine.DEVICE_STALE, engine.ENDPOINT_STALE}


def test_sweep_closes_a_stale_alert_once_the_subject_reports() -> None:
    seed_device()
    seed_endpoint()
    with SessionLocal() as session:
        engine.sweep(session)
        session.commit()

    now = datetime.now(timezone.utc).replace(microsecond=0)
    with SessionLocal() as session:
        session.get(NetworkDevice, DEVICE).last_polled_at = now
        session.get(Endpoint, ENDPOINT).last_seen_at = now
        session.commit()

    with SessionLocal() as session:
        engine.sweep(session)
        session.commit()

    assert {row.state for row in alerts()} == {engine.RESOLVED}


def test_a_successful_poll_clears_the_not_polled_alert_immediately() -> None:
    seed_device()
    with SessionLocal() as session:
        engine.sweep(session)
        session.commit()
    assert any(row.rule_key == engine.DEVICE_STALE for row in alerts())

    with SessionLocal() as session:
        device = session.get(NetworkDevice, DEVICE)
        device.last_polled_at = datetime.now(timezone.utc).replace(microsecond=0)
        device.status = "ok"
        engine.evaluate_device(session, device, poll_succeeded=True)
        session.commit()

    stale = next(row for row in alerts() if row.rule_key == engine.DEVICE_STALE)
    assert stale.state == engine.RESOLVED
    assert stale.resolution == "poll_succeeded"


def test_sweep_resolves_alerts_for_a_removed_subject() -> None:
    seed_device(oper="down")
    evaluate()

    with SessionLocal() as session:
        session.query(NetworkInterface).filter(NetworkInterface.id == PORT).delete()
        session.commit()

    with SessionLocal() as session:
        engine.sweep(session)
        session.commit()

    row = alerts()[0]
    assert row.state == engine.RESOLVED
    assert row.resolution == "subject_removed"


def test_alerts_are_scoped_by_site() -> None:
    seed_device(oper="down")
    evaluate()

    authenticate(scopes=["site:lab-b"])
    denied = client.get("/api/v1/alerts")
    assert denied.status_code == 200
    assert denied.json()["items"] == []

    authenticate(scopes=["site:lab-a"])
    allowed = client.get("/api/v1/alerts")
    assert len(allowed.json()["items"]) == 1
    assert allowed.json()["counts"]["open"] == 1


def test_an_actor_without_a_site_scope_sees_no_alerts() -> None:
    seed_device(oper="down")
    evaluate()
    authenticate(role="network_operator", scopes=["ou:pilot"])

    response = client.get("/api/v1/alerts")

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["counts"]["open"] == 0


def test_acknowledge_and_resolve_through_the_api() -> None:
    seed_device(oper="down")
    evaluate()
    csrf = authenticate()
    alert_id = alerts()[0].id

    ack = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers={"X-CSRF-Token": csrf})
    assert ack.status_code == 200
    resolved = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers={"X-CSRF-Token": csrf})
    assert resolved.status_code == 200
    assert resolved.json()["state"] == "resolved"
    assert resolved.json()["resolution"] == "manual"

    again = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers={"X-CSRF-Token": csrf})
    assert again.status_code == 409


def test_disabled_rule_raises_nothing() -> None:
    seed_device(oper="down")
    csrf = authenticate()
    response = client.patch(
        "/api/v1/alerts/rules/port_down",
        json={"enabled": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200

    evaluate()

    assert alerts() == []


def test_rule_tuning_needs_alert_configure() -> None:
    csrf = authenticate(role="network_operator")

    response = client.patch(
        "/api/v1/alerts/rules/port_down",
        json={"enabled": False},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 403


def test_helpdesk_cannot_read_infrastructure_alerts() -> None:
    authenticate(role="helpdesk")

    response = client.get("/api/v1/alerts")

    assert response.status_code == 403


def test_summary_reports_active_counts_by_severity() -> None:
    seed_device(status="error")
    evaluate()
    authenticate()

    response = client.get("/api/v1/alerts/summary")

    assert response.status_code == 200
    counts = response.json()["counts"]
    assert counts["open"] == 1
    assert counts["critical"] == 1
    assert counts["warning"] == 0
