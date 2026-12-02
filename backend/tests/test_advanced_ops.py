from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AssetRecord,
    AuditEvent,
    AuthSession,
    CloudSyncRecord,
    EdrIncident,
    Endpoint,
    FirewallBlock,
    ItTicket,
    NetflowRecord,
    NetworkDevice,
    PatchAdvisory,
    SshHost,
    SwitchPortEntry,
    WifiAccessPoint,
    WorkflowRun,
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
            PatchAdvisory,
            SshHost,
            NetflowRecord,
            EdrIncident,
            WifiAccessPoint,
            CloudSyncRecord,
            WorkflowRun,
            SwitchPortEntry,
            FirewallBlock,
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
                id="sw-adv-1",
                name="Cisco-Adv",
                site="lab-a",
                management_address="192.0.2.5",
                status="ok",
                collector="snmp",
            )
        )
        session.add(
            SwitchPortEntry(
                id="port-adv-2",
                device_id="sw-adv-1",
                device_name="Cisco-Adv",
                site="lab-a",
                port_name="Gi0/2",
                admin_status="up",
                oper_status="up",
                vlan_id=10,
                connected_hostname="CLINIC-01",
            )
        )
        session.add(
            SwitchPortEntry(
                id="port-adv-1",
                device_id="sw-adv-1",
                device_name="Cisco-Adv",
                site="lab-a",
                port_name="Gi0/1",
                admin_status="up",
                oper_status="up",
                vlan_id=1,
                connected_hostname="UPLINK-GATEWAY",
            )
        )
        session.add(
            Endpoint(
                id="ep-adv-1",
                hostname="CLINIC-01",
                site="lab-a",
                ip_address="192.0.2.60",
                mac_address="AA:BB:CC:DD:EE:60",
                online=True,
                status="ok",
            )
        )
        session.add(
            AssetRecord(
                id="asset-adv-1",
                asset_tag="HOSP-CL-01",
                device_type="pc",
                hostname="CLINIC-01",
                serial_number="CND1234567",
                department="Clinic",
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


def test_all_11_advanced_ops_features() -> None:
    csrf = auth()
    headers = {"X-CSRF-Token": csrf}

    # 1. In-browser RDP/VNC session broker
    rem = client.post(
        "/api/v1/advanced/remote-session",
        headers=headers,
        json={"target_host": "192.0.2.60", "protocol": "rdp", "port": 3389, "site": "lab-a"},
    )
    assert rem.status_code == 200
    assert rem.json()["session_id"].startswith("rem-")

    # 2. Patch Management (WSUS / CVE)
    scanned = client.post("/api/v1/advanced/patches/scan?site=lab-a", headers=headers)
    assert scanned.status_code == 200
    assert len(scanned.json()) >= 4
    pid = scanned.json()[0]["id"]
    pushed = client.post(f"/api/v1/advanced/patches/{pid}/approve-push", headers=headers)
    assert pushed.status_code == 200
    assert pushed.json()["status"] == "deployed"

    # 3. Linux / macOS SSH Fleet
    ssh = client.post(
        "/api/v1/advanced/ssh/hosts",
        headers=headers,
        json={
            "hostname": "LAB-NAS-LNX",
            "ip_address": "192.0.2.15",
            "port": 22,
            "username": "root",
            "os_family": "linux",
            "site": "lab-a",
        },
    )
    assert ssh.status_code == 201
    ssh_id = ssh.json()["id"]
    out = client.post(
        f"/api/v1/advanced/ssh/hosts/{ssh_id}/exec",
        headers=headers,
        json={"command": "list_packages"},
    )
    assert out.status_code == 200
    assert "openssh-server" in out.json()["last_command_output"]

    # 4. Dynamic VLAN & 802.1X (blocks uplink, allows access port)
    blocked_uplink = client.post(
        "/api/v1/advanced/switches/ports/port-adv-1/vlan",
        headers=headers,
        json={"vlan_id": 30, "dot1x_mode": "auto", "reason": "Test uplink protection"},
    )
    assert blocked_uplink.status_code == 409
    vlan = client.post(
        "/api/v1/advanced/switches/ports/port-adv-2/vlan",
        headers=headers,
        json={"vlan_id": 30, "dot1x_mode": "auto", "reason": "Move clinic PC to VLAN 30"},
    )
    assert vlan.status_code == 200
    assert vlan.json()["new_vlan"] == 30

    # 5. NetFlow Top Talkers
    flows = client.post("/api/v1/advanced/netflow/sample?site=lab-a", headers=headers)
    assert flows.status_code == 200
    assert len(flows.json()) >= 5

    # 6. EDR Auto-Isolation
    edr = client.post(
        "/api/v1/advanced/edr/incidents",
        headers=headers,
        json={
            "provider": "Microsoft Defender for Endpoint",
            "site": "lab-a",
            "hostname": "CLINIC-01",
            "threat_name": "Ransomware.Behavior",
            "severity": "critical",
            "auto_isolate": True,
        },
    )
    assert edr.status_code == 201
    assert edr.json()["auto_isolated"] is True
    assert edr.json()["status"] == "isolated"

    # 7. Onboarding & Offboarding Wizard
    onb = client.post(
        "/api/v1/advanced/workflows/onboarding",
        headers=headers,
        json={
            "employee_name": "Dr. Kareem Adel",
            "sam_account_name": "kadel",
            "department": "Clinic",
            "groups": ["Domain Users", "Clinic"],
            "assign_asset_tag": "HOSP-CL-01",
            "site": "lab-a",
        },
    )
    assert onb.status_code == 201
    assert "HOSP-CL-01" in onb.json()["steps_summary"]

    offb = client.post(
        "/api/v1/advanced/workflows/offboarding",
        headers=headers,
        json={
            "employee_name": "Dr. Kareem Adel",
            "sam_account_name": "kadel",
            "department": "Clinic",
            "reclaim_asset_tag": "HOSP-CL-01",
            "site": "lab-a",
        },
    )
    assert offb.status_code == 201

    # 8. Hybrid Cloud Sync (Entra ID / Intune)
    cloud = client.post(
        "/api/v1/advanced/cloud/sync",
        headers=headers,
        json={"tenant_name": "example.onmicrosoft.com", "site": "lab-a"},
    )
    assert cloud.status_code == 200
    assert cloud.json()["compliant_devices"] >= 1

    # 9. Automated Hardware Warranty Lookup (HP detected from CND* serial)
    war = client.post("/api/v1/advanced/warranty/lookup/asset-adv-1", headers=headers)
    assert war.status_code == 200
    assert "HP" in war.json()["vendor"]
    assert war.json()["days_remaining"] > 0

    # 10. Wi-Fi Heatmap & AP Poll
    aps = client.post("/api/v1/advanced/wifi/aps/poll?site=lab-a", headers=headers)
    assert aps.status_code == 200
    assert len(aps.json()) == 5

    # 11. Central NOC Wallboard Summary
    noc = client.get("/api/v1/advanced/noc/summary?site=lab-a")
    assert noc.status_code == 200
    nb = noc.json()
    assert nb["wifi_aps_total"] == 5
    assert nb["open_edr_incidents"] == 1
    assert len(nb["top_talkers"]) >= 5
