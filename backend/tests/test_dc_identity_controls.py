from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AdOperation, AuditEvent, AuthSession

client = TestClient(app)

PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101"
BOB = "00000000-0000-0000-0000-000000000202"
PC_1 = "00000000-0000-0000-0000-000000000301"
GROUP_STAFF = "00000000-0000-0000-0000-000000000501"
GROUP_DOMAIN_ADMINS = "00000000-0000-0000-0000-000000000503"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(AdOperation).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.commit()


def auth(role: str = "dc_admin", scopes: list[str] | None = None) -> str:
    resp = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": f"{role}-sec1",
            "display_name": "DC Admin",
            "role": role,
            "scopes": scopes if scopes is not None else ["ou:pilot", "site:lab-a"],
        },
    )
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def test_force_password_change_expiration_and_profile_edit() -> None:
    csrf = auth()

    # Force password change
    fp = client.post(
        f"/api/v1/ad/users/{BOB}/force-password-change",
        headers={"X-CSRF-Token": csrf},
        json={"request_key": uuid4().hex},
    )
    assert fp.status_code == 200
    assert fp.json()["action"] == "force_password_change"

    # Set account expiration
    exp_date = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    exp = client.patch(
        f"/api/v1/ad/users/{BOB}/expiration",
        headers={"X-CSRF-Token": csrf},
        json={"expires_at": exp_date},
    )
    assert exp.status_code == 200
    assert exp.json()["account_expires_at"] is not None

    # Update profile + workstation logon restriction
    prof = client.patch(
        f"/api/v1/ad/users/{BOB}/profile",
        headers={"X-CSRF-Token": csrf},
        json={
            "title": "Warehouse Lead",
            "department": "Logistics",
            "telephone_number": "+1-555-0199",
            "allowed_workstations": "LAB-CLIENT-01,LAB-CLIENT-02",
        },
    )
    assert prof.status_code == 200
    body = prof.json()
    assert body["title"] == "Warehouse Lead"
    assert body["department"] == "Logistics"
    assert body["allowed_workstations"] == "LAB-CLIENT-01,LAB-CLIENT-02"


def test_bulk_csv_import_dry_run_and_execute() -> None:
    csrf = auth()
    csv_data = (
        "given_name,surname,sam_account_name,password,title,department\n"
        "Nora,Chen,nchen,StrongPass123!,Analyst,Finance\n"
        "Bad,Pass,bpass,weak,Intern,IT\n"
    )

    dry = client.post(
        "/api/v1/ad/users/bulk-import",
        headers={"X-CSRF-Token": csrf},
        json={"parent_ou_id": PILOT_USERS_OU, "csv_text": csv_data, "dry_run": True},
    )
    assert dry.status_code == 200
    assert dry.json()["succeeded"] == 1
    assert dry.json()["rejected"] == 1
    assert dry.json()["rows"][0]["status"] == "valid"

    live = client.post(
        "/api/v1/ad/users/bulk-import",
        headers={"X-CSRF-Token": csrf},
        json={"parent_ou_id": PILOT_USERS_OU, "csv_text": csv_data, "dry_run": False},
    )
    assert live.status_code == 200
    assert live.json()["succeeded"] == 1
    assert live.json()["rows"][0]["status"] == "created"

    found = client.get("/api/v1/ad/search", params={"q": "nchen"})
    assert found.status_code == 200
    assert found.json()["items"][0]["department"] == "Finance"


def test_ou_and_group_crud_and_members_viewer() -> None:
    csrf = auth()

    # View members of Pilot Staff
    members = client.get(f"/api/v1/ad/groups/{GROUP_STAFF}/members")
    assert members.status_code == 200
    assert len(members.json()["items"]) == 2

    # Create & delete custom OU
    ou = client.post(
        "/api/v1/ad/ous",
        headers={"X-CSRF-Token": csrf},
        json={"parent_ou_id": PILOT_USERS_OU, "name": "Contractors"},
    )
    assert ou.status_code == 201
    ou_id = ou.json()["id"]
    assert client.delete(f"/api/v1/ad/ous/{ou_id}", headers={"X-CSRF-Token": csrf}).status_code == 204

    # Cannot delete non-empty OU
    non_empty = client.delete(f"/api/v1/ad/ous/{PILOT_USERS_OU}", headers={"X-CSRF-Token": csrf})
    assert non_empty.status_code == 409

    # Create & delete custom group; protected group deletion refused
    grp = client.post(
        "/api/v1/ad/groups",
        headers={"X-CSRF-Token": csrf},
        json={"parent_ou_id": PILOT_USERS_OU, "name": "VPN Users"},
    )
    assert grp.status_code == 201
    assert client.delete(f"/api/v1/ad/groups/{grp.json()['id']}", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.delete(f"/api/v1/ad/groups/{GROUP_DOMAIN_ADMINS}", headers={"X-CSRF-Token": csrf}).status_code == 403


def test_laps_retrieval_requires_permission_and_audits_without_secret() -> None:
    # Helpdesk cannot read LAPS
    hd_csrf = auth(role="helpdesk")
    denied = client.post(
        f"/api/v1/ad/computers/{PC_1}/laps",
        headers={"X-CSRF-Token": hd_csrf},
        json={"reason": "Ticket INC-42 troubleshooting"},
    )
    assert denied.status_code == 403

    csrf = auth(role="dc_admin")
    resp = client.post(
        f"/api/v1/ad/computers/{PC_1}/laps",
        headers={"X-CSRF-Token": csrf},
        json={"reason": "Ticket INC-42 local admin recovery"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["computer_name"] == "LAB-CLIENT-01"
    assert body["password"]

    with SessionLocal() as session:
        events = session.query(AuditEvent).filter(AuditEvent.action == "computer.laps_read").all()
        assert len(events) == 1
        assert "INC-42" in events[0].details["reason"]
        assert body["password"] not in str(events[0].details)
