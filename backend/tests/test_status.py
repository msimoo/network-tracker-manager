from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuditEvent, AuthSession, ChangePlan, Endpoint, NetworkDevice

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(ChangePlan).delete()
        session.query(AuditEvent).delete()
        session.query(Endpoint).delete()
        session.query(NetworkDevice).delete()
        session.query(AuthSession).delete()
        session.commit()


def authenticate(role: str = "platform_admin") -> None:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={"role": role, "scopes": ["ou:pilot", "site:lab-a"]},
    )
    assert response.status_code == 200


def integrations(body: dict) -> dict[str, dict]:
    return {item["key"]: item for item in body["integrations"]}


def test_reports_fixture_mode_and_disabled_collectors() -> None:
    authenticate()

    response = client.get("/api/v1/status")

    assert response.status_code == 200
    body = response.json()
    status = integrations(body)
    assert status["ad"]["mode"] == "fixture"
    assert status["ad"]["ready"] is True
    assert status["snmp"]["mode"] == "disabled"
    assert status["winrm"]["mode"] == "disabled"
    assert status["oidc"]["mode"] == "disabled"
    assert status["retention"]["mode"] == "live"
    assert status["audit"]["mode"] == "disabled"
    assert "not yet forwarded" in status["audit"]["detail"]


def test_counts_reflect_stored_rows() -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id="dev-status-1",
                name="STATUS-SW",
                site="lab-a",
                management_address="10.0.0.10",
                status="enrolled",
                collector="snmp",
            )
        )
        session.add(Endpoint(id="ep-status-1", hostname="PC-1", site="lab-a", status="enrolled"))
        session.commit()
    authenticate()

    body = client.get("/api/v1/status").json()

    assert body["counts"]["devices"] == 1
    assert body["counts"]["endpoints"] == 1
    assert body["counts"]["pending_plans"] == 0


def test_roadmap_separates_shipped_from_gated_work() -> None:
    authenticate()

    body = client.get("/api/v1/status").json()

    states = {item["status"] for item in body["roadmap"]}
    assert {"done", "ready", "planned"} <= states
    titles = {item["title"] for item in body["roadmap"]}
    assert "LDAPS cutover" in titles
    assert "WinRM inventory on real hardware" in titles


def test_reports_a_live_directory_when_configured(monkeypatch) -> None:
    monkeypatch.setattr("app.status.settings.ad_ldap_host", "dc01.example.test")
    monkeypatch.setattr("app.status.settings.ad_ldap_scope_map", {"ou:pilot": "OU=Pilot,DC=example"})
    authenticate()

    status = integrations(client.get("/api/v1/status").json())

    assert status["ad"]["mode"] == "live"
    assert "dc01.example.test" in status["ad"]["detail"]


def test_status_requires_a_session() -> None:
    response = client.get("/api/v1/status")

    assert response.status_code == 401
