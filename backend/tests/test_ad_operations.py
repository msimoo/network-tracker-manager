import json

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError as DatabaseOperationalError

from app.ad_directory import get_directory
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AdOperation, AuditEvent, AuthSession

client = TestClient(app)

ALICE = "00000000-0000-0000-0000-000000000201"
BOB = "00000000-0000-0000-0000-000000000202"
CAROL = "00000000-0000-0000-0000-000000000401"
LAB_CLIENT = "00000000-0000-0000-0000-000000000301"
PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101"

PASSWORD = "Str0ngPassphrase!2026"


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


def authenticate(role: str = "helpdesk", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={"role": role, "scopes": scopes if scopes is not None else ["ou:pilot"]},
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def audit_outcomes() -> list[str]:
    with SessionLocal() as session:
        return [event.outcome for event in session.query(AuditEvent).order_by(AuditEvent.created_at)]


def stored_operations() -> list[AdOperation]:
    with SessionLocal() as session:
        return session.query(AdOperation).all()


def reset_password(target_id: str, csrf_token: str, request_key: str, password: str = PASSWORD):
    return client.post(
        f"/api/v1/ad/users/{target_id}/reset-password",
        json={"request_key": request_key, "new_password": password},
        headers={"X-CSRF-Token": csrf_token},
    )


def unlock(target_id: str, csrf_token: str, request_key: str):
    return client.post(
        f"/api/v1/ad/users/{target_id}/unlock",
        json={"request_key": request_key},
        headers={"X-CSRF-Token": csrf_token},
    )


def test_resets_password_with_intent_recorded_before_outcome() -> None:
    csrf_token = authenticate()

    response = reset_password(ALICE, csrf_token, "reset-alice-0001")

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "succeeded"
    assert body["detail_code"] is None
    assert body["deduplicated"] is False
    assert audit_outcomes() == ["intent_recorded", "succeeded"]
    operations = stored_operations()
    assert len(operations) == 1
    assert operations[0].id == body["operation_id"]
    assert operations[0].outcome == "succeeded"
    assert operations[0].target_dn.startswith("CN=Alice Helpdesk Test,")


def test_never_persists_or_echoes_the_password() -> None:
    csrf_token = authenticate()

    response = reset_password(ALICE, csrf_token, "reset-alice-0002")

    assert PASSWORD not in response.text
    with SessionLocal() as session:
        payloads = [json.dumps(event.details) for event in session.query(AuditEvent)]
        payloads += [json.dumps(operation.__dict__, default=str) for operation in session.query(AdOperation)]
    assert all(PASSWORD not in payload for payload in payloads)


def test_unlock_reports_already_unlocked_on_second_call() -> None:
    csrf_token = authenticate()

    first = unlock(ALICE, csrf_token, "unlock-alice-0001")
    second = unlock(ALICE, csrf_token, "unlock-alice-0002")

    assert first.status_code == 200
    assert first.json()["detail_code"] is None
    assert second.status_code == 200
    assert second.json()["detail_code"] == "already_unlocked"
    assert audit_outcomes() == [
        "intent_recorded",
        "succeeded",
        "intent_recorded",
        "succeeded",
    ]


def test_password_reset_does_not_clear_an_account_lock() -> None:
    csrf_token = authenticate()

    reset_password(ALICE, csrf_token, "reset-alice-0003")

    assert get_directory().get(ALICE).account_locked is True


def test_rejects_password_below_domain_policy() -> None:
    csrf_token = authenticate()

    response = reset_password(ALICE, csrf_token, "reset-alice-0004", password="alllowercase123")

    assert response.status_code == 422
    assert response.json() == {"detail": "Password does not meet the domain password policy"}
    assert "alllowercase123" not in response.text
    assert audit_outcomes() == ["intent_recorded", "rejected"]
    operations = stored_operations()
    assert len(operations) == 1
    assert (operations[0].outcome, operations[0].detail_code) == ("rejected", "password_policy")


def test_rejects_implausibly_short_password_without_echoing_it() -> None:
    csrf_token = authenticate()

    response = reset_password(ALICE, csrf_token, "reset-alice-0005", password="Zz9-short")

    assert response.status_code == 422
    assert "Zz9-short" not in response.text
    assert stored_operations() == []
    assert audit_outcomes() == []


def test_rejects_target_outside_assigned_scope() -> None:
    csrf_token = authenticate(scopes=["ou:pilot"])

    response = unlock(CAROL, csrf_token, "unlock-carol-0001")

    assert response.status_code == 403
    assert response.json() == {"detail": "Target is outside assigned scope"}
    assert stored_operations() == []
    assert audit_outcomes() == ["rejected"]
    assert get_directory().get(CAROL).account_locked is True


def test_rejects_non_user_target() -> None:
    csrf_token = authenticate()

    response = unlock(LAB_CLIENT, csrf_token, "unlock-client-0001")

    assert response.status_code == 404
    assert response.json() == {"detail": "Directory object is not a user account"}
    assert stored_operations() == []


def test_rejects_unknown_target() -> None:
    csrf_token = authenticate()

    response = unlock("00000000-0000-0000-0000-00000000ffff", csrf_token, "unlock-missing-0001")

    assert response.status_code == 404
    assert response.json() == {"detail": "Directory object not found"}


def test_viewer_cannot_reset_password() -> None:
    csrf_token = authenticate(role="viewer")

    response = reset_password(ALICE, csrf_token, "reset-alice-0006")

    assert response.status_code == 403
    assert response.json() == {"detail": "Permission denied"}
    assert stored_operations() == []


def test_write_requires_csrf_token() -> None:
    authenticate()

    response = client.post(
        f"/api/v1/ad/users/{ALICE}/unlock",
        json={"request_key": "unlock-alice-0003"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "CSRF validation failed"}
    assert stored_operations() == []


def test_duplicate_request_returns_prior_result_without_a_second_write() -> None:
    csrf_token = authenticate()

    first = unlock(ALICE, csrf_token, "unlock-alice-0004")
    second = unlock(ALICE, csrf_token, "unlock-alice-0004")

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["deduplicated"] is True
    assert second.json()["operation_id"] == first.json()["operation_id"]
    assert second.json()["detail_code"] is None
    assert len(stored_operations()) == 1
    assert audit_outcomes() == ["intent_recorded", "succeeded", "duplicate_ignored"]


def test_reused_request_key_for_another_target_is_a_conflict() -> None:
    csrf_token = authenticate()

    unlock(ALICE, csrf_token, "shared-key-0001")
    response = unlock(BOB, csrf_token, "shared-key-0001")

    assert response.status_code == 409
    assert response.json() == {"detail": "Request key already used for a different operation"}
    assert get_directory().get(BOB).account_locked is False


def test_audit_failure_prevents_the_directory_write(monkeypatch) -> None:
    csrf_token = authenticate()
    monkeypatch.setattr(
        "app.ad.append_audit_event",
        lambda **kwargs: (_ for _ in ()).throw(DatabaseOperationalError("INSERT", {}, Exception("offline"))),
    )

    response = unlock(ALICE, csrf_token, "unlock-alice-0005")

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit storage unavailable"}
    assert stored_operations() == []
    assert get_directory().get(ALICE).account_locked is True


def test_writes_are_disabled_outside_fixture_mode(monkeypatch) -> None:
    csrf_token = authenticate()
    monkeypatch.setattr("app.ad.settings.fixture_mode", False)

    response = unlock(ALICE, csrf_token, "unlock-alice-0006")

    assert response.status_code == 503
    assert response.json() == {"detail": "Active Directory writes are disabled"}
    assert stored_operations() == []


def test_browse_requires_directory_read_permission() -> None:
    authenticate(role="network_operator", scopes=["ou:pilot"])

    response = client.get("/api/v1/ad/objects", params={"parent_id": PILOT_USERS_OU})

    assert response.status_code == 403
