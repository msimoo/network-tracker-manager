"""Inventory drift and CSV exports."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine as db_engine
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    Endpoint,
    InterfaceSample,
    InventorySnapshot,
    NetworkDevice,
    NetworkInterface,
    SoftwareItem,
)

client = TestClient(app)

ENDPOINT = "ep-drift-1"
DEVICE = "dev-drift-1"
PORT = "if-drift-1"


def setup_module() -> None:
    Base.metadata.create_all(db_engine)


def teardown_module() -> None:
    Base.metadata.drop_all(db_engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(SoftwareItem).delete()
        session.query(InventorySnapshot).delete()
        session.query(Endpoint).delete()
        session.query(InterfaceSample).delete()
        session.query(NetworkInterface).delete()
        session.query(NetworkDevice).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.commit()


def authenticate(role: str = "platform_admin", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "role": role,
            "subject": "fixture-user",
            "scopes": scopes if scopes is not None else ["site:lab-a"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def seed_endpoint() -> None:
    with SessionLocal() as session:
        session.add(
            Endpoint(id=ENDPOINT, hostname="DRIFT-CLIENT-01", site="lab-a", status="ok")
        )
        session.commit()


def add_snapshot(
    snapshot_id: str,
    collected_at: datetime,
    items: list[tuple[str, str | None]],
) -> None:
    with SessionLocal() as session:
        session.add(
            InventorySnapshot(
                id=snapshot_id,
                endpoint_id=ENDPOINT,
                collected_at=collected_at,
                status="succeeded",
                item_count=len(items),
            )
        )
        session.flush()
        for name, version in items:
            session.add(
                SoftwareItem(
                    id=f"{snapshot_id}-{name}",
                    snapshot_id=snapshot_id,
                    name=name,
                    version=version,
                    publisher="Vendor",
                    registry_view="64",
                )
            )
        session.commit()


def test_a_single_snapshot_reports_no_baseline() -> None:
    seed_endpoint()
    add_snapshot("snap-1", datetime.now(timezone.utc), [("7-Zip", "23.01")])
    authenticate()

    response = client.get(f"/api/v1/endpoints/{ENDPOINT}/drift")

    assert response.status_code == 200
    body = response.json()
    assert body["baseline_at"] is None
    assert body["added"] == []
    assert body["unchanged"] == 1


def test_drift_classifies_added_removed_and_upgraded_software() -> None:
    seed_endpoint()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    add_snapshot("snap-old", now - timedelta(days=7), [
        ("7-Zip", "22.00"),
        ("Old Tool", "1.0"),
        ("Microsoft Edge", "119.0"),
    ])
    add_snapshot("snap-new", now, [
        ("7-Zip", "23.01"),
        ("Microsoft Edge", "119.0"),
        ("New Tool", "2.0"),
    ])
    authenticate()

    body = client.get(f"/api/v1/endpoints/{ENDPOINT}/drift").json()

    assert [item["name"] for item in body["added"]] == ["New Tool"]
    assert [item["name"] for item in body["removed"]] == ["Old Tool"]
    assert [(item["name"], item["from_version"], item["to_version"]) for item in body["upgraded"]] == [
        ("7-Zip", "22.00", "23.01")
    ]
    assert body["unchanged"] == 1


def test_drift_without_snapshots_is_a_404() -> None:
    seed_endpoint()
    authenticate()

    response = client.get(f"/api/v1/endpoints/{ENDPOINT}/drift")

    assert response.status_code == 404


def test_inventory_csv_escapes_formula_leading_names() -> None:
    seed_endpoint()
    add_snapshot("snap-csv", datetime.now(timezone.utc), [("=cmd|calc", "1.0")])
    authenticate()

    response = client.get(f"/api/v1/endpoints/{ENDPOINT}/inventory.csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    lines = response.text.splitlines()
    assert lines[0] == "name,version,publisher,registry_view"
    assert lines[1].startswith("'=cmd")


def test_audit_csv_requires_audit_read() -> None:
    csrf = authenticate(role="helpdesk")
    denied = client.get("/api/v1/audit/events.csv")
    assert denied.status_code == 403

    authenticate()
    response = client.get("/api/v1/audit/events.csv")

    assert response.status_code == 200
    assert response.text.splitlines()[0] == (
        "created_at,actor,action,target_type,target_id,outcome,correlation_id"
    )
    assert csrf


def test_sample_csv_exports_the_series() -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="DRIFT-SW-01",
                site="lab-a",
                management_address="10.0.0.21",
                collector="snmp",
            )
        )
        session.add(
            NetworkInterface(
                id=PORT,
                device_id=DEVICE,
                if_index=1,
                name="Gi1/0/1",
                admin_status="up",
                oper_status="up",
                speed_mbps=1000,
            )
        )
        session.flush()
        session.add(
            InterfaceSample(
                id="sample-csv-1",
                interface_id=PORT,
                collected_at=datetime.now(timezone.utc).replace(microsecond=0),
                in_octets=Decimal(100),
                out_octets=Decimal(50),
                in_mbps=12.5,
                out_mbps=4.25,
                quality="ok",
            )
        )
        session.commit()
    authenticate()

    response = client.get(f"/api/v1/network/interfaces/{PORT}/samples.csv")

    assert response.status_code == 200
    lines = response.text.splitlines()
    assert lines[0] == "collected_at,in_octets,out_octets,in_mbps,out_mbps,quality"
    assert lines[1].endswith(",12.5,4.25,ok")


def test_sample_csv_is_site_scoped() -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="DRIFT-SW-02",
                site="lab-b",
                management_address="10.0.0.22",
                collector="snmp",
            )
        )
        session.add(
            NetworkInterface(
                id=PORT,
                device_id=DEVICE,
                if_index=1,
                name="Gi1/0/1",
                admin_status="up",
                oper_status="up",
            )
        )
        session.commit()
    authenticate(scopes=["site:lab-a"])

    response = client.get(f"/api/v1/network/interfaces/{PORT}/samples.csv")

    assert response.status_code == 403
