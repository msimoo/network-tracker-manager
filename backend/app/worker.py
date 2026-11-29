from uuid import uuid4

from celery import Celery
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import SessionLocal
from app.models import FixtureResult

settings = get_settings()
celery_app = Celery("ad_nms", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_always_eager=settings.celery_task_always_eager,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
)


@celery_app.task(name="fixtures.record_result")
def record_fixture_result(payload: str, result_id: str | None = None) -> str:
    fixture_id = result_id or str(uuid4())
    with SessionLocal() as session:
        session.add(FixtureResult(id=fixture_id, payload=payload))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
    return fixture_id

