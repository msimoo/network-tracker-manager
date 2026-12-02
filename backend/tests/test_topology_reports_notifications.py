from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuditEvent, AuthSession, Endpoint, NetworkDevice, NotificationChannel

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        for model in (NotificationChannel, NetworkDevice, Endpoint, AuditEvent, AuthSession):
            session.query(model).delete()
        session.add(
            NetworkDevice(
                id="gw-1",
                name="pfSense.home.arpa",
                site="lab-a",
                management_address="192.0.2.3",
                model="Gateway / Firewall",
                status="ok",
                collector="snmp",
            )
        )
        session.add(
            NetworkDevice(
                id="sw-1",
                name="Cisco-Core",
                site="lab-a",
                management_address="192.0.2.5",
                model="Managed Switch",
                status="ok",
                collector="snmp",
            )
        )
        session.add_all(
            [
                Endpoint(
                    id="ep-dc",
                    hostname="LAB-DC-01",
                    site="lab-a",
                    ip_address="192.0.2.10",
                    os_name="Windows Server (Domain Controller)",
                    online=True,
                    status="ok",
                ),
                Endpoint(
                    id="ep-rx",
                    hostname="RADIOLOGY1",
                    site="lab-a",
                    ip_address="192.0.2.71",
                    online=True,
                    status="ok",
                ),
            ]
        )
        session.commit()


def auth() -> str:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={"role": "dc_admin", "scopes": ["ou:pilot", "site:lab-a"]},
    )
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def test_topology_reports_sweep_and_notification_channels(monkeypatch) -> None:
    csrf = auth()

    # 1. Topology graph
    topo = client.get("/api/v1/network/topology")
    assert topo.status_code == 200
    kinds = {n["kind"] for n in topo.json()["nodes"]}
    assert {"gateway", "switch", "dc", "department"} <= kinds

    # 2. Executive HTML & CSV compliance reports
    html_rep = client.get("/api/v1/reports/compliance.html")
    assert html_rep.status_code == 200
    assert "AD-NMS Executive & Compliance Report" in html_rep.text
    assert "RADIOLOGY1" in html_rep.text

    csv_rep = client.get("/api/v1/reports/compliance.csv")
    assert csv_rep.status_code == 200
    assert "LAB-DC-01" in csv_rep.text

    # 3. Fleet health sweep
    monkeypatch.setattr("app.winrm_client.probe_host_tcp", lambda host, timeout=0.4: host == "192.0.2.10")
    sweep = client.post("/api/v1/endpoints/sweep-health", headers={"X-CSRF-Token": csrf})
    assert sweep.status_code == 200
    assert sweep.json() == {"probed": 2, "online": 1, "offline": 1}

    # 4. Outbound notification channels (Telegram / Webhook)
    monkeypatch.setattr("app.notifications.send_channel_message", lambda ch, t, b: (True, "HTTP 200"))
    ch = client.post(
        "/api/v1/alerts/channels",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "IT Telegram",
            "channel_type": "telegram",
            "target": "123456:SECRETTOKEN|99887766",
            "min_severity": "warning",
        },
    )
    assert ch.status_code == 201
    ch_id = ch.json()["id"]
    assert "SECRETTOKEN" not in ch.json()["target_masked"]

    tested = client.post(
        f"/api/v1/alerts/channels/{ch_id}/test", headers={"X-CSRF-Token": csrf}
    )
    assert tested.status_code == 200
    assert tested.json()["delivered"] is True

    assert client.delete(f"/api/v1/alerts/channels/{ch_id}", headers={"X-CSRF-Token": csrf}).status_code == 204
