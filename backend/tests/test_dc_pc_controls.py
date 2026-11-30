from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuditEvent, AuthSession, Endpoint, EndpointAction, MaintenanceWindow
from app.winrm_client import EventLogEntry, LocalAdminMember, ProcessInfo

client = TestClient(app)
PC_1 = "ep-sec2-1"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(MaintenanceWindow).delete()
        session.query(EndpointAction).delete()
        session.query(Endpoint).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.add(
            Endpoint(
                id=PC_1,
                hostname="LAB-CLIENT-01",
                site="lab-a",
                ip_address="192.168.10.21",
                ad_object_id="00000000-0000-0000-0000-000000000301",
                status="ok",
            )
        )
        session.commit()


def auth(role: str = "dc_admin") -> str:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": f"{role}-sec2",
            "display_name": "DC Admin",
            "role": role,
            "scopes": ["ou:pilot", "site:lab-a"],
        },
    )
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def test_processes_event_logs_and_local_admins_readers(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr(
        "app.endpoint_control.list_processes",
        lambda host: [ProcessInfo(pid=1234, name="chrome", memory_mb=420.5, cpu_sec=12.1)],
    )
    monkeypatch.setattr(
        "app.endpoint_control.list_event_logs",
        lambda host, log_name="System", limit=25: [
            EventLogEntry(
                time_created="2026-11-30T20:00:00Z",
                event_id=7036,
                level="Error",
                provider="Service Control Manager",
                message="Print Spooler stopped unexpectedly",
            )
        ],
    )
    monkeypatch.setattr(
        "app.endpoint_control.list_local_admins",
        lambda host: [
            LocalAdminMember(name="LAB\\Domain Admins", object_class="Group", principal_source="ActiveDirectory")
        ],
    )
    auth()

    procs = client.get(f"/api/v1/endpoints/{PC_1}/processes")
    assert procs.status_code == 200
    assert procs.json()[0]["pid"] == 1234

    logs = client.get(f"/api/v1/endpoints/{PC_1}/event-logs", params={"log": "System", "limit": 10})
    assert logs.status_code == 200
    assert logs.json()[0]["event_id"] == 7036

    admins = client.get(f"/api/v1/endpoints/{PC_1}/local-admins")
    assert admins.status_code == 200
    assert admins.json()[0]["name"] == "LAB\\Domain Admins"


def test_workstation_security_and_remediation_actions(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr("app.endpoint_control.kill_process", lambda host, pid: f"terminated PID {pid}")
    monkeypatch.setattr("app.endpoint_control.software_package_action", lambda host, mode, pkg: f"{mode}ed {pkg}")
    monkeypatch.setattr("app.endpoint_control.check_windows_update", lambda host, install=False: (True, 3, "3 update(s) missing · pending_reboot=True"))
    monkeypatch.setattr("app.endpoint_control.get_bitlocker_status", lambda host: "C:: FullyEncrypted (100%, On)")
    monkeypatch.setattr("app.endpoint_control.manage_local_admin", lambda host, mode, acct: f"{mode}ed {acct}")
    monkeypatch.setattr("app.endpoint_control.set_usb_storage", lambda host, enabled=False: f"USB mass storage {'enabled' if enabled else 'disabled'}")
    monkeypatch.setattr("app.endpoint_control.network_repair", lambda host, mode: f"{mode} ok")
    monkeypatch.setattr("app.endpoint_control.lock_workstation", lambda host: "workstation locked")
    monkeypatch.setattr("app.endpoint_control.set_rdp_enabled", lambda host, enabled=False: f"RDP {'enabled' if enabled else 'disabled'}")
    monkeypatch.setattr("app.endpoint_control.force_logoff", lambda host: "logged off 1 session(s)")
    monkeypatch.setattr("app.endpoint_control.set_firewall_quarantine", lambda host, isolate=True: "Host quarantined" if isolate else "Host quarantine lifted")

    csrf = auth()

    cases = [
        ("kill_process", {"pid": 1234}),
        ("software_install", {"package_id": "7zip.7zip"}),
        ("software_uninstall", {"package_id": "7zip.7zip"}),
        ("windows_update", {"install": True}),
        ("bitlocker_status", {}),
        ("local_admin", {"mode": "add", "account": "CORP\\tempadmin"}),
        ("usb_storage", {"enabled": False}),
        ("network_repair", {"mode": "flush_dns"}),
        ("lock_screen", {}),
        ("toggle_rdp", {"enabled": True}),
        ("quarantine", {}),
        ("unquarantine", {}),
    ]
    for action, params in cases:
        resp = client.post(
            f"/api/v1/endpoints/{PC_1}/actions",
            headers={"X-CSRF-Token": csrf},
            json={"action": action, "parameters": params},
        )
        assert resp.status_code == 200, f"{action}: {resp.text}"
        assert resp.json()["outcome"] == "succeeded"

    ep = client.get("/api/v1/endpoints").json()["items"][0]
    assert ep["pending_reboot"] is True
    assert ep["quarantined"] is False


def test_scheduled_maintenance_window_lifecycle(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr("app.endpoint_control.send_message", lambda host, msg: "message delivered")
    monkeypatch.setattr("app.endpoint_control.run_gpupdate", lambda host: "Policy refreshed")
    csrf = auth()

    scheduled = client.post(
        "/api/v1/endpoints/schedules",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "Nightly GPUpdate",
            "site": "lab-a",
            "endpoint_ids": [PC_1],
            "action": "gpupdate",
            "warning_message": "Policy refresh starting",
            "scheduled_for": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        },
    )
    assert scheduled.status_code == 201
    win_id = scheduled.json()["id"]

    listed = client.get("/api/v1/endpoints/schedules")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    ran = client.post(
        f"/api/v1/endpoints/schedules/{win_id}/run-now",
        headers={"X-CSRF-Token": csrf},
    )
    assert ran.status_code == 200
    assert ran.json()["state"] == "completed"
    assert ran.json()["result_summary"]["succeeded"] == 1
