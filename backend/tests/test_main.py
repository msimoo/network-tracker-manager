from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError
from sqlalchemy.exc import OperationalError as DatabaseOperationalError

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuditEvent, AuthSession, FixtureResult

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.query(FixtureResult).delete()
        session.commit()


def authenticate(role: str = "platform_admin", scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={"role": role, "scopes": scopes or ["fixture:local"]},
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_liveness() -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_session_reports_identity() -> None:
    authenticate()

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 200
    assert response.json()["role"] == "platform_admin"
    assert response.json()["scopes"] == ["fixture:local"]


def test_oidc_login_is_gated_until_configured() -> None:
    response = client.get("/api/v1/auth/login")

    assert response.status_code == 503
    assert response.json() == {"detail": "OIDC is not configured"}


def test_unauthenticated_write_is_denied(monkeypatch) -> None:
    dispatch = Mock()
    monkeypatch.setattr("app.main.record_fixture_result.apply_async", dispatch)

    response = client.post("/api/v1/fixtures/jobs", json={"payload": "blocked"})

    assert response.status_code == 401
    dispatch.assert_not_called()


def test_viewer_write_is_denied(monkeypatch) -> None:
    csrf_token = authenticate(role="viewer")
    dispatch = Mock()
    monkeypatch.setattr("app.main.record_fixture_result.apply_async", dispatch)

    response = client.post(
        "/api/v1/fixtures/jobs",
        json={"payload": "blocked"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 403
    dispatch.assert_not_called()


def test_out_of_scope_write_is_denied(monkeypatch) -> None:
    csrf_token = authenticate(scopes=["fixture:other"])
    dispatch = Mock()
    monkeypatch.setattr("app.main.record_fixture_result.apply_async", dispatch)

    response = client.post(
        "/api/v1/fixtures/jobs",
        json={"payload": "blocked"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 403
    dispatch.assert_not_called()


def test_csrf_is_required(monkeypatch) -> None:
    authenticate()
    dispatch = Mock()
    monkeypatch.setattr("app.main.record_fixture_result.apply_async", dispatch)

    response = client.post("/api/v1/fixtures/jobs", json={"payload": "blocked"})

    assert response.status_code == 403
    dispatch.assert_not_called()


def test_expired_session_is_denied() -> None:
    authenticate()
    with SessionLocal() as session:
        auth_session = session.query(AuthSession).one()
        auth_session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        session.commit()

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401


def test_fixture_job_records_result_and_audit() -> None:
    csrf_token = authenticate()

    response = client.post(
        "/api/v1/fixtures/jobs",
        json={"payload": "worker-ready"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 202
    with SessionLocal() as session:
        result = session.get(FixtureResult, response.json()["job_id"])
        audit_outcomes = [event.outcome for event in session.query(AuditEvent).order_by(AuditEvent.created_at)]
    assert result is not None
    assert result.payload == "worker-ready"
    assert audit_outcomes == ["intent_recorded", "dispatched"]


def test_fixture_job_rejects_empty_payload() -> None:
    csrf_token = authenticate()

    response = client.post(
        "/api/v1/fixtures/jobs",
        json={"payload": ""},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 422


def test_fixture_job_reports_queue_outage(monkeypatch) -> None:
    csrf_token = authenticate()

    def unavailable(*args, **kwargs):
        raise OperationalError("queue offline")

    monkeypatch.setattr("app.main.record_fixture_result.apply_async", unavailable)

    response = client.post(
        "/api/v1/fixtures/jobs",
        json={"payload": "retry-later"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Job queue unavailable"}
    with SessionLocal() as session:
        outcomes = [event.outcome for event in session.query(AuditEvent).order_by(AuditEvent.created_at)]
    assert outcomes == ["intent_recorded", "dispatch_failed"]


def test_audit_failure_prevents_dispatch(monkeypatch) -> None:
    csrf_token = authenticate()
    dispatch = Mock()
    monkeypatch.setattr("app.main.record_fixture_result.apply_async", dispatch)
    monkeypatch.setattr(
        "app.main.append_audit_event",
        Mock(side_effect=DatabaseOperationalError("INSERT", {}, Exception("offline"))),
    )

    response = client.post(
        "/api/v1/fixtures/jobs",
        json={"payload": "blocked"},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit storage unavailable"}
    dispatch.assert_not_called()
