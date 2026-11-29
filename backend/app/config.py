from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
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
    fixture_mode: bool = False
    celery_task_always_eager: bool = False
    app_name: str = Field(default="AD-NMS", min_length=1)
    frontend_url: str = "http://127.0.0.1:5173"
    session_cookie_name: str = "adnms_session"
    csrf_cookie_name: str = "adnms_csrf"
    session_ttl_minutes: int = Field(default=480, ge=5, le=1440)
    oauth_state_secret: SecretStr = SecretStr("dev-only-change-me")
    oidc_metadata_url: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    oidc_role_claim: str = "groups"
    oidc_role_map: dict[str, str] = Field(default_factory=dict)
    oidc_scope_map: dict[str, list[str]] = Field(default_factory=dict)
    ad_write_enabled: bool = False

    @model_validator(mode="after")
    def reject_development_secret_outside_fixture_mode(self) -> "Settings":
        secret = self.oauth_state_secret.get_secret_value()
        if not self.fixture_mode and (secret == "dev-only-change-me" or len(secret) < 32):
            raise ValueError("ADNMS_OAUTH_STATE_SECRET must contain at least 32 characters")
        allowed_roles = {
            "viewer",
            "helpdesk",
            "endpoint_operator",
            "network_operator",
            "network_approver",
            "platform_admin",
        }
        if unknown_roles := set(self.oidc_role_map.values()) - allowed_roles:
            raise ValueError(f"Unknown OIDC role mappings: {', '.join(sorted(unknown_roles))}")
        oidc_values = (
            self.oidc_metadata_url,
            self.oidc_client_id,
            self.oidc_client_secret,
            self.oidc_redirect_uri,
        )
        if any(oidc_values) and not all(oidc_values):
            raise ValueError("OIDC metadata URL, client ID, client secret, and redirect URI are required together")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

