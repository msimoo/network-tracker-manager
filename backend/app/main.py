from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from kombu.exceptions import OperationalError
from pydantic import BaseModel, Field
from redis import Redis
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.sessions import SessionMiddleware

from app.audit import append_audit_event
from app.audit_api import router as audit_router
from app.alerts_api import router as alerts_router
from app.ad import router as ad_router
from app.advanced_ops import router as advanced_ops_router
from app.auth import require_access, router as auth_router
from app.config import get_settings
from app.database import SessionLocal
from app.models import AuthSession
from app.endpoints import router as endpoints_router
from app.enterprise_ops import router as enterprise_ops_router
from app.gpo_health import router as gpo_health_router
from app.hospital_ops import portal_router, router as hospital_ops_router
from app.network import router as network_router
from app.network_infra import router as network_infra_router
from app.notifications import router as notifications_router
from app.operations import router as operations_router
from app.plans import router as plans_router
from app.reports import router as reports_router
from app.security_ops import router as security_router
from app.stale import router as stale_router
from app.status import router as status_router
from app.worker import record_fixture_result

settings = get_settings()
app = FastAPI(title=settings.app_name)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.oauth_state_secret.get_secret_value(),
    https_only=not settings.fixture_mode,
    same_site="lax",
    max_age=600,
)
app.include_router(auth_router)
app.include_router(ad_router)
app.include_router(gpo_health_router)
app.include_router(network_router)
app.include_router(network_infra_router)
app.include_router(audit_router)
app.include_router(stale_router)
app.include_router(plans_router)
app.include_router(endpoints_router)
app.include_router(security_router)
app.include_router(status_router)
app.include_router(operations_router)
app.include_router(alerts_router)
app.include_router(notifications_router)
app.include_router(reports_router)
app.include_router(enterprise_ops_router)
app.include_router(hospital_ops_router)
app.include_router(portal_router)
app.include_router(advanced_ops_router)


class FixtureJobRequest(BaseModel):
    payload: str = Field(min_length=1, max_length=255)


@app.exception_handler(RequestValidationError)
async def sanitized_validation_errors(
    request: Request, error: RequestValidationError
) -> JSONResponse:
    """Return validation failures without echoing submitted values.

    FastAPI includes the offending input in each error by default, which would
    place request secrets such as a new password in the response body.
    """
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": [
                {"type": item["type"], "loc": list(item["loc"]), "msg": item["msg"]}
                for item in error.errors()
            ]
        },
    )


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def ready() -> dict[str, str]:
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
        # In eager mode Celery runs in-process, so Redis is not a dependency.
        if not settings.celery_task_always_eager:
            Redis.from_url(settings.redis_url).ping()
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A required dependency is unavailable",
        ) from error
    return {"status": "ready"}


@app.post("/api/v1/fixtures/jobs", status_code=status.HTTP_202_ACCEPTED)
def create_fixture_job(
    request: FixtureJobRequest,
    actor: AuthSession = Depends(require_access("fixture.run", "fixture:local")),
) -> dict[str, str]:
    if not settings.fixture_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    job_id = str(uuid4())
    try:
        append_audit_event(
            actor=actor,
            action="fixture.run",
            target_type="fixture",
            target_id="local",
            outcome="intent_recorded",
            correlation_id=job_id,
        )
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit storage unavailable",
        ) from error
    try:
        record_fixture_result.apply_async(args=(request.payload, job_id), task_id=job_id)
    except OperationalError as error:
        append_audit_event(
            actor=actor,
            action="fixture.run",
            target_type="fixture",
            target_id="local",
            outcome="dispatch_failed",
            correlation_id=job_id,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Job queue unavailable",
        ) from error
    append_audit_event(
        actor=actor,
        action="fixture.run",
        target_type="fixture",
        target_id="local",
        outcome="dispatched",
        correlation_id=job_id,
    )
    return {"job_id": job_id}


# Serve the built React UI in single-service production mode (when frontend/dist exists).
from pathlib import Path
from fastapi.staticfiles import StaticFiles

_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (_FRONTEND_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")

