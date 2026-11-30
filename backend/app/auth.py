from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe

from authlib.integrations.starlette_client import OAuth
from authlib.integrations.base_client.errors import OAuthError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.database import SessionLocal
from app.models import AuthSession

settings = get_settings()
router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
oauth = OAuth()

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"read", "ad.read", "endpoint.read", "network.read", "alert.read"},
    "helpdesk": {"read", "ad.read", "ad.user.reset", "ad.user.unlock", "ad.user.enable"},
    "endpoint_operator": {
        "read",
        "endpoint.read",
        "endpoint.change",
        "alert.read",
        "alert.manage",
    },
    "network_operator": {
        "read",
        "network.read",
        "network.poll",
        "network.configure",
        "network.change.request",
        "alert.read",
        "alert.manage",
    },
    "network_approver": {"read", "network.read", "network.change.approve", "alert.read"},
    "platform_admin": {
        "read",
        "ad.read",
        "endpoint.read",
        "network.read",
        "network.poll",
        "network.configure",
        "ad.user.unlock",
        "ad.user.reset",
        "ad.user.enable",
        "ad.user.move",
        "ad.user.disable",
        "ad.user.disable.approve",
        "audit.read",
        "alert.read",
        "alert.manage",
        "alert.configure",
        "fixture.run",
        "platform.configure",
    },
}

# The domain controller console: every platform permission plus the controls
# that act on the whole fleet. Kept last so OIDC role resolution, which picks
# the highest-ordered mapped role, prefers it.
ROLE_PERMISSIONS["dc_admin"] = ROLE_PERMISSIONS["platform_admin"] | {
    "ad.user.create",
    "ad.group.manage",
    "ad.computer.manage",
    "ad.laps.read",
    "endpoint.change",
    "endpoint.control",
    "endpoint.power",
    "endpoint.bulk",
    "network.change.request",
    "network.change.approve",
    "network.infra.manage",
}
ROLE_PERMISSIONS["endpoint_operator"].add("endpoint.control")

if settings.oidc_metadata_url and settings.oidc_client_id and settings.oidc_client_secret:
    oauth.register(
        name="oidc",
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret.get_secret_value(),
        server_metadata_url=settings.oidc_metadata_url,
        client_kwargs={"scope": "openid profile email"},
    )


class DevSessionRequest(BaseModel):
    subject: str = Field(default="fixture-user", min_length=1, max_length=255)
    display_name: str = Field(default="Fixture User", min_length=1, max_length=255)
    role: str
    scopes: list[str] = Field(default_factory=list, max_length=100)


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_expired(expires_at: datetime) -> bool:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= _now()


def _set_auth_cookies(response: Response, session_token: str, csrf_token: str) -> None:
    cookie_options = {
        "secure": not settings.fixture_mode,
        "samesite": "strict",
        "max_age": settings.session_ttl_minutes * 60,
        "path": "/",
    }
    response.set_cookie(settings.session_cookie_name, session_token, httponly=True, **cookie_options)
    response.set_cookie(settings.csrf_cookie_name, csrf_token, httponly=False, **cookie_options)


def _create_session(subject: str, display_name: str, role: str, scopes: list[str]) -> tuple[str, str]:
    if role not in ROLE_PERMISSIONS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown role")
    session_token = token_urlsafe(32)
    csrf_token = token_urlsafe(32)
    with SessionLocal() as database:
        database.add(
            AuthSession(
                id=_digest(session_token),
                subject=subject,
                display_name=display_name,
                role=role,
                scopes=sorted(set(scopes)),
                csrf_digest=_digest(csrf_token),
                expires_at=_now() + timedelta(minutes=settings.session_ttl_minutes),
            )
        )
        database.commit()
    return session_token, csrf_token


def get_current_session(request: Request) -> AuthSession:
    session_token = request.cookies.get(settings.session_cookie_name)
    if not session_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    with SessionLocal() as database:
        session = database.get(AuthSession, _digest(session_token))
        if session is None or _is_expired(session.expires_at):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")
        database.expunge(session)
        return session


def require_access(permission: str, required_scope: str | None = None):
    def authorize(
        request: Request,
        session: AuthSession = Depends(get_current_session),
    ) -> AuthSession:
        if permission not in ROLE_PERMISSIONS.get(session.role, set()):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
        if required_scope is not None and required_scope not in session.scopes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            header_token = request.headers.get("X-CSRF-Token")
            cookie_token = request.cookies.get(settings.csrf_cookie_name)
            if (
                not header_token
                or not cookie_token
                or not compare_digest(header_token, cookie_token)
                or not compare_digest(_digest(header_token), session.csrf_digest)
            ):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")
        return session

    return authorize


def pkce_challenge(verifier: str) -> str:
    """S256 challenge for a PKCE verifier, per RFC 7636."""
    digest = sha256(verifier.encode("ascii")).digest()
    return urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def claims_have_mfa(claims: dict[str, object]) -> bool:
    """Accept the standard amr methods or an acr that names MFA explicitly."""
    raw_amr = claims.get("amr") or []
    if isinstance(raw_amr, str):
        raw_amr = [raw_amr]
    methods = {str(method).lower() for method in raw_amr} if isinstance(raw_amr, list) else set()
    if methods & {"mfa", "otp", "hwk", "swk", "fpt", "face", "iris"}:
        return True
    acr = str(claims.get("acr") or "").lower()
    return acr == "mfa" or acr.endswith(":mfa")


@router.get("/login")
async def login(request: Request):
    oidc_client = oauth.create_client("oidc")
    if oidc_client is None or not settings.oidc_redirect_uri:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OIDC is not configured")

    options: dict[str, str] = {"nonce": token_urlsafe(24)}
    if settings.oidc_use_pkce:
        verifier = token_urlsafe(48)
        request.session["oidc_code_verifier"] = verifier
        options["code_challenge"] = pkce_challenge(verifier)
        options["code_challenge_method"] = "S256"
    return await oidc_client.authorize_redirect(request, settings.oidc_redirect_uri, **options)


@router.get("/callback")
async def callback(request: Request):
    oidc_client = oauth.create_client("oidc")
    if oidc_client is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="OIDC is not configured")
    verifier = request.session.pop("oidc_code_verifier", None)
    try:
        if verifier:
            token = await oidc_client.authorize_access_token(request, code_verifier=verifier)
        else:
            token = await oidc_client.authorize_access_token(request)
    except OAuthError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="OIDC authentication failed",
        ) from error
    claims = token.get("userinfo")
    if not claims or not claims.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="OIDC identity is incomplete")
    if settings.oidc_require_mfa and not claims_have_mfa(claims):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Multi-factor authentication is required",
        )
    raw_groups = claims.get(settings.oidc_role_claim, [])
    if isinstance(raw_groups, str):
        groups = [raw_groups]
    elif isinstance(raw_groups, list) and all(isinstance(group, str) for group in raw_groups):
        groups = raw_groups
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="OIDC role claim is invalid")
    mapped_roles = [settings.oidc_role_map[group] for group in groups if group in settings.oidc_role_map]
    if not mapped_roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No application role assigned")
    role_order = list(ROLE_PERMISSIONS)
    role = max(mapped_roles, key=role_order.index)
    scopes = [scope for group in groups for scope in settings.oidc_scope_map.get(group, [])]
    session_token, csrf_token = _create_session(
        claims["sub"],
        claims.get("name") or claims.get("email") or claims["sub"],
        role,
        scopes,
    )
    response = RedirectResponse(settings.frontend_url, status_code=status.HTTP_303_SEE_OTHER)
    _set_auth_cookies(response, session_token, csrf_token)
    return response


@router.post("/dev-session")
def create_dev_session(request: DevSessionRequest, response: Response) -> dict[str, object]:
    if not settings.fixture_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    session_token, csrf_token = _create_session(
        request.subject, request.display_name, request.role, request.scopes
    )
    _set_auth_cookies(response, session_token, csrf_token)
    return {"csrf_token": csrf_token, "role": request.role, "scopes": sorted(set(request.scopes))}


@router.get("/me")
def me(session: AuthSession = Depends(get_current_session)) -> dict[str, object]:
    return {
        "subject": session.subject,
        "display_name": session.display_name,
        "role": session.role,
        "scopes": session.scopes,
        "permissions": sorted(ROLE_PERMISSIONS.get(session.role, set())),
        "expires_at": session.expires_at,
    }


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response, session: AuthSession = Depends(require_access("read"))) -> None:
    with SessionLocal() as database:
        stored_session = database.get(AuthSession, session.id)
        if stored_session is not None:
            database.delete(stored_session)
            database.commit()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")

