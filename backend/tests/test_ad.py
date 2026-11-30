from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuthSession

client = TestClient(app)

LAB_OU = "00000000-0000-0000-0000-000000000100"
PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(AuthSession).delete()
        session.commit()


def authenticate(scopes: list[str], role: str = "viewer") -> None:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={"role": role, "scopes": scopes},
    )
    assert response.status_code == 200


def test_lists_root_objects_with_cursor_pagination() -> None:
    authenticate(["ou:pilot"])

    first_page = client.get("/api/v1/ad/objects", params={"limit": 1})
    assert first_page.status_code == 200
    assert first_page.json()["items"][0]["name"] == "AD-NMS Lab"
    assert first_page.json()["next_cursor"] is None

    page_one = client.get("/api/v1/ad/objects", params={"parent_id": LAB_OU, "limit": 1})
    page_two = client.get(
        "/api/v1/ad/objects",
        params={"parent_id": LAB_OU, "limit": 1, "cursor": page_one.json()["next_cursor"]},
    )

    assert page_one.json()["items"][0]["name"] == "Pilot Users"
    assert page_two.status_code == 200
    assert page_two.json()["items"][0]["name"] == "Pilot Computers"


def test_lists_children_by_stable_parent_id() -> None:
    authenticate(["ou:pilot"])

    response = client.get("/api/v1/ad/objects", params={"parent_id": LAB_OU})

    assert response.status_code == 200
    names = [item["name"] for item in response.json()["items"]]
    assert names == ["Pilot Users", "Pilot Computers"]


def test_reports_lock_state_for_users() -> None:
    authenticate(["ou:pilot"])

    response = client.get("/api/v1/ad/objects", params={"parent_id": PILOT_USERS_OU})

    assert response.status_code == 200
    lock_state = {item["name"]: item["account_locked"] for item in response.json()["items"]}
    assert lock_state == {
        "Alice Helpdesk Test": True,
        "Bob Warehouse": False,
        "Dave Finance": False,
        "Erin Temp": False,
        "svc-backup": False,
    }


def test_hides_objects_outside_assigned_scope() -> None:
    authenticate(["ou:legacy"])

    response = client.get("/api/v1/ad/objects", params={"parent_id": LAB_OU})

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["Legacy Users"]


def test_rejects_invalid_cursor() -> None:
    authenticate(["ou:pilot"])

    response = client.get("/api/v1/ad/objects", params={"cursor": "not-a-cursor"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid cursor"}


def test_summarizes_scoped_objects() -> None:
    authenticate(["ou:pilot"])

    response = client.get("/api/v1/ad/summary")

    assert response.status_code == 200
    assert response.json() == {"ous": 3, "users": 5, "computers": 2, "locked_users": 1}


def test_summary_counts_only_the_assigned_scope() -> None:
    authenticate(["ou:legacy"])

    response = client.get("/api/v1/ad/summary")

    assert response.status_code == 200
    assert response.json() == {"ous": 2, "users": 1, "computers": 0, "locked_users": 1}


def test_denies_directory_read_without_permission() -> None:
    response = client.get("/api/v1/ad/objects")

    assert response.status_code == 401
