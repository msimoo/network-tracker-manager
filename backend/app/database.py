from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db_base import Base

__all__ = ["Base", "SessionLocal", "engine", "maintenance_session"]

settings = get_settings()


def _engine_for(url: str) -> Engine:
    options: dict[str, object] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        from sqlalchemy.pool import StaticPool

        options.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
    return create_engine(url, **options)


engine = _engine_for(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

# Partition creation and drops are DDL, so they need the owner role rather than
# the append-only runtime role. When no maintenance URL is configured, partition
# maintenance is skipped and retention falls back to row deletes.
maintenance_engine: Engine | None = (
    _engine_for(settings.maintenance_database_url) if settings.maintenance_database_url else None
)


@contextmanager
def maintenance_session() -> Iterator[Session | None]:
    """Yield an owner-role session, or None when maintenance is not configured."""
    if maintenance_engine is None:
        yield None
        return
    session = sessionmaker(bind=maintenance_engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
