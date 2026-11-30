"""Alert routes: read the queue, acknowledge, resolve, and tune rules."""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func

from app import alerts as engine
from app.audit import append_audit_event
from app.auth import require_access
from app.database import SessionLocal
from app.models import Alert, AlertRule, AuthSession

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])

AlertState = Literal["open", "acknowledged", "resolved", "active", "all"]


class AlertView(BaseModel):
    id: str
    rule_key: str
    severity: str
    state: str
    subject_type: str
    subject_id: str
    subject_label: str
    site: str | None
    summary: str
    detail: str | None
    value: float | None
    threshold: float | None
    occurrences: int
    first_seen: datetime
    last_seen: datetime
    acknowledged_by: str | None
    acknowledged_at: datetime | None
    resolved_by: str | None
    resolved_at: datetime | None
    resolution: str | None


class AlertCounts(BaseModel):
    open: int
    acknowledged: int
    critical: int
    warning: int


class AlertPage(BaseModel):
    counts: AlertCounts
    items: list[AlertView]


class AlertSummary(BaseModel):
    counts: AlertCounts


class RuleView(BaseModel):
    key: str
    label: str
    description: str
    severity: str
    threshold: float | None
    unit: str | None
    enabled: bool


class RuleList(BaseModel):
    items: list[RuleView]


class RuleUpdate(BaseModel):
    enabled: bool | None = None
    severity: Literal["critical", "warning", "info"] | None = None
    threshold: float | None = Field(default=None, ge=0, le=100000)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _sites(actor: AuthSession) -> set[str]:
    return {scope.split(":", 1)[1] for scope in actor.scopes if scope.startswith("site:")}


def _view(alert: Alert) -> AlertView:
    return AlertView(
        id=alert.id,
        rule_key=alert.rule_key,
        severity=alert.severity,
        state=alert.state,
        subject_type=alert.subject_type,
        subject_id=alert.subject_id,
        subject_label=alert.subject_label,
        site=alert.site,
        summary=alert.summary,
        detail=alert.detail,
        value=alert.value,
        threshold=alert.threshold,
        occurrences=alert.occurrences,
        first_seen=_as_utc(alert.first_seen) or datetime.now(timezone.utc),
        last_seen=_as_utc(alert.last_seen) or datetime.now(timezone.utc),
        acknowledged_by=alert.acknowledged_by,
        acknowledged_at=_as_utc(alert.acknowledged_at),
        resolved_by=alert.resolved_by,
        resolved_at=_as_utc(alert.resolved_at),
        resolution=alert.resolution,
    )


def _rule_view(rule: AlertRule) -> RuleView:
    return RuleView(
        key=rule.key,
        label=rule.label,
        description=rule.description,
        severity=rule.severity,
        threshold=rule.threshold,
        unit=rule.unit,
        enabled=rule.enabled,
    )


def _counts(session, sites: set[str]) -> AlertCounts:
    active = (Alert.state == engine.OPEN) | (Alert.state == engine.ACKNOWLEDGED)
    # No site scope means no infrastructure scope: return an empty set rather
    # than every site's alerts.
    base = (
        session.query(Alert).filter(Alert.site.in_(sites))
        if sites
        else session.query(Alert).filter(Alert.id.is_(None))
    )
    return AlertCounts(
        open=base.filter(Alert.state == engine.OPEN).count(),
        acknowledged=base.filter(Alert.state == engine.ACKNOWLEDGED).count(),
        critical=base.filter(active, Alert.severity == "critical").count(),
        warning=base.filter(active, Alert.severity == "warning").count(),
    )


@router.get("/summary", response_model=AlertSummary)
def alert_summary(actor: AuthSession = Depends(require_access("alert.read"))) -> AlertSummary:
    with SessionLocal() as session:
        return AlertSummary(counts=_counts(session, _sites(actor)))


@router.get("/rules", response_model=RuleList)
def list_rules(actor: AuthSession = Depends(require_access("alert.read"))) -> RuleList:
    with SessionLocal() as session:
        engine.ensure_rules(session)
        session.commit()
        items = session.query(AlertRule).order_by(AlertRule.label).all()
    return RuleList(items=[_rule_view(rule) for rule in items])


@router.patch("/rules/{rule_key}", response_model=RuleView)
def update_rule(
    rule_key: str,
    payload: RuleUpdate,
    actor: AuthSession = Depends(require_access("alert.configure")),
) -> RuleView:
    with SessionLocal() as session:
        engine.ensure_rules(session)
        rule = session.get(AlertRule, rule_key)
        if rule is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert rule not found")
        before = {"enabled": rule.enabled, "severity": rule.severity, "threshold": rule.threshold}
        if payload.enabled is not None:
            rule.enabled = payload.enabled
        if payload.severity is not None:
            rule.severity = payload.severity
        if payload.threshold is not None:
            rule.threshold = payload.threshold
        rule.updated_at = datetime.now(timezone.utc)
        session.commit()
        view = _rule_view(rule)
        after = {"enabled": rule.enabled, "severity": rule.severity, "threshold": rule.threshold}

    append_audit_event(
        actor=actor,
        action="alert.rule.update",
        target_type="alert_rule",
        target_id=rule_key,
        outcome="succeeded",
        correlation_id=rule_key,
        details={key: f"{before[key]} -> {after[key]}" for key in before if before[key] != after[key]},
    )
    return view


@router.post("/sweep", response_model=AlertSummary)
def run_sweep(actor: AuthSession = Depends(require_access("alert.manage"))) -> AlertSummary:
    """Evaluate time-based rules now instead of waiting for the schedule."""
    with SessionLocal() as session:
        result = engine.sweep(session)
        session.commit()
        counts = _counts(session, _sites(actor))

    append_audit_event(
        actor=actor,
        action="alert.sweep",
        target_type="alert",
        target_id="sweep",
        outcome="succeeded",
        correlation_id="alert-sweep",
        details={key: str(value) for key, value in result.items()},
    )
    return AlertSummary(counts=counts)


@router.get("", response_model=AlertPage)
def list_alerts(
    state: AlertState = Query(default="active"),
    severity: Literal["critical", "warning", "info"] | None = None,
    limit: int = Query(default=100, ge=1, le=300),
    actor: AuthSession = Depends(require_access("alert.read")),
) -> AlertPage:
    sites = _sites(actor)
    with SessionLocal() as session:
        query = session.query(Alert)
        query = query.filter(Alert.site.in_(sites)) if sites else query.filter(Alert.id.is_(None))
        if state == "active":
            query = query.filter(Alert.state != engine.RESOLVED)
        elif state != "all":
            query = query.filter(Alert.state == state)
        if severity is not None:
            query = query.filter(Alert.severity == severity)
        rows = (
            query.order_by(
                func.coalesce(Alert.resolved_at, Alert.last_seen).desc(),
                Alert.last_seen.desc(),
            )
            .limit(limit)
            .all()
        )
        counts = _counts(session, sites)
    return AlertPage(counts=counts, items=[_view(row) for row in rows])


def _load(session, actor: AuthSession, alert_id: str) -> Alert:
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if alert.site is not None and alert.site not in _sites(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope"
        )
    return alert


@router.post("/{alert_id}/acknowledge", response_model=AlertView)
def acknowledge(
    alert_id: str,
    actor: AuthSession = Depends(require_access("alert.manage")),
) -> AlertView:
    with SessionLocal() as session:
        alert = _load(session, actor, alert_id)
        if alert.state == engine.RESOLVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="A resolved alert cannot be acknowledged"
            )
        alert.state = engine.ACKNOWLEDGED
        alert.acknowledged_by = actor.subject
        alert.acknowledged_at = datetime.now(timezone.utc)
        session.commit()
        view = _view(alert)

    append_audit_event(
        actor=actor,
        action="alert.acknowledge",
        target_type="alert",
        target_id=alert_id,
        outcome="succeeded",
        correlation_id=alert_id,
        details={"rule": view.rule_key},
    )
    return view


@router.post("/{alert_id}/resolve", response_model=AlertView)
def resolve_alert(
    alert_id: str,
    actor: AuthSession = Depends(require_access("alert.manage")),
) -> AlertView:
    with SessionLocal() as session:
        alert = _load(session, actor, alert_id)
        if alert.state == engine.RESOLVED:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Alert is already resolved")
        alert.state = engine.RESOLVED
        alert.resolved_by = actor.subject
        alert.resolved_at = datetime.now(timezone.utc)
        alert.resolution = "manual"
        session.commit()
        view = _view(alert)

    append_audit_event(
        actor=actor,
        action="alert.resolve",
        target_type="alert",
        target_id=alert_id,
        outcome="succeeded",
        correlation_id=alert_id,
        details={"rule": view.rule_key},
    )
    return view
