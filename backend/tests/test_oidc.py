import pytest
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

from app.auth import claims_have_mfa, pkce_challenge
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AuditEvent, AuthSession

client = TestClient(app, follow_redirects=False)

REDIRECT_URI = "https://nms.example.test/api/v1/auth/callback"
CLAIMS = {
    "sub": "idp-user-1",
    "name": "Directory Admin",
    "groups": ["AD-NMS-Admins"],
}


class FakeOidcClient:
    def __init__(self, claims: dict[str, object]) -> None:
        self.claims = claims
        self.authorize_kwargs: dict[str, object] = {}
        self.code_verifier: str | None = None

    async def authorize_redirect(self, request, redirect_uri, **kwargs):
        self.authorize_kwargs = kwargs
        return RedirectResponse(redirect_uri, status_code=302)

    async def authorize_access_token(self, request, **kwargs):
        self.code_verifier = kwargs.get("code_verifier")
        return {"userinfo": self.claims}


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.commit()


@pytest.fixture
def oidc(monkeypatch):
    def install(claims: dict[str, object] | None = None) -> FakeOidcClient:
        fake = FakeOidcClient(claims or dict(CLAIMS))
        monkeypatch.setattr("app.auth.oauth.create_client", lambda name: fake)
        monkeypatch.setattr("app.auth.settings.oidc_redirect_uri", REDIRECT_URI)
        monkeypatch.setattr(
            "app.auth.settings.oidc_role_map", {"AD-NMS-Admins": "platform_admin"}
        )
        monkeypatch.setattr(
            "app.auth.settings.oidc_scope_map", {"AD-NMS-Admins": ["ou:pilot"]}
        )
        return fake

    return install


def test_login_uses_pkce_and_a_nonce(oidc) -> None:
    fake = oidc()

    response = client.get("/api/v1/auth/login")

    assert response.status_code == 302
    assert fake.authorize_kwargs["code_challenge_method"] == "S256"
    assert len(str(fake.authorize_kwargs["code_challenge"])) == 43
    assert fake.authorize_kwargs["nonce"]


def test_callback_presents_the_matching_verifier(oidc) -> None:
    fake = oidc()

    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback")

    assert response.status_code == 303
    assert fake.code_verifier
    assert pkce_challenge(fake.code_verifier) == fake.authorize_kwargs["code_challenge"]


def test_callback_rejects_a_token_without_a_subject(oidc) -> None:
    fake = oidc({"name": "No Subject", "groups": ["AD-NMS-Admins"]})

    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback")

    assert response.status_code == 401
    assert response.json() == {"detail": "OIDC identity is incomplete"}
    assert fake.code_verifier


def test_mfa_is_required_when_configured(oidc, monkeypatch) -> None:
    monkeypatch.setattr("app.auth.settings.oidc_require_mfa", True)
    oidc({**CLAIMS, "amr": ["pwd"]})

    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback")

    assert response.status_code == 403
    assert response.json() == {"detail": "Multi-factor authentication is required"}


def test_mfa_claim_allows_the_session(oidc, monkeypatch) -> None:
    monkeypatch.setattr("app.auth.settings.oidc_require_mfa", True)
    oidc({**CLAIMS, "amr": ["pwd", "mfa"]})

    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback")

    assert response.status_code == 303
    with SessionLocal() as session:
        assert session.query(AuthSession).count() == 1


def test_acr_can_carry_the_mfa_assertion(oidc, monkeypatch) -> None:
    monkeypatch.setattr("app.auth.settings.oidc_require_mfa", True)
    oidc({**CLAIMS, "acr": "urn:example:loa:mfa"})

    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback")

    assert response.status_code == 303


def test_unmapped_group_is_refused(oidc) -> None:
    oidc({**CLAIMS, "groups": ["Some Other Team"]})

    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback")

    assert response.status_code == 403
    assert response.json() == {"detail": "No application role assigned"}


def test_pkce_can_be_disabled(oidc, monkeypatch) -> None:
    monkeypatch.setattr("app.auth.settings.oidc_use_pkce", False)
    fake = oidc()

    client.get("/api/v1/auth/login")
    client.get("/api/v1/auth/callback")

    assert "code_challenge" not in fake.authorize_kwargs
    assert fake.code_verifier is None


def test_mfa_claim_helpers_cover_the_standard_methods() -> None:
    assert claims_have_mfa({"amr": ["pwd", "otp"]}) is True
    assert claims_have_mfa({"amr": "mfa"}) is True
    assert claims_have_mfa({"acr": "mfa"}) is True
    assert claims_have_mfa({"amr": ["pwd"]}) is False
    assert claims_have_mfa({}) is False
