import pytest
from pydantic import ValidationError

from app.config import Settings


def test_production_requires_strong_state_secret() -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(_env_file=None, fixture_mode=False, oauth_state_secret="short")


def test_oidc_configuration_is_atomic() -> None:
    with pytest.raises(ValidationError, match="required together"):
        Settings(
            _env_file=None,
            fixture_mode=True,
            oidc_metadata_url="https://idp.example/.well-known/openid-configuration",
        )


def test_oidc_role_mapping_rejects_unknown_role() -> None:
    with pytest.raises(ValidationError, match="Unknown OIDC role mappings"):
        Settings(
            _env_file=None,
            fixture_mode=True,
            oidc_role_map={"group": "domain_admin"},
        )
