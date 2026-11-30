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


def test_ldaps_requires_a_complete_tls_configuration(tmp_path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")

    with pytest.raises(ValidationError, match="ADNMS_AD_LDAP_BIND_DN"):
        Settings(_env_file=None, fixture_mode=True, ad_ldap_host="dc01.example.test")

    with pytest.raises(ValidationError, match="ADNMS_AD_LDAP_CA_BUNDLE"):
        Settings(
            _env_file=None,
            fixture_mode=True,
            ad_ldap_host="dc01.example.test",
            ad_ldap_bind_dn="CN=svc,DC=example,DC=test",
            ad_ldap_bind_password="secret",
            ad_ldap_root_dn="OU=Lab,DC=example,DC=test",
            ad_ldap_ca_bundle=str(tmp_path / "missing.pem"),
            ad_ldap_scope_map={"ou:pilot": "OU=Pilot,DC=example,DC=test"},
        )

    with pytest.raises(ValidationError, match="at least one scope"):
        Settings(
            _env_file=None,
            fixture_mode=True,
            ad_ldap_host="dc01.example.test",
            ad_ldap_bind_dn="CN=svc,DC=example,DC=test",
            ad_ldap_bind_password="secret",
            ad_ldap_root_dn="OU=Lab,DC=example,DC=test",
            ad_ldap_ca_bundle=str(bundle),
        )


def test_ldaps_plain_ldap_port_is_refused(tmp_path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")

    with pytest.raises(ValidationError, match="port 636"):
        Settings(
            _env_file=None,
            fixture_mode=True,
            ad_ldap_host="dc01.example.test",
            ad_ldap_port=389,
            ad_ldap_bind_dn="CN=svc,DC=example,DC=test",
            ad_ldap_bind_password="secret",
            ad_ldap_root_dn="OU=Lab,DC=example,DC=test",
            ad_ldap_ca_bundle=str(bundle),
            ad_ldap_scope_map={"ou:pilot": "OU=Pilot,DC=example,DC=test"},
        )


def test_winrm_requires_credentials_when_enabled() -> None:
    with pytest.raises(ValidationError, match="ADNMS_WINRM_USER"):
        Settings(_env_file=None, fixture_mode=True, winrm_enabled=True)
