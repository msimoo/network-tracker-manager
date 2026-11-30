from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AdOperation, AuditEvent, AuthSession

client = TestClient(app)

ALICE = "00000000-0000-0000-0000-000000000201"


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


def test_activity_feed_lists_newest_first_with_a_limit() -> None:
    helpdesk_csrf = authenticate(role="helpdesk")
    unlock = client.post(
        f"/api/v1/ad/users/{ALICE}/unlock",
        json={"request_key": "activity-key-0001"},
        headers={"X-CSRF-Token": helpdesk_csrf},
    )
    assert unlock.status_code == 200
    authenticate(role="platform_admin")

    response = client.get("/api/v1/audit/events", params={"limit": 1})

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["action"] == "unlock"
    assert items[0]["outcome"] == "succeeded"
    assert items[0]["actor_subject"] == "fixture-user"


def test_activity_feed_requires_audit_permission() -> None:
    authenticate(role="helpdesk")

    response = client.get("/api/v1/audit/events")

    assert response.status_code == 403
    assert response.json() == {"detail": "Permission denied"}


def test_activity_feed_rejects_an_oversized_limit() -> None:
    authenticate()

    response = client.get("/api/v1/audit/events", params={"limit": 500})

    assert response.status_code == 422


def test_activity_feed_is_empty_before_any_action() -> None:
    authenticate()

    response = client.get("/api/v1/audit/events")

    assert response.status_code == 200
    assert response.json() == {"items": []}
