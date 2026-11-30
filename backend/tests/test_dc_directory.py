from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AdOperation, AuditEvent, AuthSession

client = TestClient(app)

PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101"
PILOT_COMPUTERS_OU = "00000000-0000-0000-0000-000000000102"
LEGACY_USERS_OU = "00000000-0000-0000-0000-000000000103"
ALICE = "00000000-0000-0000-0000-000000000201"
BOB = "00000000-0000-0000-0000-000000000202"
SVC_BACKUP = "00000000-0000-0000-0000-000000000204"
PC_1 = "00000000-0000-0000-0000-000000000301"
GROUP_STAFF = "00000000-0000-0000-0000-000000000501"
GROUP_FINANCE = "00000000-0000-0000-0000-000000000502"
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


def authenticate(role: str = "dc_admin", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": f"{role}-tester",
            "display_name": "DC Admin",
            "role": role,
            "scopes": scopes if scopes is not None else ["ou:pilot", "site:lab-a"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def key() -> str:
    return uuid4().hex


def test_search_finds_users_computers_and_groups_within_scope() -> None:
    authenticate()

    all_hits = client.get("/api/v1/ad/search", params={"q": "lab"})
    assert all_hits.status_code == 200
    names = [item["name"] for item in all_hits.json()["items"]]
    assert "LAB-CLIENT-01" in names
    assert "LAB-CLIENT-02" in names

    # Out-of-scope user Carol Legacy must never appear
    legacy = client.get("/api/v1/ad/search", params={"q": "Carol"})
    assert legacy.status_code == 200
    assert legacy.json()["items"] == []

    # Type filtering works
    groups_only = client.get("/api/v1/ad/search", params={"q": "pilot", "object_type": "group"})
    assert groups_only.status_code == 200
    assert [item["name"] for item in groups_only.json()["items"]] == ["Pilot Staff"]


def test_dc_admin_creates_user_and_enforces_policy_and_uniqueness() -> None:
    csrf = authenticate()

    weak = client.post(
        "/api/v1/ad/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "parent_ou_id": PILOT_USERS_OU,
            "given_name": "Jane",
            "surname": "Doe",
            "sam_account_name": "jdoe",
            "password": "alllowercasepassword",
            "request_key": key(),
        },
    )
    assert weak.status_code == 422

    req_key = key()
    created = client.post(
        "/api/v1/ad/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "parent_ou_id": PILOT_USERS_OU,
            "given_name": "Jane",
            "surname": "Doe",
            "sam_account_name": "jdoe",
            "password": "ValidPassword123!",
            "request_key": req_key,
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "Jane Doe"
    assert body["sam_account_name"] == "jdoe"
    assert body["enabled"] is True

    # Duplicate logon name is rejected
    dup = client.post(
        "/api/v1/ad/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "parent_ou_id": PILOT_USERS_OU,
            "given_name": "John",
            "surname": "Doe",
            "sam_account_name": "jdoe",
            "password": "ValidPassword123!",
            "request_key": key(),
        },
    )
    assert dup.status_code == 409

    # Out-of-scope OU is denied
    out_of_scope = client.post(
        "/api/v1/ad/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "parent_ou_id": LEGACY_USERS_OU,
            "given_name": "Other",
            "surname": "User",
            "sam_account_name": "ouser",
            "password": "ValidPassword123!",
            "request_key": key(),
        },
    )
    assert out_of_scope.status_code == 403

    # Password never appears in audit log
    with SessionLocal() as session:
        events = session.query(AuditEvent).all()
        assert all("ValidPassword123!" not in str(event.details) for event in events)


def test_helpdesk_cannot_create_users_or_manage_groups() -> None:
    csrf = authenticate(role="helpdesk", scopes=["ou:pilot"])

    create_resp = client.post(
        "/api/v1/ad/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "parent_ou_id": PILOT_USERS_OU,
            "given_name": "Blocked",
            "surname": "User",
            "sam_account_name": "buser",
            "password": "ValidPassword123!",
            "request_key": key(),
        },
    )
    assert create_resp.status_code == 403

    group_resp = client.post(
        f"/api/v1/ad/groups/{GROUP_FINANCE}/members",
        headers={"X-CSRF-Token": csrf},
        json={"member_id": BOB, "request_key": key()},
    )
    assert group_resp.status_code == 403


def test_single_user_disable_blocks_protected_accounts() -> None:
    csrf = authenticate()

    protected = client.post(
        f"/api/v1/ad/users/{SVC_BACKUP}/disable",
        headers={"X-CSRF-Token": csrf},
        json={"request_key": key()},
    )
    assert protected.status_code == 403
    assert "Protected account" in protected.json()["detail"]

    ok = client.post(
        f"/api/v1/ad/users/{BOB}/disable",
        headers={"X-CSRF-Token": csrf},
        json={"request_key": key()},
    )
    assert ok.status_code == 200
    assert ok.json()["outcome"] == "succeeded"


def test_group_membership_add_remove_and_protected_group_guard() -> None:
    csrf = authenticate()

    groups = client.get("/api/v1/ad/groups")
    assert groups.status_code == 200
    by_name = {item["name"]: item for item in groups.json()["items"]}
    assert by_name["Domain Admins"]["protected"] is True
    assert by_name["Finance Share"]["protected"] is False

    # Protected group mutation is always refused
    blocked = client.post(
        f"/api/v1/ad/groups/{GROUP_DOMAIN_ADMINS}/members",
        headers={"X-CSRF-Token": csrf},
        json={"member_id": BOB, "request_key": key()},
    )
    assert blocked.status_code == 403
    assert "protected" in blocked.json()["detail"].lower()

    # Add Bob to Finance Share
    added = client.post(
        f"/api/v1/ad/groups/{GROUP_FINANCE}/members",
        headers={"X-CSRF-Token": csrf},
        json={"member_id": BOB, "request_key": key()},
    )
    assert added.status_code == 200
    assert added.json()["outcome"] == "succeeded"

    user_groups = client.get(f"/api/v1/ad/users/{BOB}/groups")
    assert user_groups.status_code == 200
    assert {item["name"] for item in user_groups.json()["items"]} == {"Pilot Staff", "Finance Share"}

    # Remove Bob from Finance Share
    removed = client.delete(
        f"/api/v1/ad/groups/{GROUP_FINANCE}/members/{BOB}",
        params={"request_key": key()},
        headers={"X-CSRF-Token": csrf},
    )
    assert removed.status_code == 200
    assert removed.json()["outcome"] == "succeeded"

    after = client.get(f"/api/v1/ad/users/{BOB}/groups")
    assert {item["name"] for item in after.json()["items"]} == {"Pilot Staff"}


def test_computer_lifecycle_disable_enable_and_move() -> None:
    csrf = authenticate()

    computers = client.get("/api/v1/ad/computers")
    assert computers.status_code == 200
    assert [item["name"] for item in computers.json()["items"]] == ["LAB-CLIENT-01", "LAB-CLIENT-02"]
    pc = computers.json()["items"][0]

    disabled = client.post(
        f"/api/v1/ad/computers/{PC_1}/disable",
        headers={"X-CSRF-Token": csrf},
        json={"request_key": key()},
    )
    assert disabled.status_code == 200
    assert disabled.json()["action"] == "computer_disable"

    enabled = client.post(
        f"/api/v1/ad/computers/{PC_1}/enable",
        headers={"X-CSRF-Token": csrf},
        json={"request_key": key()},
    )
    assert enabled.status_code == 200
    assert enabled.json()["action"] == "computer_enable"

    moved = client.post(
        f"/api/v1/ad/computers/{PC_1}/move",
        headers={"X-CSRF-Token": csrf},
        json={
            "destination_id": PILOT_USERS_OU,
            "expected_dn": pc["distinguished_name"],
            "request_key": key(),
        },
    )
    assert moved.status_code == 200
    assert "OU=Pilot Users" in moved.json()["new_distinguished_name"]
