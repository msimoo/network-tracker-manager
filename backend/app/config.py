from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ADNMS_",
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://ad_nms_runtime:local-runtime-only@localhost:5432/ad_nms"
    redis_url: str = "redis://localhost:6379/0"
    fixture_mode: bool = True
    celery_task_always_eager: bool = False
    app_name: str = Field(default="AD-NMS", min_length=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()

