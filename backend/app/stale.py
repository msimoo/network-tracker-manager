"""Inactivity policy for the stale-account review.

Active Directory replicates ``lastLogonTimestamp`` on a schedule, so an
observed value can lag reality by up to the domain's update margin. A user is
only treated as inactive once the observed gap clears the cutoff *plus* that
margin; anything else is reported as recently active rather than guessed at.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.ad_directory import DirectoryRecord, DirectoryUnavailable, get_directory
from app.auth import require_access
from app.config import get_settings
from app.models import AuthSession

settings = get_settings()
router = APIRouter(prefix="/api/v1/ad", tags=["stale-accounts"])

CANDIDATE = "candidate"
MANUAL_REVIEW = "manual_review"
EXCLUDED = "excluded"


class StaleCandidateView(BaseModel):
    id: str
    name: str
    distinguished_name: str
    last_logon_at: datetime | None
    days_inactive: int | None
    status: str
    reason: str | None


class StaleCandidates(BaseModel):
    cutoff_days: int
    margin_days: int
    can_disable: bool
    items: list[StaleCandidateView]


@dataclass(frozen=True)
class Candidate:
    record: DirectoryRecord
    days_inactive: int | None
    status: str
    reason: str | None


def classify(
    record: DirectoryRecord,
    cutoff_days: int,
    margin_days: int,
    protected_names: set[str],
) -> Candidate:
    """Decide whether one user is a disable candidate, and why not if not."""
    if record.protected_reason:
        return Candidate(record, _days_inactive(record), EXCLUDED, record.protected_reason)
    if record.name.lower() in protected_names:
        return Candidate(record, _days_inactive(record), EXCLUDED, "explicitly_protected")
    if not record.enabled:
        return Candidate(record, _days_inactive(record), EXCLUDED, "already_disabled")

    days = _days_inactive(record)
    if days is None:
        return Candidate(record, None, MANUAL_REVIEW, "no_logon_timestamp")
    if days >= cutoff_days + margin_days:
        return Candidate(record, days, CANDIDATE, None)
    return Candidate(record, days, EXCLUDED, "recently_active")


def _days_inactive(record: DirectoryRecord) -> int | None:
    if record.last_logon_at is None:
        return None
    observed = record.last_logon_at
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - observed).days


def protected_names() -> set[str]:
    return {name.strip().lower() for name in settings.ad_protected_accounts if name.strip()}


def candidate_views(
    scopes: set[str],
    cutoff_days: int,
    margin_days: int,
) -> list[Candidate]:
    directory = get_directory()
    users = directory.list_users(scopes)
    names = protected_names()
    order = {CANDIDATE: 0, MANUAL_REVIEW: 1, EXCLUDED: 2}
    candidates = [classify(user, cutoff_days, margin_days, names) for user in users]
    return sorted(
        candidates,
        key=lambda item: (order[item.status], -(item.days_inactive or 0), item.record.name),
    )


@router.get("/stale-candidates", response_model=StaleCandidates)
def list_stale_candidates(
    days: int | None = Query(default=None, ge=30, le=730),
    actor: AuthSession = Depends(require_access("ad.read")),
) -> StaleCandidates:
    cutoff_days = days or settings.stale_default_days
    try:
        candidates = candidate_views(set(actor.scopes), cutoff_days, settings.stale_timestamp_margin_days)
    except DirectoryUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    can_disable = settings.ad_bulk_disable_enabled and "ad.user.disable" in actor_permissions(actor)
    return StaleCandidates(
        cutoff_days=cutoff_days,
        margin_days=settings.stale_timestamp_margin_days,
        can_disable=can_disable,
        items=[
            StaleCandidateView(
                id=item.record.id,
                name=item.record.name,
                distinguished_name=item.record.distinguished_name,
                last_logon_at=item.record.last_logon_at,
                days_inactive=item.days_inactive,
                status=item.status,
                reason=item.reason,
            )
            for item in candidates
        ],
    )


def actor_permissions(actor: AuthSession) -> set[str]:
    from app.auth import ROLE_PERMISSIONS

    return ROLE_PERMISSIONS.get(actor.role, set())
