"""Alert rules, episodes, and evaluation.

An alert is an *episode*, not a flag: opening one records the first and last
observation, how many evaluations saw the condition, and who acknowledged or
resolved it. Repeated evaluations update the open episode, so a switch that
stays unreachable for an hour is one row with ``occurrences = 60`` rather than
sixty rows.

Resolution closes the episode. A later recurrence starts a new one, which
keeps the history readable and makes "how often does this flap" answerable.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Alert,
    AlertRule,
    Endpoint,
    InterfaceSample,
    NetworkDevice,
    NetworkInterface,
)

OPEN = "open"
ACKNOWLEDGED = "acknowledged"
RESOLVED = "resolved"

SEVERITIES = ("critical", "warning", "info")

DEVICE_UNREACHABLE = "device_unreachable"
DEVICE_STALE = "device_stale"
PORT_DOWN = "port_down"
PORT_UTILISATION = "port_utilisation"
ENDPOINT_FAILED = "endpoint_collection_failed"
ENDPOINT_STALE = "endpoint_stale"

DEFAULT_RULES: tuple[dict[str, object], ...] = (
    {
        "key": DEVICE_UNREACHABLE,
        "label": "Switch unreachable",
        "description": "The last poll failed, timed out, or was rejected.",
        "severity": "critical",
        "threshold": None,
        "unit": None,
        "enabled": True,
    },
    {
        "key": DEVICE_STALE,
        "label": "Switch not polled",
        "description": "No successful poll within the threshold.",
        "severity": "warning",
        "threshold": 15.0,
        "unit": "minutes",
        "enabled": True,
    },
    {
        "key": PORT_DOWN,
        "label": "Port down",
        "description": "A port that is administratively up has no link.",
        "severity": "warning",
        "threshold": None,
        "unit": None,
        "enabled": True,
    },
    {
        "key": PORT_UTILISATION,
        "label": "Port utilisation",
        "description": "Inbound throughput as a percentage of link speed.",
        "severity": "warning",
        "threshold": 85.0,
        "unit": "percent",
        "enabled": True,
    },
    {
        "key": ENDPOINT_FAILED,
        "label": "Endpoint collection failed",
        "description": "The last inventory attempt for an endpoint failed.",
        "severity": "warning",
        "threshold": None,
        "unit": None,
        "enabled": True,
    },
    {
        "key": ENDPOINT_STALE,
        "label": "Endpoint not collected",
        "description": "No successful inventory within the threshold.",
        "severity": "warning",
        "threshold": 7.0,
        "unit": "days",
        "enabled": True,
    },
)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def ensure_rules(session: Session) -> None:
    """Create any missing default rule without disturbing operator edits."""
    for spec in DEFAULT_RULES:
        if session.get(AlertRule, spec["key"]) is not None:
            continue
        try:
            with session.begin_nested():
                session.add(AlertRule(**spec))
        except IntegrityError:
            # Another writer created it first; the default is already correct.
            continue
    session.flush()


def rules(session: Session) -> dict[str, AlertRule]:
    ensure_rules(session)
    return {rule.key: rule for rule in session.query(AlertRule).all()}


def fingerprint(rule_key: str, subject_type: str, subject_id: str) -> str:
    return f"{rule_key}:{subject_type}:{subject_id}"


def raise_alert(
    session: Session,
    rule: AlertRule | None,
    *,
    subject_type: str,
    subject_id: str,
    subject_label: str,
    site: str | None,
    summary: str,
    detail: str | None = None,
    value: float | None = None,
    now: datetime | None = None,
) -> Alert | None:
    """Open or refresh the episode for this condition and subject.

    A disabled rule raises nothing, and an acknowledged episode stays
    acknowledged while the condition persists: acknowledging means "I know",
    not "ignore it again in five minutes".
    """
    if rule is None or not rule.enabled:
        return None

    stamp = now or _now()
    key = fingerprint(rule.key, subject_type, subject_id)
    alert = (
        session.query(Alert)
        .filter(Alert.fingerprint == key, Alert.state != RESOLVED)
        .order_by(Alert.first_seen.desc())
        .first()
    )

    if alert is None:
        alert = Alert(
            id=str(uuid4()),
            fingerprint=key,
            rule_key=rule.key,
            severity=rule.severity,
            state=OPEN,
            subject_type=subject_type,
            subject_id=subject_id,
            subject_label=subject_label[:255],
            site=site,
            summary=summary[:255],
            detail=(detail or None) and detail[:512],
            value=value,
            threshold=rule.threshold,
            occurrences=1,
            first_seen=stamp,
            last_seen=stamp,
        )
        session.add(alert)
    else:
        alert.severity = rule.severity
        alert.subject_label = subject_label[:255]
        alert.site = site
        alert.summary = summary[:255]
        alert.detail = (detail or None) and detail[:512]
        alert.value = value
        alert.threshold = rule.threshold
        alert.last_seen = stamp
        alert.occurrences += 1

    session.flush()
    return alert


def resolve(
    session: Session,
    *,
    rule_key: str,
    subject_type: str,
    subject_id: str,
    by: str = "system",
    reason: str = "condition_cleared",
    now: datetime | None = None,
) -> bool:
    """Close the open episode for this condition, if there is one."""
    key = fingerprint(rule_key, subject_type, subject_id)
    alert = (
        session.query(Alert)
        .filter(Alert.fingerprint == key, Alert.state != RESOLVED)
        .order_by(Alert.first_seen.desc())
        .first()
    )
    if alert is None:
        return False
    alert.state = RESOLVED
    alert.resolved_at = now or _now()
    alert.resolved_by = by
    alert.resolution = reason
    session.flush()
    return True


def _latest_samples(session: Session, interface_ids: list[str]) -> dict[str, InterfaceSample]:
    if not interface_ids:
        return {}
    newest = (
        session.query(
            InterfaceSample.interface_id,
            func.max(InterfaceSample.collected_at).label("collected_at"),
        )
        .filter(InterfaceSample.interface_id.in_(interface_ids))
        .group_by(InterfaceSample.interface_id)
        .subquery()
    )
    rows = (
        session.query(InterfaceSample)
        .join(
            newest,
            (InterfaceSample.interface_id == newest.c.interface_id)
            & (InterfaceSample.collected_at == newest.c.collected_at),
        )
        .all()
    )
    return {row.interface_id: row for row in rows}


def evaluate_device(
    session: Session,
    device: NetworkDevice,
    *,
    now: datetime | None = None,
    poll_succeeded: bool = False,
) -> list[Alert]:
    """Re-evaluate every device-level condition for one switch.

    ``poll_succeeded`` clears the "not polled" alert immediately, because the
    observation that proves freshness is the poll itself, not a later sweep.
    """
    stamp = now or _now()
    configured = rules(session)
    raised: list[Alert] = []

    unreachable = configured.get(DEVICE_UNREACHABLE)
    if device.status == "error":
        alert = raise_alert(
            session,
            unreachable,
            subject_type="device",
            subject_id=device.id,
            subject_label=device.name,
            site=device.site,
            summary=f"{device.name} is not answering polls",
            detail=device.status_detail,
            now=stamp,
        )
        if alert is not None:
            raised.append(alert)
    else:
        resolve(
            session,
            rule_key=DEVICE_UNREACHABLE,
            subject_type="device",
            subject_id=device.id,
            reason="poll_succeeded",
            now=stamp,
        )
        if poll_succeeded:
            resolve(
                session,
                rule_key=DEVICE_STALE,
                subject_type="device",
                subject_id=device.id,
                reason="poll_succeeded",
                now=stamp,
            )

    interfaces = (
        session.query(NetworkInterface)
        .filter(NetworkInterface.device_id == device.id)
        .all()
    )
    port_rule = configured.get(PORT_DOWN)
    utilisation_rule = configured.get(PORT_UTILISATION)
    latest = _latest_samples(session, [interface.id for interface in interfaces])

    for interface in interfaces:
        label = f"{device.name} {interface.name}"
        if interface.admin_status == "up" and interface.oper_status == "down":
            alert = raise_alert(
                session,
                port_rule,
                subject_type="interface",
                subject_id=interface.id,
                subject_label=label,
                site=device.site,
                summary=f"{interface.name} on {device.name} has no link",
                detail=interface.description,
                now=stamp,
            )
            if alert is not None:
                raised.append(alert)
        else:
            resolve(
                session,
                rule_key=PORT_DOWN,
                subject_type="interface",
                subject_id=interface.id,
                reason="link_up",
                now=stamp,
            )

        sample = latest.get(interface.id)
        utilisation = None
        if sample is not None and sample.in_mbps is not None and interface.speed_mbps:
            utilisation = round(sample.in_mbps / interface.speed_mbps * 100, 1)

        if (
            utilisation is not None
            and utilisation_rule is not None
            and utilisation_rule.enabled
            and utilisation_rule.threshold is not None
            and utilisation >= utilisation_rule.threshold
        ):
            alert = raise_alert(
                session,
                utilisation_rule,
                subject_type="interface",
                subject_id=interface.id,
                subject_label=label,
                site=device.site,
                summary=(
                    f"{interface.name} on {device.name} at {utilisation:.0f}% of "
                    f"{interface.speed_mbps} Mbps"
                ),
                detail=f"{sample.in_mbps:.1f} Mbps inbound",
                value=utilisation,
                now=stamp,
            )
            if alert is not None:
                raised.append(alert)
        else:
            resolve(
                session,
                rule_key=PORT_UTILISATION,
                subject_type="interface",
                subject_id=interface.id,
                reason="below_threshold",
                now=stamp,
            )

    return raised


def evaluate_endpoint(
    session: Session,
    endpoint: Endpoint,
    *,
    now: datetime | None = None,
    collected: bool = False,
) -> list[Alert]:
    stamp = now or _now()
    configured = rules(session)
    rule = configured.get(ENDPOINT_FAILED)

    if endpoint.status == "error":
        alert = raise_alert(
            session,
            rule,
            subject_type="endpoint",
            subject_id=endpoint.id,
            subject_label=endpoint.hostname,
            site=endpoint.site,
            summary=f"Inventory collection failed for {endpoint.hostname}",
            detail=endpoint.last_error,
            now=stamp,
        )
        return [alert] if alert is not None else []

    resolve(
        session,
        rule_key=ENDPOINT_FAILED,
        subject_type="endpoint",
        subject_id=endpoint.id,
        reason="collection_succeeded",
        now=stamp,
    )
    if collected:
        resolve(
            session,
            rule_key=ENDPOINT_STALE,
            subject_type="endpoint",
            subject_id=endpoint.id,
            reason="collected_recently",
            now=stamp,
        )
    return []


def sweep(session: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Evaluate time-based conditions and prune alerts for removed subjects.

    Runs on a schedule, because "not polled recently" cannot be detected by the
    poll that never happened.
    """
    stamp = now or _now()
    configured = rules(session)
    opened = 0
    resolved = 0

    stale_rule = configured.get(DEVICE_STALE)
    if stale_rule is not None and stale_rule.enabled and stale_rule.threshold:
        cutoff = stamp - timedelta(minutes=stale_rule.threshold)
        for device in session.query(NetworkDevice).filter(NetworkDevice.collector == "snmp"):
            last = as_utc(device.last_polled_at)
            if last is None or last < cutoff:
                minutes = None if last is None else round((stamp - last).total_seconds() / 60)
                alert = raise_alert(
                    session,
                    stale_rule,
                    subject_type="device",
                    subject_id=device.id,
                    subject_label=device.name,
                    site=device.site,
                    summary=(
                        f"{device.name} has never been polled"
                        if minutes is None
                        else f"{device.name} has not been polled for {minutes} minutes"
                    ),
                    value=None if minutes is None else float(minutes),
                    now=stamp,
                )
                opened += 1 if alert is not None and alert.occurrences == 1 else 0
            else:
                resolved += 1 if resolve(
                    session,
                    rule_key=DEVICE_STALE,
                    subject_type="device",
                    subject_id=device.id,
                    reason="poll_recent",
                    now=stamp,
                ) else 0

    endpoint_rule = configured.get(ENDPOINT_STALE)
    if endpoint_rule is not None and endpoint_rule.enabled and endpoint_rule.threshold:
        cutoff = stamp - timedelta(days=endpoint_rule.threshold)
        for endpoint in session.query(Endpoint):
            last = as_utc(endpoint.last_seen_at)
            if last is None or last < cutoff:
                days = None if last is None else round((stamp - last).total_seconds() / 86400)
                alert = raise_alert(
                    session,
                    endpoint_rule,
                    subject_type="endpoint",
                    subject_id=endpoint.id,
                    subject_label=endpoint.hostname,
                    site=endpoint.site,
                    summary=(
                        f"{endpoint.hostname} has never been collected"
                        if days is None
                        else f"{endpoint.hostname} has not been collected for {days} days"
                    ),
                    value=None if days is None else float(days),
                    now=stamp,
                )
                opened += 1 if alert is not None and alert.occurrences == 1 else 0
            else:
                resolved += 1 if resolve(
                    session,
                    rule_key=ENDPOINT_STALE,
                    subject_type="endpoint",
                    subject_id=endpoint.id,
                    reason="collected_recently",
                    now=stamp,
                ) else 0

    resolved += prune_orphans(session, now=stamp)
    return {"opened": opened, "resolved": resolved}


def prune_orphans(session: Session, *, now: datetime | None = None) -> int:
    """Resolve alerts whose subject was deleted, so the list cannot rot."""
    stamp = now or _now()
    resolved = 0
    for alert in session.query(Alert).filter(Alert.state != RESOLVED):
        if alert.subject_type == "device":
            exists = session.get(NetworkDevice, alert.subject_id) is not None
        elif alert.subject_type == "interface":
            exists = session.get(NetworkInterface, alert.subject_id) is not None
        elif alert.subject_type == "endpoint":
            exists = session.get(Endpoint, alert.subject_id) is not None
        else:
            exists = True
        if not exists:
            alert.state = RESOLVED
            alert.resolved_at = stamp
            alert.resolved_by = "system"
            alert.resolution = "subject_removed"
            resolved += 1
    if resolved:
        session.flush()
    return resolved
