from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    InterfaceSample,
    NetworkDevice,
    NetworkInterface,
)

client = TestClient(app)

CORE = "10000000-0000-0000-0000-000000000001"
ACCESS = "10000000-0000-0000-0000-000000000002"
CORE_UPLINK = "20000000-0000-0000-0000-000000000003"
ACCESS_PORT = "20000000-0000-0000-0000-000000000004"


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
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.commit()


def authenticate(role: str = "platform_admin", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "role": role,
            "scopes": scopes if scopes is not None else ["site:lab-a", "site:lab-b"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_lists_only_devices_in_assigned_sites() -> None:
    authenticate(scopes=["site:lab-a"])

    response = client.get("/api/v1/network/devices")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["name"] for item in items] == ["LAB-CORE-01"]
    assert items[0]["interface_count"] == 3
    assert items[0]["site"] == "lab-a"


def test_lists_interfaces_with_latest_rates() -> None:
    authenticate()

    response = client.get(f"/api/v1/network/devices/{CORE}/interfaces")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["name"] for item in items] == ["Gi1/0/1", "Gi1/0/2", "Gi1/0/48"]
    uplink = items[2]
    assert uplink["classification"] == "uplink"
    assert uplink["speed_mbps"] == 10000
    assert uplink["latest"]["in_mbps"] > 100


def test_samples_expose_gaps_and_counter_resets_instead_of_zeros() -> None:
    authenticate()

    response = client.get(f"/api/v1/network/interfaces/{CORE_UPLINK}/samples")

    assert response.status_code == 200
    points = response.json()["points"]
    assert len(points) == 34
    qualities = [point["quality"] for point in points]
    assert "gap" in qualities
    assert "counter_reset" in qualities
    gap_point = next(point for point in points if point["quality"] == "gap")
    assert gap_point["in_mbps"] is None
    for point in points:
        if point["quality"] == "ok":
            assert point["in_mbps"] is not None


def test_poll_records_one_point_per_interface_and_deduplicates_immediately(monkeypatch) -> None:
    fixed = datetime.now(timezone.utc).replace(microsecond=0)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed if tz else fixed.replace(tzinfo=None)

    monkeypatch.setattr("app.network_fixture.datetime", FrozenDatetime)
    csrf_token = authenticate(scopes=["site:lab-b"])

    first = client.post(
        f"/api/v1/network/devices/{ACCESS}/poll",
        headers={"X-CSRF-Token": csrf_token},
    )
    second = client.post(
        f"/api/v1/network/devices/{ACCESS}/poll",
        headers={"X-CSRF-Token": csrf_token},
    )

    assert first.status_code == 200
    assert first.json()["collected"] == 3
    assert second.status_code == 200
    assert second.json()["collected"] == 0


def test_poll_requires_network_poll_permission() -> None:
    csrf_token = authenticate(role="viewer")

    response = client.post(
        f"/api/v1/network/devices/{CORE}/poll",
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Permission denied"}


def test_helpdesk_role_cannot_read_network_data() -> None:
    authenticate(role="helpdesk", scopes=["site:lab-a"])

    response = client.get("/api/v1/network/devices")

    assert response.status_code == 403


def test_device_outside_assigned_site_is_denied() -> None:
    authenticate(scopes=["site:lab-a"])

    response = client.get(f"/api/v1/network/devices/{ACCESS}/interfaces")

    assert response.status_code == 403
    assert response.json() == {"detail": "Target is outside assigned scope"}


def test_unknown_interface_is_not_found() -> None:
    authenticate()

    response = client.get("/api/v1/network/interfaces/does-not-exist/samples")

    assert response.status_code == 404


def test_reads_still_work_without_a_collector(monkeypatch) -> None:
    authenticate()
    monkeypatch.setattr("app.network.settings.fixture_mode", False)

    response = client.get("/api/v1/network/devices")

    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_poll_reports_missing_snmp_configuration(monkeypatch) -> None:
    csrf_token = authenticate()
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id="dev-enrolled-1",
                name="LAB-REAL-01",
                site="lab-a",
                management_address="10.20.0.11",
                snmp_port=161,
                collector="snmp",
                status="enrolled",
            )
        )
        session.commit()
    monkeypatch.setattr("app.network.settings.fixture_mode", False)
    monkeypatch.setattr("app.network.settings.snmp_enabled", False)

    response = client.post(
        "/api/v1/network/devices/dev-enrolled-1/poll",
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "SNMP collection is not configured"}
