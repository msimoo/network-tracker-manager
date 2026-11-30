from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    Endpoint,
    EndpointAction,
    InventorySnapshot,
    SoftwareItem,
)
from app.winrm_client import (
    HostHealth,
    ServiceInfo,
    UserSessionInfo,
    WinrmError,
    build_magic_packet,
    normalize_mac,
)

client = TestClient(app)

PC_A = "ep-ctrl-a"
PC_B = "ep-ctrl-b"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(EndpointAction).delete()
        session.query(SoftwareItem).delete()
        session.query(InventorySnapshot).delete()
        session.query(Endpoint).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.add_all(
            [
                Endpoint(
                    id=PC_A,
                    hostname="LAB-CLIENT-01",
                    site="lab-a",
                    ip_address="192.168.10.21",
                    mac_address="AA:BB:CC:DD:EE:01",
                    status="enrolled",
                ),
                Endpoint(
                    id=PC_B,
                    hostname="LAB-CLIENT-02",
                    site="lab-a",
                    ip_address="192.168.10.22",
                    mac_address="AA:BB:CC:DD:EE:02",
                    status="enrolled",
                ),
            ]
        )
        session.commit()


def authenticate(role: str = "dc_admin", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": f"{role}-user",
            "display_name": "Controller Admin",
            "role": role,
            "scopes": scopes if scopes is not None else ["ou:pilot", "site:lab-a"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_magic_packet_format() -> None:
    assert normalize_mac("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"
    packet = build_magic_packet("aa:bb:cc:dd:ee:ff")
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:] == bytes.fromhex("aabbccddeeff") * 16


def test_sync_endpoints_from_ad_imports_computers_idempotently() -> None:
    csrf = authenticate()

    # Clear pre-seeded endpoints so sync starts fresh
    with SessionLocal() as session:
        session.query(Endpoint).delete()
        session.commit()

    first = client.post(
        "/api/v1/endpoints/sync-ad",
        headers={"X-CSRF-Token": csrf},
        json={"site": "lab-a"},
    )
    assert first.status_code == 200
    assert first.json() == {
        "site": "lab-a",
        "created": 2,
        "existing": 0,
        "total_computers": 2,
    }

    second = client.post(
        "/api/v1/endpoints/sync-ad",
        headers={"X-CSRF-Token": csrf},
        json={"site": "lab-a"},
    )
    assert second.status_code == 200
    assert second.json()["created"] == 0
    assert second.json()["existing"] == 2


def test_patch_endpoint_updates_ip_and_validates_mac() -> None:
    csrf = authenticate()

    bad = client.patch(
        f"/api/v1/endpoints/{PC_A}",
        headers={"X-CSRF-Token": csrf},
        json={"mac_address": "not-a-mac"},
    )
    assert bad.status_code == 422

    ok = client.patch(
        f"/api/v1/endpoints/{PC_A}",
        headers={"X-CSRF-Token": csrf},
        json={"ip_address": "10.0.0.55", "mac_address": "00-11-22-33-44-55"},
    )
    assert ok.status_code == 200
    assert ok.json()["ip_address"] == "10.0.0.55"
    assert ok.json()["mac_address"] == "00:11:22:33:44:55"


def test_power_actions_require_endpoint_power_permission(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr("app.endpoint_control.run_gpupdate", lambda host: "Policy refreshed")
    csrf = authenticate(role="endpoint_operator", scopes=["site:lab-a"])

    # endpoint_operator can run gpupdate
    gp = client.post(
        f"/api/v1/endpoints/{PC_A}/actions",
        headers={"X-CSRF-Token": csrf},
        json={"action": "gpupdate"},
    )
    assert gp.status_code == 200
    assert gp.json()["outcome"] == "succeeded"

    # endpoint_operator is refused restart
    restart = client.post(
        f"/api/v1/endpoints/{PC_A}/actions",
        headers={"X-CSRF-Token": csrf},
        json={"action": "restart", "parameters": {"delay_seconds": 30}},
    )
    assert restart.status_code == 403


def test_dc_admin_remote_pc_actions_and_history(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr("app.endpoints.settings.wol_enabled", True)
    monkeypatch.setattr("app.endpoint_control.get_settings", lambda: _enabled_settings())
    monkeypatch.setattr(
        "app.endpoint_control.collect_host_health",
        lambda host: HostHealth(
            host="LAB-CLIENT-01",
            os_name="Windows 11 Enterprise",
            os_version="10.0.22631",
            logged_in_user="CORP\\alice",
            uptime_seconds=7200,
            cpu_percent=14.5,
            memory_total_mb=16384,
            memory_free_mb=8192,
            disk_free_gb=120.5,
            disk_total_gb=256.0,
            ip_address="192.168.10.21",
            mac_address="AA:BB:CC:DD:EE:01",
        ),
    )
    monkeypatch.setattr(
        "app.endpoint_control.power_action",
        lambda host, action, delay_seconds=60, reason="": f"{action} scheduled in {delay_seconds}s",
    )
    monkeypatch.setattr(
        "app.endpoint_control.send_wake_on_lan",
        lambda mac, bcast, port: f"Magic packet sent to {mac} via {bcast}:{port}",
    )
    monkeypatch.setattr(
        "app.endpoint_control.map_printer",
        lambda host, unc: f"mapped {unc}",
    )
    monkeypatch.setattr(
        "app.endpoint_control.control_service",
        lambda host, name, action: f"{name}: Running",
    )
    monkeypatch.setattr(
        "app.endpoint_control.rename_computer",
        lambda host, new_name, restart=False: f"renamed to {new_name}",
    )

    csrf = authenticate()

    # Probe updates live host state
    probe = client.post(
        f"/api/v1/endpoints/{PC_A}/actions",
        headers={"X-CSRF-Token": csrf},
        json={"action": "probe"},
    )
    assert probe.status_code == 200
    assert probe.json()["health"]["logged_in_user"] == "CORP\\alice"

    listing = client.get("/api/v1/endpoints").json()["items"]
    pc_a = next(item for item in listing if item["id"] == PC_A)
    assert pc_a["online"] is True
    assert pc_a["logged_in_user"] == "CORP\\alice"
    assert pc_a["uptime_seconds"] == 7200

    # Restart, WoL, Printer, Service, Rename
    for action, params in [
        ("restart", {"delay_seconds": 30, "reason": "Patch Tuesday"}),
        ("wol", {}),
        ("map_printer", {"unc_path": "\\\\print01\\Floor2-Laser"}),
        ("service_control", {"service_name": "Spooler", "service_action": "restart"}),
        ("rename", {"new_name": "FIN-WS-01", "restart": False}),
    ]:
        resp = client.post(
            f"/api/v1/endpoints/{PC_A}/actions",
            headers={"X-CSRF-Token": csrf},
            json={"action": action, "parameters": params},
        )
        assert resp.status_code == 200, f"{action} failed: {resp.text}"
        assert resp.json()["outcome"] == "succeeded"

    # History returns all 6 actions
    history = client.get(f"/api/v1/endpoints/{PC_A}/actions")
    assert history.status_code == 200
    assert len(history.json()) == 6


def test_sessions_and_services_endpoints(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr(
        "app.endpoint_control.list_sessions",
        lambda host: [UserSessionInfo(username="alice", session_id=2, state="Active")],
    )
    monkeypatch.setattr(
        "app.endpoint_control.list_services",
        lambda host: [ServiceInfo(name="Spooler", display_name="Print Spooler", status="Running")],
    )
    authenticate()

    sessions = client.get(f"/api/v1/endpoints/{PC_A}/sessions")
    assert sessions.status_code == 200
    assert sessions.json() == [{"username": "alice", "session_id": 2, "state": "Active"}]

    services = client.get(f"/api/v1/endpoints/{PC_A}/services")
    assert services.status_code == 200
    assert services.json()[0]["name"] == "Spooler"


def test_bulk_fleet_action_runs_across_selected_pcs_and_reports_failures(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr("app.endpoint_control.get_settings", lambda: _enabled_settings())

    def fake_gpupdate(host: str) -> str:
        if host == "192.168.10.22":
            raise WinrmError("Host unreachable")
        return "Computer Policy update has completed successfully."

    monkeypatch.setattr("app.endpoint_control.run_gpupdate", fake_gpupdate)
    csrf = authenticate()

    resp = client.post(
        "/api/v1/endpoints/bulk-actions",
        headers={"X-CSRF-Token": csrf},
        json={"endpoint_ids": [PC_A, PC_B], "action": "gpupdate"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["succeeded"] == 1
    assert body["failed"] == 1
    assert len(body["results"]) == 2


def _enabled_settings():
    from app.config import get_settings

    base = get_settings()
    return base.model_copy(update={"winrm_enabled": True, "wol_enabled": True})
