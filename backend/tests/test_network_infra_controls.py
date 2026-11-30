from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    AuditEvent,
    AuthSession,
    DhcpLease,
    DnsRecord,
    Endpoint,
    LatencyProbe,
    NetworkDevice,
    NetworkInterface,
    PortBounceRequest,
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
            PortBounceRequest,
            LatencyProbe,
            DnsRecord,
            DhcpLease,
            NetworkInterface,
            NetworkDevice,
            Endpoint,
            AuditEvent,
            AuthSession,
        ):
            session.query(model).delete()
        session.add(
            Endpoint(
                id="ep-lan-1",
                hostname="LAB-CLIENT-01",
                site="lab-a",
                ip_address="192.168.50.10",
                status="ok",
            )
        )
        session.add(
            NetworkDevice(
                id="sw-1",
                name="LAB-CORE-01",
                site="lab-a",
                management_address="10.20.0.11",
                collector="fixture",
                status="ok",
            )
        )
        session.add_all(
            [
                NetworkInterface(
                    id="if-access",
                    device_id="sw-1",
                    if_index=1,
                    name="Gi1/0/1",
                    classification="access",
                ),
                NetworkInterface(
                    id="if-uplink",
                    device_id="sw-1",
                    if_index=48,
                    name="Gi1/0/48",
                    classification="uplink",
                ),
            ]
        )
        session.commit()


def auth(subject: str = "dc-admin-1", role: str = "dc_admin") -> str:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": subject,
            "display_name": subject,
            "role": role,
            "scopes": ["ou:pilot", "site:lab-a"],
        },
    )
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def test_lan_scanner_classifies_managed_and_rogue_hosts(monkeypatch) -> None:
    def fake_probe(ip_str: str, timeout: float = 0.25):
        if ip_str == "192.168.50.10":
            return (ip_str, "LAB-CLIENT-01.example.test", [445, 5985])
        if ip_str == "192.168.50.11":
            return (ip_str, "unknown-laptop", [22, 80])
        return None

    monkeypatch.setattr("app.network_infra.probe_lan_host", fake_probe)
    csrf = auth()

    # Rejects oversized CIDR
    too_big = client.post(
        "/api/v1/network/scan",
        headers={"X-CSRF-Token": csrf},
        json={"cidr": "10.0.0.0/16", "site": "lab-a"},
    )
    assert too_big.status_code == 422

    scan = client.post(
        "/api/v1/network/scan",
        headers={"X-CSRF-Token": csrf},
        json={"cidr": "192.168.50.0/28", "site": "lab-a"},
    )
    assert scan.status_code == 200
    body = scan.json()
    assert body["rogue_count"] == 1
    by_ip = {item["ip_address"]: item for item in body["discovered"]}
    assert by_ip["192.168.50.10"]["classification"] == "managed"
    assert by_ip["192.168.50.11"]["classification"] == "rogue"


def test_port_bounce_blocks_uplink_and_requires_two_person_approval() -> None:
    csrf_req = auth(subject="operator-a")

    # Uplink port is strictly blocked
    blocked = client.post(
        "/api/v1/network/interfaces/if-uplink/bounce-requests",
        headers={"X-CSRF-Token": csrf_req},
        json={"reason": "Testing uplink bounce block"},
    )
    assert blocked.status_code == 403

    # Access port creates pending request
    created = client.post(
        "/api/v1/network/interfaces/if-access/bounce-requests",
        headers={"X-CSRF-Token": csrf_req},
        json={"reason": "PoE phone frozen on desk 12"},
    )
    assert created.status_code == 201
    req_id = created.json()["id"]

    # Same operator cannot approve own request
    self_approve = client.post(
        f"/api/v1/network/bounce-requests/{req_id}/approve",
        headers={"X-CSRF-Token": csrf_req},
    )
    assert self_approve.status_code == 403

    # Second operator approves and executes
    csrf_app = auth(subject="operator-b")
    approved = client.post(
        f"/api/v1/network/bounce-requests/{req_id}/approve",
        headers={"X-CSRF-Token": csrf_app},
    )
    assert approved.status_code == 200
    assert approved.json()["state"] == "executed"
    assert approved.json()["approved_by"] == "operator-b"


def test_smb_and_ldap_latency_probes(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.network_infra.measure_tcp_probe",
        lambda host, port, timeout=2.0: (True, 4.25, f"TCP {port} handshake succeeded in 4.25 ms"),
    )
    csrf = auth()

    for ptype, target in (("ldap", "dc01.example.test"), ("smb", "fs01.example.test")):
        resp = client.post(
            "/api/v1/network/probes/run",
            headers={"X-CSRF-Token": csrf},
            json={"probe_type": ptype, "target": target, "site": "lab-a"},
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        assert resp.json()["latency_ms"] == 4.25

    history = client.get("/api/v1/network/probes")
    assert history.status_code == 200
    assert len(history.json()) == 2


def test_dns_records_and_dhcp_leases_crud() -> None:
    csrf = auth()

    # DNS A record create, list, delete
    dns = client.post(
        "/api/v1/network/dns-records",
        headers={"X-CSRF-Token": csrf},
        json={
            "zone": "example.test",
            "name": "files01",
            "record_type": "A",
            "value": "192.168.50.5",
            "ttl": 3600,
            "site": "lab-a",
        },
    )
    assert dns.status_code == 201
    dns_id = dns.json()["id"]
    assert len(client.get("/api/v1/network/dns-records").json()) == 1
    assert client.delete(f"/api/v1/network/dns-records/{dns_id}", headers={"X-CSRF-Token": csrf}).status_code == 204

    # DHCP lease create, convert to reservation, delete
    lease = client.post(
        "/api/v1/network/dhcp-leases",
        headers={"X-CSRF-Token": csrf},
        json={
            "scope_name": "VLAN10-Workstations",
            "site": "lab-a",
            "ip_address": "192.168.50.42",
            "mac_address": "aa-bb-cc-dd-ee-42",
            "hostname": "FIN-PC-42",
            "reserved": False,
        },
    )
    assert lease.status_code == 201
    lease_id = lease.json()["id"]
    assert lease.json()["mac_address"] == "AA:BB:CC:DD:EE:42"

    reserved = client.patch(
        f"/api/v1/network/dhcp-leases/{lease_id}",
        headers={"X-CSRF-Token": csrf},
        json={"reserved": True},
    )
    assert reserved.status_code == 200
    assert reserved.json()["reserved"] is True
    assert reserved.json()["state"] == "reserved"
    assert client.delete(f"/api/v1/network/dhcp-leases/{lease_id}", headers={"X-CSRF-Token": csrf}).status_code == 204
