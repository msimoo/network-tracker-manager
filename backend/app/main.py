from fastapi import FastAPI, HTTPException, status
from kombu.exceptions import OperationalError
from pydantic import BaseModel, Field
from redis import Redis
from sqlalchemy import text
from uuid import uuid4

from app.config import get_settings
from app.database import SessionLocal
from app.worker import record_fixture_result

settings = get_settings()
app = FastAPI(title=settings.app_name)


class FixtureJobRequest(BaseModel):
    payload: str = Field(min_length=1, max_length=255)


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def ready() -> dict[str, str]:
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
        Redis.from_url(settings.redis_url).ping()
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A required dependency is unavailable",
        ) from error
    return {"status": "ready"}


@app.post("/api/v1/fixtures/jobs", status_code=status.HTTP_202_ACCEPTED)
def create_fixture_job(request: FixtureJobRequest) -> dict[str, str]:
    if not settings.fixture_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    job_id = str(uuid4())
    try:
        record_fixture_result.apply_async(args=(request.payload, job_id), task_id=job_id)
    except OperationalError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Job queue unavailable",
        ) from error
    return {"job_id": job_id}

