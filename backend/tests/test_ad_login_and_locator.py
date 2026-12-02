from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuditEvent, AuthSession, Endpoint

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(Endpoint).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.add_all(
            [
                Endpoint(
                    id="ep-loc-1",
                    hostname="RADIOLOGY1",
                    site="lab-a",
                    ip_address="192.0.2.71",
                    logged_in_user="EXAMPLE\\dr.sara",
                    online=True,
                    status="ok",
                ),
                Endpoint(
                    id="ep-loc-2",
                    hostname="PHARMACY1",
                    site="lab-a",
                    ip_address="192.0.2.52",
                    logged_in_user="EXAMPLE\\mohamed",
                    online=True,
                    status="ok",
                ),
            ]
        )
        session.commit()


def test_ad_login_maps_groups_to_role_and_sets_cookies(monkeypatch) -> None:
    from app.config import get_settings

    cfg = get_settings().model_copy(
        update={
            "ad_login_enabled": True,
            "ad_login_role_map": {"Domain Admins": "dc_admin", "Helpdesk": "helpdesk"},
            "ad_login_scope_map": {"Domain Admins": ["ou:pilot", "site:lab-a"]},
        }
    )
    monkeypatch.setattr("app.auth.get_settings", lambda: cfg)
    monkeypatch.setattr(
        "app.auth.authenticate_ad_credentials",
        lambda u, p: ("momer", "Mohamed Omer", ["Domain Admins"])
        if p == "CorrectPass!"
        else (_ for _ in ()).throw(ValueError("Invalid Active Directory username or password")),
    )

    bad = client.post(
        "/api/v1/auth/ad-login", json={"username": "momer", "password": "wrong"}
    )
    assert bad.status_code == 401

    ok = client.post(
        "/api/v1/auth/ad-login", json={"username": "momer", "password": "CorrectPass!"}
    )
    assert ok.status_code == 200
    assert ok.json()["role"] == "dc_admin"
    assert ok.json()["scopes"] == ["ou:pilot", "site:lab-a"]

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["subject"] == "momer"


def test_locate_user_and_rdp_download() -> None:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={"role": "dc_admin", "scopes": ["ou:pilot", "site:lab-a"]},
    )
    assert resp.status_code == 200

    found = client.get("/api/v1/endpoints/locate-user", params={"q": "dr.sara"})
    assert found.status_code == 200
    assert [item["hostname"] for item in found.json()] == ["RADIOLOGY1"]

    rdp = client.get("/api/v1/endpoints/ep-loc-1/rdp")
    assert rdp.status_code == 200
    assert "full address:s:192.0.2.71" in rdp.text
    assert "RADIOLOGY1.rdp" in rdp.headers["content-disposition"]
