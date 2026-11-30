from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    ChangePlan,
    Endpoint,
    InterfaceSample,
    InventorySnapshot,
    NetworkDevice,
    NetworkInterface,
)

client = TestClient(app)

DEVICE = "dev-ctrl-1"
INTERFACE = "if-ctrl-1"


@pytest.fixture(autouse=True)
def bulk_disable_enabled(monkeypatch):
    monkeypatch.setattr("app.plans.settings.ad_bulk_disable_enabled", True)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(InterfaceSample).delete()
        session.query(NetworkInterface).delete()
        session.query(NetworkDevice).delete()
        session.query(InventorySnapshot).delete()
        session.query(Endpoint).delete()
        session.query(ChangePlan).delete()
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


def seed_device() -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="CTRL-SW-01",
                site="lab-a",
                management_address="10.0.0.5",
                status="enrolled",
                collector="snmp",
            )
        )
        session.add(
            NetworkInterface(
                id=INTERFACE,
                device_id=DEVICE,
                if_index=1,
                name="Gi1/0/1",
                admin_status="up",
                oper_status="up",
                speed_mbps=1000,
                classification="access",
            )
        )
        session.flush()
        session.add(
            InterfaceSample(
                id=str(uuid4()),
                interface_id=INTERFACE,
                collected_at=datetime.now(timezone.utc),
                in_octets=Decimal(1),
                out_octets=Decimal(1),
                quality="baseline",
            )
        )
        session.commit()


def test_enrolls_a_device_with_an_audit_trail() -> None:
    csrf = authenticate()

    response = client.post(
        "/api/v1/network/devices",
        json={
            "name": "NEW-SW-01",
            "site": "lab-a",
            "management_address": "10.0.0.6",
            "snmp_port": 161,
        },
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "NEW-SW-01"
    assert body["collector"] == "snmp"
    with SessionLocal() as session:
        actions = [event.action for event in session.query(AuditEvent)]
    assert "network.device.enroll" in actions


def test_enrollment_rejects_duplicates_and_foreign_sites() -> None:
    seed_device()
    csrf = authenticate()

    duplicate = client.post(
        "/api/v1/network/devices",
        json={"name": "CTRL-SW-01", "site": "lab-a", "management_address": "10.0.0.7"},
        headers={"X-CSRF-Token": csrf},
    )
    foreign = client.post(
        "/api/v1/network/devices",
        json={"name": "OTHER", "site": "lab-b", "management_address": "10.0.0.8"},
        headers={"X-CSRF-Token": csrf},
    )

    assert duplicate.status_code == 409
    assert foreign.status_code == 403
    assert foreign.json() == {"detail": "Site is outside assigned scope"}


def test_removing_a_device_clears_its_telemetry() -> None:
    seed_device()
    csrf = authenticate()

    response = client.delete(f"/api/v1/network/devices/{DEVICE}", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 204
    with SessionLocal() as session:
        assert session.query(NetworkDevice).count() == 0
        assert session.query(NetworkInterface).count() == 0
        assert session.query(InterfaceSample).count() == 0


def test_classification_is_operator_controlled_and_audited() -> None:
    seed_device()
    csrf = authenticate()

    response = client.patch(
        f"/api/v1/network/interfaces/{INTERFACE}",
        json={"classification": "uplink"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200
    assert response.json()["classification"] == "uplink"
    with SessionLocal() as session:
        event = session.query(AuditEvent).filter(AuditEvent.action == "network.interface.classify").one()
    assert event.details == {"from": "access", "to": "uplink"}


def test_classification_rejects_unknown_values() -> None:
    seed_device()
    csrf = authenticate()

    response = client.patch(
        f"/api/v1/network/interfaces/{INTERFACE}",
        json={"classification": "printer"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 422


def test_helpdesk_cannot_enroll_devices() -> None:
    csrf = authenticate(role="helpdesk")

    response = client.post(
        "/api/v1/network/devices",
        json={"name": "X", "site": "lab-a", "management_address": "10.0.0.9"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 403


def test_enrolls_and_removes_an_endpoint() -> None:
    csrf = authenticate(role="endpoint_operator")

    created = client.post(
        "/api/v1/endpoints",
        json={"hostname": "LAB-CLIENT-09", "site": "lab-a"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    endpoint_id = created.json()["id"]

    duplicate = client.post(
        "/api/v1/endpoints",
        json={"hostname": "LAB-CLIENT-09", "site": "lab-a"},
        headers={"X-CSRF-Token": csrf},
    )
    assert duplicate.status_code == 409

    removed = client.delete(f"/api/v1/endpoints/{endpoint_id}", headers={"X-CSRF-Token": csrf})
    assert removed.status_code == 204
    assert client.get("/api/v1/endpoints").json()["items"] == []


def test_cancels_a_plan_before_it_runs() -> None:
    csrf = authenticate(scopes=["site:lab-a", "ou:pilot"])
    plan = client.post(
        "/api/v1/plans",
        json={
            "action": "ad.disable",
            "target_ids": ["00000000-0000-0000-0000-000000000201"],
            "cutoff_days": 90,
        },
        headers={"X-CSRF-Token": csrf},
    ).json()

    response = client.post(f"/api/v1/plans/{plan['id']}/cancel", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 200
    assert response.json()["state"] == "cancelled"
    with SessionLocal() as session:
        actions = [event.action for event in session.query(AuditEvent)]
    assert "plan.cancel" in actions


def test_cannot_cancel_a_finished_plan() -> None:
    csrf = authenticate(scopes=["site:lab-a", "ou:pilot"])
    plan = client.post(
        "/api/v1/plans",
        json={
            "action": "ad.disable",
            "target_ids": ["00000000-0000-0000-0000-000000000201"],
            "cutoff_days": 90,
        },
        headers={"X-CSRF-Token": csrf},
    ).json()
    with SessionLocal() as session:
        row = session.get(ChangePlan, plan["id"])
        row.state = "succeeded"
        session.commit()

    response = client.post(f"/api/v1/plans/{plan['id']}/cancel", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 409
    assert response.json() == {"detail": "Only a plan that has not run can be cancelled"}


def test_runs_retention_on_demand() -> None:
    csrf = authenticate()

    response = client.post("/api/v1/operations/purge-samples", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 200
    body = response.json()
    assert body["operation"] == "purge-samples"
    assert isinstance(body["value"], int)


def test_operations_reject_unknown_names_and_other_roles() -> None:
    csrf = authenticate()

    unknown = client.post("/api/v1/operations/reboot", headers={"X-CSRF-Token": csrf})
    assert unknown.status_code == 404

    helpdesk = authenticate(role="helpdesk", scopes=["ou:pilot"])
    denied = client.post("/api/v1/operations/purge-samples", headers={"X-CSRF-Token": helpdesk})
    assert denied.status_code == 403


def test_forwarding_is_refused_when_not_configured(monkeypatch) -> None:
    monkeypatch.setattr("app.operations.settings.audit_forward_enabled", False)
    csrf = authenticate()

    response = client.post("/api/v1/operations/forward-audit", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit forwarding is not configured"}
