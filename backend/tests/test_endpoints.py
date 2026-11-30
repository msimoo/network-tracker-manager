import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.endpoint_inventory import store_snapshot
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    Endpoint,
    InventorySnapshot,
    SoftwareItem,
)
from app.winrm_client import InventoryResult, SoftwareRecord, WinrmError

client = TestClient(app)

LAB_A_ENDPOINT = "ep-lab-a-1"
LAB_B_ENDPOINT = "ep-lab-b-1"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(SoftwareItem).delete()
        session.query(InventorySnapshot).delete()
        session.query(Endpoint).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.add_all(
            [
                Endpoint(id=LAB_A_ENDPOINT, hostname="LAB-CLIENT-01", site="lab-a", status="enrolled"),
                Endpoint(id=LAB_B_ENDPOINT, hostname="LAB-CLIENT-02", site="lab-b", status="enrolled"),
            ]
        )
        session.commit()


def authenticate(role: str = "endpoint_operator", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "role": role,
            "scopes": scopes if scopes is not None else ["site:lab-a"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def seed_snapshot(endpoint_id: str = LAB_A_ENDPOINT) -> None:
    result = InventoryResult(
        host="LAB-CLIENT-01",
        os_name="Windows 11 Pro",
        os_version="10.0.22631",
        items=[
            SoftwareRecord(name="7-Zip", version="23.01", publisher="Igor Pavlov", registry_view="64"),
            SoftwareRecord(name="Microsoft Edge", version="120.0", publisher="Microsoft", registry_view="64"),
        ],
    )
    with SessionLocal() as session:
        endpoint = session.get(Endpoint, endpoint_id)
        store_snapshot(session, endpoint, result)


def test_lists_only_endpoints_in_assigned_sites() -> None:
    authenticate(scopes=["site:lab-a"])

    response = client.get("/api/v1/endpoints")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["hostname"] for item in items] == ["LAB-CLIENT-01"]
    assert items[0]["snapshot_at"] is None
    assert response.json()["collector_ready"] is False


def test_inventory_returns_the_stored_snapshot() -> None:
    authenticate()
    seed_snapshot()

    response = client.get(f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory")

    assert response.status_code == 200
    body = response.json()
    assert body["os_name"] == "Windows 11 Pro"
    assert body["item_count"] == 2
    assert [item["name"] for item in body["items"]] == ["7-Zip", "Microsoft Edge"]


def test_endpoint_list_reports_the_latest_snapshot() -> None:
    authenticate()
    seed_snapshot()

    response = client.get("/api/v1/endpoints")

    item = response.json()["items"][0]
    assert item["snapshot_status"] == "succeeded"
    assert item["item_count"] == 2
    assert item["status"] == "ok"


def test_missing_snapshot_is_reported_clearly() -> None:
    authenticate()

    response = client.get(f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory")

    assert response.status_code == 404
    assert response.json() == {"detail": "No inventory snapshot yet"}


def test_inventory_of_another_site_is_denied() -> None:
    authenticate(scopes=["site:lab-a"])

    response = client.get(f"/api/v1/endpoints/{LAB_B_ENDPOINT}/inventory")

    assert response.status_code == 403
    assert response.json() == {"detail": "Target is outside assigned scope"}


def test_collection_is_refused_when_winrm_is_not_configured() -> None:
    csrf = authenticate()
    assert app is not None

    response = client.post(
        f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory-jobs",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "WinRM collection is not configured"}


def test_collection_stores_a_snapshot(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr(
        "app.endpoint_inventory.collect_inventory",
        lambda host: InventoryResult(
            host=host,
            os_name="Windows 11 Pro",
            os_version="10.0.22631",
            items=[
                SoftwareRecord(name="7-Zip", version="23.01", publisher="Igor Pavlov", registry_view="64")
            ],
        ),
    )
    csrf = authenticate()

    response = client.post(
        f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory-jobs",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    inventory = client.get(f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory")
    assert inventory.status_code == 200
    assert inventory.json()["item_count"] == 1


def test_failed_collection_is_recorded_on_the_endpoint(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)

    def boom(host: str):
        raise WinrmError("WinRM connection failed")

    monkeypatch.setattr("app.endpoint_inventory.collect_inventory", boom)
    csrf = authenticate()

    response = client.post(
        f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory-jobs",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 202
    listing = client.get("/api/v1/endpoints").json()["items"][0]
    assert listing["status"] == "error"
    assert listing["last_error"] == "WinRM connection failed"
    assert listing["snapshot_status"] == "failed"


@pytest.mark.parametrize("role", ["viewer"])
def test_read_only_roles_cannot_start_collection(role: str) -> None:
    csrf = authenticate(role=role, scopes=["site:lab-a"])

    response = client.post(
        f"/api/v1/endpoints/{LAB_A_ENDPOINT}/inventory-jobs",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Permission denied"}
