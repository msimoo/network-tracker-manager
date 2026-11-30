"""Reviewed change plans for scoped directory writes.

A plan freezes its accepted targets and a canonical digest at creation. A
second operator approves that exact digest, and execution re-reads every
target before writing, so a policy change or a fresh logon between review and
execution downgrades the target to a skip instead of acting on stale data.
"""

import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ad_directory import (
    DirectoryError,
    DirectoryUnavailable,
    TargetNotFound,
    get_directory,
)
from app.audit import append_audit_event, record_audit_event
from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.models import AuthSession, ChangePlan, PlanResult
from app.stale import CANDIDATE, candidate_views, classify, protected_names

settings = get_settings()
router = APIRouter(prefix="/api/v1", tags=["plans"])

ACTION_DISABLE = "ad.disable"

DRAFT = "draft"
AWAITING_APPROVAL = "awaiting_approval"
QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
NEEDS_REVIEW = "needs_review"
EXPIRED = "expired"
CANCELLED = "cancelled"


class PlanCreate(BaseModel):
    action: Literal["ad.disable"]
    target_ids: list[str] = Field(min_length=1, max_length=100)
    cutoff_days: int | None = Field(default=None, ge=30, le=730)


class ApproveRequest(BaseModel):
    digest: str = Field(min_length=64, max_length=64)


class PlanTargetView(BaseModel):
    id: str
    name: str
    distinguished_name: str
    last_logon_at: datetime | None
    days_inactive: int | None


class ExcludedView(BaseModel):
    id: str
    name: str
    reason: str


class PlanResultView(BaseModel):
    target_id: str
    target_name: str
    outcome: str
    detail_code: str | None
    created_at: datetime


class PlanView(BaseModel):
    id: str
    action: str
    state: str
    requested_by: str
    approved_by: str | None
    digest: str
    parameters: dict[str, int]
    accepted: list[PlanTargetView]
    excluded: list[ExcludedView]
    results: list[PlanResultView]
    result_summary: dict[str, int] | None
    created_at: datetime
    approved_at: datetime | None
    expires_at: datetime | None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def plan_digest(action: str, parameters: dict[str, int], accepted_ids: list[str]) -> str:
    payload = json.dumps(
        {"action": action, "parameters": parameters, "targets": sorted(accepted_ids)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(payload.encode("utf-8")).hexdigest()


def _load_plan(session: Session, plan_id: str) -> ChangePlan:
    plan = session.get(ChangePlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    return plan


def _to_view(plan: ChangePlan, results: list[PlanResult] | None = None) -> PlanView:
    return PlanView(
        id=plan.id,
        action=plan.action,
        state=plan.state,
        requested_by=plan.requested_by,
        approved_by=plan.approved_by,
        digest=plan.digest,
        parameters=plan.parameters,
        accepted=[PlanTargetView(**target) for target in plan.accepted],
        excluded=[ExcludedView(**target) for target in plan.excluded],
        results=[
            PlanResultView(
                target_id=result.target_id,
                target_name=result.target_name,
                outcome=result.outcome,
                detail_code=result.detail_code,
                created_at=_as_utc(result.created_at) or _now(),
            )
            for result in results or []
        ],
        result_summary=plan.result_summary,
        created_at=_as_utc(plan.created_at) or _now(),
        approved_at=_as_utc(plan.approved_at),
        expires_at=_as_utc(plan.expires_at),
    )


def _require_feature() -> None:
    if not settings.ad_bulk_disable_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Bulk account disabling is disabled",
        )


def _can_see(actor: AuthSession, plan: ChangePlan) -> bool:
    return plan.requested_by == actor.subject or "ad.user.disable.approve" in _permissions(actor)


def _permissions(actor: AuthSession) -> set[str]:
    from app.auth import ROLE_PERMISSIONS

    return ROLE_PERMISSIONS.get(actor.role, set())


@router.post("/plans", response_model=PlanView, status_code=status.HTTP_201_CREATED)
def create_plan(
    payload: PlanCreate,
    actor: AuthSession = Depends(require_access("ad.user.disable")),
) -> PlanView:
    _require_feature()
    cutoff_days = payload.cutoff_days or settings.stale_default_days
    unique_ids = list(dict.fromkeys(payload.target_ids))
    if len(unique_ids) > settings.plan_max_targets:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"A plan may target at most {settings.plan_max_targets} accounts",
        )

    try:
        candidates = {
            item.record.id: item
            for item in candidate_views(
                set(actor.scopes), cutoff_days, settings.stale_timestamp_margin_days
            )
        }
    except DirectoryUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    accepted: list[dict[str, object]] = []
    excluded: list[dict[str, str]] = []
    for target_id in unique_ids:
        item = candidates.get(target_id)
        if item is None:
            excluded.append({"id": target_id, "name": target_id, "reason": "not_found_or_out_of_scope"})
            continue
        if item.status != CANDIDATE:
            excluded.append(
                {
                    "id": item.record.id,
                    "name": item.record.name,
                    "reason": item.reason or item.status,
                }
            )
            continue
        accepted.append(
            {
                "id": item.record.id,
                "name": item.record.name,
                "distinguished_name": item.record.distinguished_name,
                "last_logon_at": item.record.last_logon_at.isoformat() if item.record.last_logon_at else None,
                "days_inactive": item.days_inactive,
            }
        )

    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No target qualifies for this plan",
        )

    parameters = {
        "cutoff_days": cutoff_days,
        "margin_days": settings.stale_timestamp_margin_days,
    }
    digest = plan_digest(payload.action, parameters, [str(item["id"]) for item in accepted])
    plan = ChangePlan(
        id=str(uuid4()),
        action=payload.action,
        state=DRAFT,
        requested_by=actor.subject,
        requested_by_role=actor.role,
        scope_snapshot=sorted(actor.scopes),
        parameters=parameters,
        accepted=accepted,
        excluded=excluded,
        digest=digest,
    )
    with SessionLocal() as session:
        session.add(plan)
        session.commit()
        view = _to_view(plan)

    append_audit_event(
        actor=actor,
        action="plan.create",
        target_type="change_plan",
        target_id=plan.id,
        outcome="succeeded",
        correlation_id=plan.id,
        details={"accepted": str(len(accepted)), "excluded": str(len(excluded))},
    )
    return view


@router.get("/plans", response_model=list[PlanView])
def list_plans(
    state_filter: str | None = Query(default=None, alias="state", max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    actor: AuthSession = Depends(require_access("ad.read")),
) -> list[PlanView]:
    with SessionLocal() as session:
        query = session.query(ChangePlan).order_by(ChangePlan.created_at.desc())
        if state_filter:
            query = query.filter(ChangePlan.state == state_filter)
        if "ad.user.disable.approve" not in _permissions(actor):
            query = query.filter(ChangePlan.requested_by == actor.subject)
        plans = query.limit(limit).all()
        return [_to_view(plan) for plan in plans]


@router.get("/plans/{plan_id}", response_model=PlanView)
def get_plan(
    plan_id: str,
    actor: AuthSession = Depends(require_access("ad.read")),
) -> PlanView:
    with SessionLocal() as session:
        plan = _load_plan(session, plan_id)
        if not _can_see(actor, plan):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
        results = (
            session.query(PlanResult)
            .filter(PlanResult.plan_id == plan_id)
            .order_by(PlanResult.created_at)
            .all()
        )
        return _to_view(plan, results)


@router.get("/jobs/{plan_id}", response_model=PlanView)
def get_job(
    plan_id: str,
    actor: AuthSession = Depends(require_access("ad.read")),
) -> PlanView:
    """Job view for an approved plan: state plus per-target outcomes."""
    return get_plan(plan_id, actor)


@router.post("/plans/{plan_id}/submit", response_model=PlanView)
def submit_plan(
    plan_id: str,
    actor: AuthSession = Depends(require_access("ad.user.disable")),
) -> PlanView:
    with SessionLocal() as session:
        plan = _load_plan(session, plan_id)
        if plan.requested_by != actor.subject:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the requester can submit this plan",
            )
        if plan.state != DRAFT:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only a draft plan can be submitted",
            )
        plan.state = AWAITING_APPROVAL
        plan.expires_at = _now() + timedelta(hours=settings.plan_ttl_hours)
        plan.updated_at = _now()
        session.commit()
        view = _to_view(plan)

    append_audit_event(
        actor=actor,
        action="plan.submit",
        target_type="change_plan",
        target_id=plan_id,
        outcome="succeeded",
        correlation_id=plan_id,
    )
    return view


@router.post("/plans/{plan_id}/cancel", response_model=PlanView)
def cancel_plan(
    plan_id: str,
    actor: AuthSession = Depends(require_access("ad.user.disable")),
) -> PlanView:
    with SessionLocal() as session:
        plan = _load_plan(session, plan_id)
        if plan.requested_by != actor.subject and "ad.user.disable.approve" not in _permissions(actor):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the requester or an approver can cancel this plan",
            )
        if plan.state not in {DRAFT, AWAITING_APPROVAL, QUEUED}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only a plan that has not run can be cancelled",
            )
        plan.state = CANCELLED
        plan.updated_at = _now()
        session.commit()
        view = _to_view(plan)

    append_audit_event(
        actor=actor,
        action="plan.cancel",
        target_type="change_plan",
        target_id=plan_id,
        outcome="succeeded",
        correlation_id=plan_id,
    )
    return view


@router.post("/plans/{plan_id}/approve", response_model=PlanView)
def approve_plan(
    plan_id: str,
    payload: ApproveRequest,
    actor: AuthSession = Depends(require_access("ad.user.disable.approve")),
) -> PlanView:
    _require_feature()
    with SessionLocal() as session:
        plan = _load_plan(session, plan_id)
        if plan.requested_by == actor.subject:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval must come from a different operator",
            )
        if plan.state != AWAITING_APPROVAL:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only a plan awaiting approval can be approved",
            )
        expires_at = _as_utc(plan.expires_at)
        if expires_at is not None and expires_at <= _now():
            plan.state = EXPIRED
            plan.updated_at = _now()
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Plan expired before approval"
            )
        if payload.digest != plan.digest:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Plan changed since review",
            )
        plan.state = QUEUED
        plan.approved_by = actor.subject
        plan.approved_at = _now()
        plan.updated_at = _now()
        session.commit()

    append_audit_event(
        actor=actor,
        action="plan.approve",
        target_type="change_plan",
        target_id=plan_id,
        outcome="succeeded",
        correlation_id=plan_id,
        details={"digest": payload.digest[:16]},
    )

    from app.worker import execute_change_plan

    execute_change_plan.delay(plan_id)

    with SessionLocal() as session:
        plan = _load_plan(session, plan_id)
        results = (
            session.query(PlanResult)
            .filter(PlanResult.plan_id == plan_id)
            .order_by(PlanResult.created_at)
            .all()
        )
        return _to_view(plan, results)


def execute_plan(plan_id: str) -> None:
    """Claim a queued plan and disable each accepted target.

    The claim is a conditional update, so two workers cannot execute the same
    plan. Every target is re-read and re-classified before the write.
    """
    now = _now()
    with SessionLocal() as session:
        claimed = (
            session.query(ChangePlan)
            .filter(ChangePlan.id == plan_id, ChangePlan.state == QUEUED)
            .update({ChangePlan.state: RUNNING, ChangePlan.updated_at: now}, synchronize_session=False)
        )
        session.commit()
        if not claimed:
            return
        plan = _load_plan(session, plan_id)
        accepted = list(plan.accepted)
        parameters = dict(plan.parameters)
        scopes = set(plan.scope_snapshot)
        approved_by = plan.approved_by or "unknown"

    cutoff_days = int(parameters.get("cutoff_days", settings.stale_default_days))
    margin_days = int(parameters.get("margin_days", settings.stale_timestamp_margin_days))
    names = protected_names()
    directory = get_directory()

    outcomes: list[tuple[dict[str, object], str, str | None]] = []
    for target in accepted:
        target_id = str(target["id"])
        try:
            record = directory.get(target_id)
        except TargetNotFound:
            outcomes.append((target, "skipped", "target_missing"))
            continue
        except DirectoryUnavailable:
            outcomes.append((target, "failed", "directory_unavailable"))
            continue

        candidate = classify(record, cutoff_days, margin_days, names)
        if record.scope is None or record.scope not in scopes:
            outcomes.append((target, "skipped", "out_of_scope"))
        elif record.object_type != "user":
            outcomes.append((target, "skipped", "not_a_user"))
        elif not record.enabled:
            outcomes.append((target, "skipped", "already_disabled"))
        elif candidate.status != CANDIDATE:
            outcomes.append((target, "skipped", candidate.reason or "state_changed"))
        else:
            try:
                changed = directory.disable(record)
            except DirectoryError:
                outcomes.append((target, "failed", "directory_error"))
            else:
                outcomes.append((target, "disabled" if changed else "skipped", None))

    summary = {"disabled": 0, "skipped": 0, "failed": 0}
    with SessionLocal() as session:
        for target, outcome, detail in outcomes:
            if outcome == "disabled":
                summary["disabled"] += 1
            elif outcome == "failed":
                summary["failed"] += 1
            else:
                summary["skipped"] += 1
            session.add(
                PlanResult(
                    id=str(uuid4()),
                    plan_id=plan_id,
                    target_id=str(target["id"]),
                    target_name=str(target["name"]),
                    outcome=outcome,
                    detail_code=detail,
                )
            )
        plan = session.get(ChangePlan, plan_id)
        if plan is not None:
            plan.result_summary = summary
            plan.state = _final_state(summary)
            plan.updated_at = _now()
        session.commit()

    for target, outcome, detail in outcomes:
        record_audit_event(
            actor_subject=approved_by,
            session_id=None,
            action="ad.user.disable",
            target_type="ad_user",
            target_id=str(target["id"]),
            outcome="succeeded" if outcome == "disabled" else ("failed" if outcome == "failed" else "skipped"),
            correlation_id=plan_id,
            details={"detail_code": detail} if detail else {"plan_id": plan_id},
        )


def _final_state(summary: dict[str, int]) -> str:
    if summary["failed"] and (summary["disabled"] or summary["skipped"]):
        return NEEDS_REVIEW
    if summary["failed"]:
        return FAILED
    if summary["disabled"]:
        return SUCCEEDED
    return NEEDS_REVIEW
