from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ADNMS_",
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://ad_nms_runtime:local-runtime-only@localhost:5432/ad_nms"
    maintenance_database_url: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    fixture_mode: bool = False
    celery_task_always_eager: bool = False
    app_name: str = Field(default="AD-NMS", min_length=1)
    frontend_url: str = "http://127.0.0.1:5173"
    session_cookie_name: str = "adnms_session"
    csrf_cookie_name: str = "adnms_csrf"
    session_ttl_minutes: int = Field(default=480, ge=5, le=1440)
    oauth_state_secret: SecretStr = SecretStr("dev-only-change-me")
    # Protects stored SNMP credential profiles. Required only when a profile is
    # created; without it the API refuses rather than storing plaintext keys.
    secret_key: SecretStr | None = None
    oidc_metadata_url: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    oidc_role_claim: str = "groups"
    oidc_require_mfa: bool = False
    oidc_use_pkce: bool = True
    oidc_role_map: dict[str, str] = Field(default_factory=dict)
    oidc_scope_map: dict[str, list[str]] = Field(default_factory=dict)
    ad_write_enabled: bool = False
    ad_ldap_host: str | None = None
    ad_ldap_port: int = Field(default=636, ge=1, le=65535)
    ad_ldap_start_tls: bool = False
    ad_ldap_allow_insecure_lan: bool = False
    ad_ldap_ca_bundle: str | None = None
    ad_ldap_bind_dn: str | None = None
    ad_ldap_bind_password: SecretStr | None = None
    ad_ldap_root_dn: str | None = None
    ad_ldap_scope_map: dict[str, str] = Field(default_factory=dict)
    ad_ldap_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    ad_bulk_disable_enabled: bool = False
    ad_protected_accounts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    stale_default_days: int = Field(default=90, ge=30, le=730)
    stale_timestamp_margin_days: int = Field(default=14, ge=0, le=60)
    plan_max_targets: int = Field(default=25, ge=1, le=100)
    plan_ttl_hours: int = Field(default=24, ge=1, le=168)
    audit_forward_enabled: bool = False
    audit_syslog_host: str | None = None
    audit_syslog_port: int = Field(default=514, ge=1, le=65535)
    audit_syslog_protocol: Literal["udp", "tcp", "tls"] = "udp"
    audit_syslog_ca_bundle: str | None = None
    audit_forward_batch: int = Field(default=100, ge=1, le=1000)
    telemetry_retention_days: int = Field(default=90, ge=7, le=730)
    telemetry_purge_batch: int = Field(default=5000, ge=100, le=50000)
    winrm_enabled: bool = False
    winrm_user: str | None = None
    winrm_password: SecretStr | None = None
    winrm_transport: Literal["ntlm", "kerberos", "credssp"] = "ntlm"
    winrm_operation_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    # Fleet control. Disruptive actions (restart, shutdown, log off) and bulk
    # runs are bounded so one click cannot take the whole site down.
    endpoint_bulk_max: int = Field(default=50, ge=1, le=500)
    endpoint_restart_delay_seconds: int = Field(default=60, ge=0, le=3600)
    endpoint_probe_timeout_seconds: float = Field(default=1.5, gt=0, le=10)
    wol_enabled: bool = False
    wol_broadcast_address: str = "255.255.255.255"
    wol_port: int = Field(default=9, ge=1, le=65535)
    wol_site_broadcasts: dict[str, str] = Field(default_factory=dict)
    # Groups whose membership is never changed from the console, whatever the
    # caller's role. Matched case-insensitively against the group name.
    ad_protected_groups: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "Domain Admins",
            "Enterprise Admins",
            "Schema Admins",
            "Administrators",
            "Account Operators",
            "Backup Operators",
            "Server Operators",
            "Print Operators",
            "Group Policy Creator Owners",
            "Key Admins",
            "Enterprise Key Admins",
        ]
    )
    # New accounts may only be created in OUs inside the caller's scope;
    # this is the UPN suffix they receive.
    ad_upn_suffix: str | None = None
    # Direct AD username/password sign-in over LDAPS. Maps AD group CNs (or DNs)
    # to application roles and scopes; falls back to oidc_role_map / oidc_scope_map.
    ad_login_enabled: bool = False
    ad_login_role_map: dict[str, str] = Field(default_factory=dict)
    ad_login_scope_map: dict[str, list[str]] = Field(default_factory=dict)
    snmp_enabled: bool = False
    snmp_username: str | None = None
    snmp_auth_protocol: str = "sha"
    snmp_auth_key: SecretStr | None = None
    snmp_priv_protocol: str = "aes128"
    snmp_priv_key: SecretStr | None = None
    snmp_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    snmp_retries: int = Field(default=1, ge=0, le=5)
    snmp_max_interfaces: int = Field(default=512, ge=1, le=4096)

    @field_validator("ad_protected_accounts", "ad_protected_groups", mode="before")
    @classmethod
    def split_protected_accounts(cls, value: object) -> object:
        """Accept a comma-separated env value as well as a JSON list."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def reject_development_secret_outside_fixture_mode(self) -> "Settings":
        secret = self.oauth_state_secret.get_secret_value()
        if not self.fixture_mode and (secret == "dev-only-change-me" or len(secret) < 32):
            raise ValueError("ADNMS_OAUTH_STATE_SECRET must contain at least 32 characters")
        if self.secret_key is not None and len(self.secret_key.get_secret_value()) < 32:
            raise ValueError("ADNMS_SECRET_KEY must contain at least 32 characters")
        allowed_roles = {
            "viewer",
            "helpdesk",
            "endpoint_operator",
            "network_operator",
            "network_approver",
            "platform_admin",
            "dc_admin",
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
        if self.snmp_enabled:
            self._require_snmp_auth_priv()
        if self.ad_ldap_host:
            self._require_ldap_settings()
        if self.audit_forward_enabled:
            if not self.audit_syslog_host:
                raise ValueError("Audit forwarding is enabled but ADNMS_AUDIT_SYSLOG_HOST is not set")
            if self.audit_syslog_protocol == "tls" and not self.audit_syslog_ca_bundle:
                raise ValueError("TLS syslog requires ADNMS_AUDIT_SYSLOG_CA_BUNDLE")
        if self.winrm_enabled and not (self.winrm_user and self.winrm_password):
            raise ValueError(
                "WinRM is enabled but ADNMS_WINRM_USER and ADNMS_WINRM_PASSWORD are not set"
            )
        return self

    def _require_ldap_settings(self) -> None:
        """Refuse a half-configured directory: TLS settings are not optional unless explicitly opted in for LAN."""
        if self.ad_ldap_allow_insecure_lan:
            if not self.ad_ldap_root_dn:
                raise ValueError("LAN LDAP is enabled but missing: ADNMS_AD_LDAP_ROOT_DN")
            return
        missing = [
            name
            for name, value in (
                ("ADNMS_AD_LDAP_BIND_DN", self.ad_ldap_bind_dn),
                ("ADNMS_AD_LDAP_BIND_PASSWORD", self.ad_ldap_bind_password),
                ("ADNMS_AD_LDAP_ROOT_DN", self.ad_ldap_root_dn),
                ("ADNMS_AD_LDAP_CA_BUNDLE", self.ad_ldap_ca_bundle),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"LDAPS is enabled but missing: {', '.join(missing)}")
        if not self.ad_ldap_scope_map:
            raise ValueError("ADNMS_AD_LDAP_SCOPE_MAP must map at least one scope to an OU DN")
        if not Path(self.ad_ldap_ca_bundle).is_file():
            raise ValueError("ADNMS_AD_LDAP_CA_BUNDLE must point at a readable CA bundle")
        if not self.ad_ldap_start_tls and self.ad_ldap_port != 636:
            raise ValueError("LDAPS without StartTLS must use port 636")

    def _require_snmp_auth_priv(self) -> None:
        """Refuse to start with a partially configured collector.

        The pilot runs authPriv only. There is no implicit fallback to v2c or
        noAuthNoPriv, so a missing key is a configuration error, not a downgrade.
        """
        missing = [
            name
            for name, value in (
                ("ADNMS_SNMP_USERNAME", self.snmp_username),
                ("ADNMS_SNMP_AUTH_KEY", self.snmp_auth_key),
                ("ADNMS_SNMP_PRIV_KEY", self.snmp_priv_key),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"SNMP is enabled but missing: {', '.join(missing)}")
        for name, value in (
            ("ADNMS_SNMP_AUTH_KEY", self.snmp_auth_key),
            ("ADNMS_SNMP_PRIV_KEY", self.snmp_priv_key),
        ):
            if len(value.get_secret_value()) < 8:
                raise ValueError(f"{name} must contain at least 8 characters")


@lru_cache
def get_settings() -> Settings:
    return Settings()

