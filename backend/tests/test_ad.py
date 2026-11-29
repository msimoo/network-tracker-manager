from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuthSession

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(AuthSession).delete()
        session.commit()


def authenticate(scopes: list[str]) -> None:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={"role": "viewer", "scopes": scopes},
    )
    assert response.status_code == 200


def test_lists_root_objects_with_cursor_pagination() -> None:
    authenticate(["ou:pilot"])

    first_page = client.get("/api/v1/ad/objects", params={"limit": 1})
    second_page = client.get(
        "/api/v1/ad/objects",
        params={"limit": 1, "cursor": first_page.json()["next_cursor"]},
    )

    assert first_page.status_code == 200
    assert first_page.json()["items"][0]["name"] == "Pilot Users"
    assert second_page.status_code == 200
    assert second_page.json()["items"][0]["name"] == "Pilot Computers"
    assert second_page.json()["next_cursor"] is None


def test_lists_children_by_stable_parent_id() -> None:
    authenticate(["ou:pilot"])

    response = client.get(
        "/api/v1/ad/objects",
        params={"parent_id": "00000000-0000-0000-0000-000000000101"},
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["object_type"] == "user"
    assert response.json()["items"][0]["id"] == "00000000-0000-0000-0000-000000000201"


def test_rejects_invalid_cursor() -> None:
    authenticate(["ou:pilot"])

    response = client.get("/api/v1/ad/objects", params={"cursor": "not-a-cursor"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid cursor"}


def test_denies_directory_scope_mismatch() -> None:
    authenticate(["ou:other"])

    response = client.get("/api/v1/ad/objects")

    assert response.status_code == 403
    assert response.json() == {"detail": "Target is outside assigned scope"}
