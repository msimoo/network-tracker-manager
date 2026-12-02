from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AssetRecord,
    AuditEvent,
    AuthSession,
    BackupRun,
    BackupSchedule,
    Endpoint,
    ItTicket,
    NetworkDevice,
    SwitchPortEntry,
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
            SwitchPortEntry,
            BackupRun,
            BackupSchedule,
            ItTicket,
            AssetRecord,
            NetworkDevice,
            Endpoint,
            AuditEvent,
            AuthSession,
        ):
            session.query(model).delete()
        session.add(
            NetworkDevice(
                id="sw-hosp-1",
                name="Cisco-Core-192.0.2.5",
                site="lab-a",
                management_address="192.0.2.5",
                status="ok",
                collector="snmp",
            )
        )
        session.add(
            Endpoint(
                id="ep-hosp-1",
                hostname="ER-NURSE-01",
                site="lab-a",
                ip_address="192.0.2.42",
                mac_address="AA:BB:CC:DD:EE:42",
                online=True,
                status="ok",
                os_version="Windows 11 Pro",
            )
        )
        session.add(
            AssetRecord(
                id="asset-hosp-1",
                asset_tag="HOSP-ER-01",
                device_type="pc",
                hostname="ER-NURSE-01",
                department="ER",
                room_location="ER Triage Desk 1",
                assigned_user="Nurse Mona",
                site="lab-a",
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


def test_switch_ports_poll_locate_and_qr_lookup() -> None:
    csrf = auth()

    polled = client.post(
        "/api/v1/hospital/switches/sw-hosp-1/poll-ports",
        headers={"X-CSRF-Token": csrf},
    )
    assert polled.status_code == 200
    body = polled.json()
    assert body["ports_polled"] == 24
    assert body["matched_endpoints"] == 1

    located = client.get("/api/v1/hospital/switches/locate?q=192.0.2.42")
    assert located.status_code == 200
    matches = located.json()
    assert len(matches) == 1
    assert matches[0]["port_name"] == "Gi0/2"
    assert matches[0]["connected_hostname"] == "ER-NURSE-01"

    # QR / Barcode Asset Quick-Lookup correlates asset + endpoint + switch port
    qr = client.get("/api/v1/hospital/assets/lookup?tag=HOSP-ER-01")
    assert qr.status_code == 200
    qr_body = qr.json()
    assert qr_body["hostname"] == "ER-NURSE-01"
    assert qr_body["endpoint_ip"] == "192.0.2.42"
    assert qr_body["switch_port"] == "Gi0/2"

    # Printable label includes QR deep link
    label = client.get("/api/v1/ops/assets/asset-hosp-1/label.html")
    assert label.status_code == 200
    assert "/?asset=HOSP-ER-01" in label.text


def test_backup_schedules_runs_and_handover_digest() -> None:
    csrf = auth()

    created = client.post(
        "/api/v1/hospital/backups/schedules",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "Daily LAB_NAS",
            "site": "lab-a",
            "target_path": r"\\192.0.2.15\Backups\AD-NMS",
            "schedule_cron": "0 8 * * *",
            "include_db": True,
            "include_switch_configs": True,
            "send_digest": True,
        },
    )
    assert created.status_code == 201
    sched_id = created.json()["id"]

    run = client.post(
        f"/api/v1/hospital/backups/schedules/{sched_id}/run",
        headers={"X-CSRF-Token": csrf},
    )
    assert run.status_code == 200
    assert run.json()["bytes_written"] > 0

    runs = client.get("/api/v1/hospital/backups/runs")
    assert runs.status_code == 200
    assert len(runs.json()) == 1

    digest = client.get("/api/v1/hospital/digest/handover?site=lab-a")
    assert digest.status_code == 200
    d = digest.json()
    assert d["endpoints_total"] == 1
    assert "Daily IT Shift-Handover Digest" in d["markdown_summary"]


def test_unauthenticated_staff_portal_status_submit_and_track() -> None:
    # No login cookie — hospital staff can access /api/v1/portal/* directly
    status_resp = client.get("/api/v1/portal/status")
    assert status_resp.status_code == 200
    assert len(status_resp.json()["services"]) >= 4

    submit = client.post(
        "/api/v1/portal/tickets",
        json={
            "title": "Lab barcode printer jammed",
            "description": "Paper stuck in tray 2",
            "department": "Lab",
            "priority": "high",
            "requester_name": "Tech Omar",
            "room_location": "Lab 102",
            "contact_ext": "214",
        },
    )
    assert submit.status_code == 201
    code = submit.json()["tracking_code"]
    assert code.startswith("TKT-")

    track = client.get(f"/api/v1/portal/tickets/{code}")
    assert track.status_code == 200
    assert track.json()["status"] == "open"
    assert track.json()["requester_name"] == "Tech Omar"
