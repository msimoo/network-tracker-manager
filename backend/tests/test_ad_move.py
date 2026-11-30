from fastapi.testclient import TestClient

from app.ad_directory import get_directory
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AdOperation, AuditEvent, AuthSession

client = TestClient(app)

ALICE = "00000000-0000-0000-0000-000000000201"
PILOT_USERS = "00000000-0000-0000-0000-000000000101"
PILOT_COMPUTERS = "00000000-0000-0000-0000-000000000102"
LEGACY_USERS = "00000000-0000-0000-0000-000000000103"
ALICE_DN = "CN=Alice Helpdesk Test,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test"
COMPUTERS_DN = "OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(AuditEvent).delete()
        session.query(AdOperation).delete()
        session.query(AuthSession).delete()
        session.commit()


def authenticate(role: str = "platform_admin", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={"role": role, "scopes": scopes if scopes is not None else ["ou:pilot"]},
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def move(
    csrf: str,
    destination: str = PILOT_COMPUTERS,
    expected_dn: str = ALICE_DN,
    request_key: str = "move-alice-0001",
):
    return client.post(
        f"/api/v1/ad/users/{ALICE}/move",
        json={
            "destination_id": destination,
            "expected_dn": expected_dn,
            "request_key": request_key,
        },
        headers={"X-CSRF-Token": csrf},
    )


def test_moves_a_user_to_an_authorized_ou() -> None:
    csrf = authenticate()

    response = move(csrf)

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "succeeded"
    assert body["new_distinguished_name"] == f"CN=Alice Helpdesk Test,{COMPUTERS_DN}"
    moved = get_directory().get(ALICE)
    assert moved.parent_id == PILOT_COMPUTERS
    assert moved.name == "Alice Helpdesk Test"


def test_expected_dn_guards_against_a_stale_review() -> None:
    csrf = authenticate()

    response = move(csrf, expected_dn="CN=Alice Helpdesk Test,OU=Legacy Users,DC=example,DC=test")

    assert response.status_code == 409
    assert response.json() == {"detail": "Target changed since review"}
    assert get_directory().get(ALICE).parent_id == PILOT_USERS


def test_destination_must_be_an_ou() -> None:
    csrf = authenticate()

    response = move(csrf, destination=ALICE)

    assert response.status_code == 422
    assert response.json() == {"detail": "Destination is not an organizational unit"}


def test_destination_outside_scope_is_denied() -> None:
    csrf = authenticate()

    response = move(csrf, destination=LEGACY_USERS)

    assert response.status_code == 403
    assert response.json() == {"detail": "Destination is outside assigned scope"}


def test_same_parent_is_a_conflict() -> None:
    csrf = authenticate()

    response = move(csrf, destination=PILOT_USERS)

    assert response.status_code == 409
    assert response.json() == {"detail": "Target is already in that OU"}


def test_helpdesk_cannot_move_accounts() -> None:
    csrf = authenticate(role="helpdesk")

    response = move(csrf)

    assert response.status_code == 403
    assert response.json() == {"detail": "Permission denied"}


def test_repeating_a_request_key_replays_the_original_result() -> None:
    csrf = authenticate()

    first = move(csrf)
    second = move(csrf)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["operation_id"] == first.json()["operation_id"]
    assert second.json()["deduplicated"] is True


def test_move_is_audited_before_and_after_the_write() -> None:
    csrf = authenticate()
    move(csrf)

    with SessionLocal() as session:
        events = (
            session.query(AuditEvent)
            .filter(AuditEvent.action == "move")
            .order_by(AuditEvent.created_at)
            .all()
        )

    assert [event.outcome for event in events] == ["intent_recorded", "succeeded"]
    assert events[0].details["destination"] == COMPUTERS_DN
