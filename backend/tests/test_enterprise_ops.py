from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AssetRecord,
    AuditEvent,
    AuthSession,
    CertMonitor,
    Endpoint,
    FirewallBlock,
    ItTicket,
    NetworkDevice,
    SwitchConfigBackup,
)

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        for model in (
            ItTicket,
            AssetRecord,
            FirewallBlock,
            SwitchConfigBackup,
            CertMonitor,
            NetworkDevice,
            Endpoint,
            AuditEvent,
            AuthSession,
        ):
            session.query(model).delete()
        session.add(
            NetworkDevice(
                id="sw-ops-1",
                name="Cisco-Core",
                site="lab-a",
                management_address="192.0.2.5",
                status="ok",
                collector="snmp",
            )
        )
        session.add(
            Endpoint(
                id="ep-ops-1",
                hostname="RADIOLOGY1",
                site="lab-a",
                ip_address="192.0.2.71",
                online=True,
                status="ok",
            )
        )
        session.commit()


def auth() -> str:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={"role": "dc_admin", "scopes": ["ou:pilot", "site:lab-a"]},
    )
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def test_tickets_assets_firewall_switch_diff_certs_and_backup(monkeypatch) -> None:
    csrf = auth()

    # 1. Tickets
    tk = client.post(
        "/api/v1/ops/tickets",
        headers={"X-CSRF-Token": csrf},
        json={
            "title": "Printer offline in Radiology",
            "department": "Radiology",
            "priority": "high",
            "requester_name": "Dr. Sara",
            "endpoint_id": "ep-ops-1",
            "site": "lab-a",
        },
    )
    assert tk.status_code == 201
    tk_id = tk.json()["id"]
    resolved = client.patch(
        f"/api/v1/ops/tickets/{tk_id}",
        headers={"X-CSRF-Token": csrf},
        json={"status": "resolved"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["resolved_at"] is not None

    # 2. Assets & Printable Label
    asset = client.post(
        "/api/v1/ops/assets",
        headers={"X-CSRF-Token": csrf},
        json={
            "asset_tag": "HOSP-RAD-01",
            "hostname": "RADIOLOGY1",
            "room_location": "Floor 2 Rm 14",
            "department": "Radiology",
            "site": "lab-a",
        },
    )
    assert asset.status_code == 201
    label = client.get(f"/api/v1/ops/assets/{asset.json()['id']}/label.html")
    assert label.status_code == 200
    assert "HOSP-RAD-01" in label.text

    # 3. pfSense Gateway Block & Unblock
    fw = client.post(
        "/api/v1/ops/firewall-blocks",
        headers={"X-CSRF-Token": csrf},
        json={"ip_address": "198.51.100.240", "reason": "Unauthorized rogue laptop", "site": "lab-a"},
    )
    assert fw.status_code == 201
    unb = client.post(
        f"/api/v1/ops/firewall-blocks/{fw.json()['id']}/unblock",
        headers={"X-CSRF-Token": csrf},
    )
    assert unb.status_code == 200
    assert unb.json()["active"] is False

    # 4. Switch Config Backup & Diff
    b1 = client.post(
        "/api/v1/ops/switch-backups",
        headers={"X-CSRF-Token": csrf},
        json={"device_id": "sw-ops-1", "config_text": "hostname SW1\ninterface Gi1/0/1\n switchport access vlan 10\n"},
    )
    assert b1.status_code == 201
    b2 = client.post(
        "/api/v1/ops/switch-backups",
        headers={"X-CSRF-Token": csrf},
        json={"device_id": "sw-ops-1", "config_text": "hostname SW1\ninterface Gi1/0/1\n switchport access vlan 20\n"},
    )
    assert b2.status_code == 201
    diff = client.get("/api/v1/ops/switch-backups/sw-ops-1/diff")
    assert diff.status_code == 200
    assert diff.json()["changed"] is True
    assert "vlan 20" in diff.json()["diff"]

    # 5. Print Queue Purge
    monkeypatch.setattr("app.enterprise_ops.settings.winrm_enabled", True)
    monkeypatch.setattr("app.enterprise_ops.control_service", lambda h, n, a: "Spooler: Running")
    purge = client.post("/api/v1/ops/print-queue/ep-ops-1/purge", headers={"X-CSRF-Token": csrf})
    assert purge.status_code == 200

    # 6. SSL Cert Monitor
    monkeypatch.setattr(
        "app.enterprise_ops.inspect_tls_cert",
        lambda host, port: ("dc01.example.test", "Internal CA", datetime.now(timezone.utc) + timedelta(days=15)),
    )
    cert = client.post(
        "/api/v1/ops/certs",
        headers={"X-CSRF-Token": csrf},
        json={"host": "192.0.2.10", "port": 636, "site": "lab-a"},
    )
    assert cert.status_code == 201
    checked = client.post(
        f"/api/v1/ops/certs/{cert.json()['id']}/check", headers={"X-CSRF-Token": csrf}
    )
    assert checked.status_code == 200
    assert checked.json()["status"] == "expiring"

    # 7. Full DB Backup JSON
    backup = client.get("/api/v1/ops/db-backup.json")
    assert backup.status_code == 200
    assert backup.json()["counts"]["endpoints"] == 1
