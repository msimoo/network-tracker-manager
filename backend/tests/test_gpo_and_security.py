import base64
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.endpoint_inventory import store_snapshot
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    Endpoint,
    EndpointAction,
    GpoLink,
    GpoPolicy,
    InventorySnapshot,
    JitAdminGrant,
    Runbook,
    SoftwareBlacklistRule,
    SoftwareItem,
    UsbWhitelistDevice,
)
from app.winrm_client import (
    HardwareInfo,
    InventoryResult,
    ScheduledTaskInfo,
    SoftwareRecord,
    StartupItemInfo,
)

client = TestClient(app)

PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101"
PC_1 = "ep-sec-tier2-1"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        for model in (
            GpoLink,
            GpoPolicy,
            Runbook,
            JitAdminGrant,
            SoftwareBlacklistRule,
            UsbWhitelistDevice,
            EndpointAction,
            SoftwareItem,
            InventorySnapshot,
            Endpoint,
            AuditEvent,
            AuthSession,
        ):
            session.query(model).delete()
        session.add(
            Endpoint(
                id=PC_1,
                hostname="LAB-CLIENT-01",
                site="lab-a",
                ip_address="192.168.10.21",
                status="ok",
            )
        )
        session.commit()


def auth(role: str = "dc_admin") -> str:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": f"{role}-t2",
            "display_name": "DC Admin",
            "role": role,
            "scopes": ["ou:pilot", "site:lab-a"],
        },
    )
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def test_gpo_lifecycle_and_dc_health() -> None:
    csrf = auth()

    health = client.get("/api/v1/ad/dc-health")
    assert health.status_code == 200
    assert health.json()["ldaps_ok"] is True
    assert "PDC Emulator" in health.json()["fsmo_roles"]

    gpo = client.post(
        "/api/v1/ad/gpos",
        headers={"X-CSRF-Token": csrf},
        json={"name": "Workstation Hardening", "description": "Baseline firewall & USB rules"},
    )
    assert gpo.status_code == 201
    gpo_id = gpo.json()["id"]

    link = client.post(
        f"/api/v1/ad/gpos/{gpo_id}/links",
        headers={"X-CSRF-Token": csrf},
        json={"ou_id": PILOT_USERS_OU, "enabled": True, "enforced": False},
    )
    assert link.status_code == 201
    link_id = link.json()["id"]

    enforced = client.patch(
        f"/api/v1/ad/gpos/links/{link_id}",
        headers={"X-CSRF-Token": csrf},
        json={"enforced": True},
    )
    assert enforced.status_code == 200
    assert enforced.json()["enforced"] is True

    listed = client.get("/api/v1/ad/gpos").json()
    assert len(listed) == 1
    assert listed[0]["links"][0]["enforced"] is True

    assert client.delete(f"/api/v1/ad/gpos/links/{link_id}", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.delete(f"/api/v1/ad/gpos/{gpo_id}", headers={"X-CSRF-Token": csrf}).status_code == 204


def test_deep_workstation_controls_and_hardware_readers(monkeypatch) -> None:
    monkeypatch.setattr("app.endpoints.settings.winrm_enabled", True)
    monkeypatch.setattr("app.endpoint_control.klist_purge", lambda host: "Kerberos tickets purged")
    monkeypatch.setattr("app.endpoint_control.get_defender_status", lambda host: "RealTime=ON · Sig=1.415 (0d old)")
    monkeypatch.setattr("app.endpoint_control.run_defender_scan", lambda host, st="QuickScan": f"Defender {st} completed")
    monkeypatch.setattr("app.endpoint_control.control_scheduled_task", lambda host, t, a: f"task {t} {a} ok")
    monkeypatch.setattr("app.endpoint_control.disable_startup_item", lambda host, n, loc: f"removed {n}")
    monkeypatch.setattr("app.endpoint_control.run_disk_cleanup", lambda host: "disk cleanup complete (freed 512 MB)")
    monkeypatch.setattr("app.endpoint_control.set_power_plan", lambda host, m: f"Power plan: {m}")
    monkeypatch.setattr("app.endpoint_control.push_staged_file", lambda host, fn, b64: f"staged C:\\IT-Stage\\{fn}")
    monkeypatch.setattr("app.endpoint_control.apply_usb_whitelist", lambda host, ids: f"applied USB whitelist ({len(ids)} approved device(s))")
    monkeypatch.setattr(
        "app.endpoint_control.list_scheduled_tasks",
        lambda host: [ScheduledTaskInfo(name="DailyBackup", path="\\IT\\", state="Ready")],
    )
    monkeypatch.setattr(
        "app.endpoint_control.list_startup_items",
        lambda host: [
            StartupItemInfo(
                name="OneDrive",
                command="OneDrive.exe /background",
                location=r"HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
            )
        ],
    )
    monkeypatch.setattr(
        "app.endpoint_control.collect_hardware_info",
        lambda host: HardwareInfo(
            manufacturer="Dell Inc.",
            model="OptiPlex 7010",
            serial_number="SN-998877",
            bios_version="1.14.0",
            ram_gb=16.0,
            disks=[{"friendly_name": "NVMe SSD", "health_status": "Healthy", "size_gb": 512.0}],
        ),
    )

    csrf = auth()

    assert client.get(f"/api/v1/endpoints/{PC_1}/scheduled-tasks").json()[0]["name"] == "DailyBackup"
    assert client.get(f"/api/v1/endpoints/{PC_1}/startup-items").json()[0]["name"] == "OneDrive"
    hw = client.get(f"/api/v1/endpoints/{PC_1}/hardware")
    assert hw.status_code == 200
    assert hw.json()["serial_number"] == "SN-998877"

    b64 = base64.b64encode(b"hello config").decode("ascii")
    for action, params in [
        ("klist_purge", {}),
        ("defender_status", {}),
        ("defender_scan", {"scan_type": "QuickScan"}),
        ("scheduled_task_control", {"task_name": "DailyBackup", "task_action": "run"}),
        ("disable_startup_item", {"name": "OneDrive", "location": r"HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"}),
        ("disk_cleanup", {}),
        ("power_plan", {"mode": "prevent_sleep"}),
        ("push_file", {"filename": "vpn.conf", "content_b64": b64}),
        ("usb_whitelist_apply", {}),
    ]:
        resp = client.post(
            f"/api/v1/endpoints/{PC_1}/actions",
            headers={"X-CSRF-Token": csrf},
            json={"action": action, "parameters": params},
        )
        assert resp.status_code == 200, f"{action}: {resp.text}"
        assert resp.json()["outcome"] == "succeeded"


def test_runbooks_jit_admin_blacklist_usb_and_threat_signals(monkeypatch) -> None:
    monkeypatch.setattr("app.security_ops.settings.winrm_enabled", True)
    monkeypatch.setattr("app.security_ops.run_allowlisted_script", lambda host, script: "cache cleared")
    monkeypatch.setattr("app.security_ops.manage_local_admin", lambda host, action, acct: f"{action}ed {acct}")

    csrf = auth()

    # 1. Allowlisted Runbook
    rb = client.post(
        "/api/v1/security/runbooks",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "Clear Teams Cache",
            "description": "Clears Microsoft Teams client cache",
            "script_body": "Write-Output 'ok'",
            "requires_power": False,
        },
    )
    assert rb.status_code == 201
    rb_id = rb.json()["id"]
    exec_res = client.post(
        f"/api/v1/security/runbooks/{rb_id}/execute",
        headers={"X-CSRF-Token": csrf},
        json={"endpoint_ids": [PC_1]},
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["succeeded"] == 1

    # 2. JIT Expiring Local Admin + Sweep
    grant = client.post(
        "/api/v1/security/jit-grants",
        headers={"X-CSRF-Token": csrf},
        json={
            "endpoint_id": PC_1,
            "account": "CORP\\jdoe",
            "reason": "Install accounting plugin for ticket INC-99",
            "duration_minutes": 30,
        },
    )
    assert grant.status_code == 201
    grant_id = grant.json()["id"]

    # Force expiry to test sweep
    with SessionLocal() as session:
        row = session.get(JitAdminGrant, grant_id)
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        session.commit()

    swept = client.post("/api/v1/security/jit-grants/sweep-expired", headers={"X-CSRF-Token": csrf})
    assert swept.status_code == 200
    assert swept.json()["revoked"] == 1

    # 3. USB Hardware Whitelist
    usb = client.post(
        "/api/v1/security/usb-whitelist",
        headers={"X-CSRF-Token": csrf},
        json={"device_id": r"USB\VID_1050&PID_0407", "label": "YubiKey 5"},
    )
    assert usb.status_code == 201
    assert len(client.get("/api/v1/security/usb-whitelist").json()) == 1

    # 4. Software Blacklist + Compliance Scan + Threat Signals
    with SessionLocal() as session:
        ep = session.get(Endpoint, PC_1)
        store_snapshot(
            session,
            ep,
            InventoryResult(
                host="LAB-CLIENT-01",
                os_name="Windows 11",
                os_version="10.0.22631",
                items=[
                    SoftwareRecord(name="AnyDesk 8.0", version="8.0", publisher="AnyDesk", registry_view="64")
                ],
            ),
        )
    rule = client.post(
        "/api/v1/security/blacklist",
        headers={"X-CSRF-Token": csrf},
        json={"pattern": "AnyDesk", "reason": "Unauthorized remote access tool", "severity": "critical"},
    )
    assert rule.status_code == 201

    violations = client.post("/api/v1/security/blacklist/scan", headers={"X-CSRF-Token": csrf})
    assert violations.status_code == 200
    assert len(violations.json()) == 1
    assert violations.json()[0]["software_name"] == "AnyDesk 8.0"

    signals = client.get("/api/v1/security/threat-signals")
    assert signals.status_code == 200
    codes = {s["code"] for s in signals.json()}
    assert "blacklisted_software" in codes
    assert "ad_locked_accounts" in codes
