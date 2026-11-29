from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import FixtureResult

client = TestClient(app)


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def test_liveness() -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_fixture_job_records_result() -> None:
    response = client.post("/api/v1/fixtures/jobs", json={"payload": "worker-ready"})

    assert response.status_code == 202
    with SessionLocal() as session:
        result = session.get(FixtureResult, response.json()["job_id"])
    assert result is not None
    assert result.payload == "worker-ready"


def test_fixture_job_rejects_empty_payload() -> None:
    response = client.post("/api/v1/fixtures/jobs", json={"payload": ""})

    assert response.status_code == 422


def test_fixture_job_reports_queue_outage(monkeypatch) -> None:
    def unavailable(*args, **kwargs):
        raise OperationalError("queue offline")

    monkeypatch.setattr("app.main.record_fixture_result.apply_async", unavailable)

    response = client.post("/api/v1/fixtures/jobs", json={"payload": "retry-later"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Job queue unavailable"}

