"""One-click Executive & Compliance reports (printable HTML/PDF and CSV)."""

from datetime import datetime, timezone
import html

from fastapi import APIRouter, Depends, Response

from app.ad_directory import DirectoryError, get_directory
from app.auth import require_access
from app.csv_export import csv_response
from app.database import SessionLocal
from app.models import Alert, AuthSession, Endpoint, LatencyProbe, NetworkDevice
from app.security_ops import _scan_blacklist_violations

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


def _sites(actor: AuthSession) -> set[str]:
    return {scope.split(":", 1)[1] for scope in actor.scopes if scope.startswith("site:")}


@router.get("/compliance.csv")
def export_compliance_csv(
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> Response:
    sites = _sites(actor)
    with SessionLocal() as session:
        endpoints = (
            session.query(Endpoint).filter(Endpoint.site.in_(sites)).order_by(Endpoint.hostname).all()
        )
    return csv_response(
        "ad-nms-compliance-report.csv",
        (
            "hostname",
            "site",
            "ip_address",
            "mac_address",
            "os_name",
            "online",
            "logged_in_user",
            "pending_reboot",
            "quarantined",
            "status",
        ),
        (
            (
                ep.hostname,
                ep.site,
                ep.ip_address or "",
                ep.mac_address or "",
                ep.os_name or "",
                "yes" if ep.online else ("no" if ep.online is False else "unknown"),
                ep.logged_in_user or "",
                "yes" if ep.pending_reboot else "no",
                "yes" if ep.quarantined else "no",
                ep.status,
            )
            for ep in endpoints
        ),
    )


@router.get("/compliance.html")
def export_compliance_html(
    actor: AuthSession = Depends(require_access("endpoint.read")),
) -> Response:
    """Self-contained printable Executive & Compliance report (Print -> Save as PDF)."""
    sites = _sites(actor)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ad_summary = None
    try:
        ad_summary = get_directory().summary(set(actor.scopes))
    except DirectoryError:
        pass

    with SessionLocal() as session:
        endpoints = (
            session.query(Endpoint).filter(Endpoint.site.in_(sites)).order_by(Endpoint.hostname).all()
        )
        devices = (
            session.query(NetworkDevice)
            .filter(NetworkDevice.site.in_(sites))
            .order_by(NetworkDevice.name)
            .all()
        )
        open_alerts = (
            session.query(Alert)
            .filter(Alert.site.in_(sites), Alert.state.in_(("open", "acknowledged")))
            .count()
        )
        probes = (
            session.query(LatencyProbe)
            .filter(LatencyProbe.site.in_(sites))
            .order_by(LatencyProbe.probed_at.desc())
            .limit(8)
            .all()
        )
        violations = _scan_blacklist_violations(session, sites)

    online = sum(1 for e in endpoints if e.online is True)
    quarantined = sum(1 for e in endpoints if e.quarantined)
    pending_reboot = sum(1 for e in endpoints if e.pending_reboot)

    ep_rows = "\n".join(
        f"<tr><td>{html.escape(e.hostname)}</td><td>{html.escape(e.ip_address or '—')}</td>"
        f"<td>{html.escape(e.mac_address or '—')}</td><td>{html.escape(e.os_name or '—')}</td>"
        f"<td>{'Online' if e.online else ('Offline' if e.online is False else 'Unknown')}</td>"
        f"<td>{html.escape(e.logged_in_user or '—')}</td>"
        f"<td>{'YES' if e.quarantined else 'No'}</td></tr>"
        for e in endpoints
    )
    probe_rows = "\n".join(
        f"<tr><td>{html.escape(p.probe_type.upper())}</td><td>{html.escape(p.target)}</td>"
        f"<td>{'OK' if p.ok else 'FAIL'}</td><td>{p.latency_ms if p.latency_ms is not None else '—'} ms</td></tr>"
        for p in probes
    )
    bl_rows = "\n".join(
        f"<tr><td>{html.escape(v.hostname)}</td><td>{html.escape(v.software_name)}</td>"
        f"<td>{html.escape(v.matched_pattern)}</td><td>{html.escape(v.severity)}</td></tr>"
        for v in violations
    )

    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AD-NMS Executive & Compliance Report</title>
<style>
body{{font-family:Segoe UI,system-ui,sans-serif;margin:28px;color:#0f1c24;background:#fff}}
h1{{margin:0 0 4px}} .meta{{color:#516672;font-size:13px;margin-bottom:18px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-bottom:20px}}
.kpi{{border:1px solid #d0dce3;border-radius:8px;padding:10px 12px}}
.kpi small{{display:block;color:#516672;font-size:11px;text-transform:uppercase}}
.kpi strong{{font-size:22px}}
table{{width:100%;border-collapse:collapse;font-size:12px;margin:10px 0 22px}}
th,td{{border-bottom:1px solid #e2ebf0;padding:6px 8px;text-align:left}}
th{{background:#f3f6f8}}
.print-btn{{padding:8px 14px;background:#0f1c24;color:#fff;border:0;border-radius:6px;cursor:pointer;float:right}}
@media print{{.print-btn{{display:none}}}}
</style></head><body>
<button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
<h1>AD-NMS Executive & Compliance Report</h1>
<div class="meta">Generated {now} · Operator: {html.escape(actor.display_name)} · Sites: {html.escape(', '.join(sorted(sites)))}</div>
<div class="kpis">
  <div class="kpi"><small>Managed PCs</small><strong>{len(endpoints)}</strong></div>
  <div class="kpi"><small>Online</small><strong>{online}</strong></div>
  <div class="kpi"><small>Network Devices</small><strong>{len(devices)}</strong></div>
  <div class="kpi"><small>Open Alerts</small><strong>{open_alerts}</strong></div>
  <div class="kpi"><small>Quarantined</small><strong>{quarantined}</strong></div>
  <div class="kpi"><small>Pending Reboot</small><strong>{pending_reboot}</strong></div>
  <div class="kpi"><small>Blacklist Hits</small><strong>{len(violations)}</strong></div>
  <div class="kpi"><small>AD Locked Users</small><strong>{ad_summary.locked_users if ad_summary else '—'}</strong></div>
</div>
<h2>Domain Controller & File Server Latency Probes</h2>
<table><thead><tr><th>Protocol</th><th>Target</th><th>Status</th><th>Latency</th></tr></thead><tbody>{probe_rows or '<tr><td colspan="4">No probes recorded</td></tr>'}</tbody></table>
<h2>Blacklisted Software Violations</h2>
<table><thead><tr><th>Host</th><th>Software</th><th>Rule</th><th>Severity</th></tr></thead><tbody>{bl_rows or '<tr><td colspan="4">No violations detected</td></tr>'}</tbody></table>
<h2>Fleet Inventory ({len(endpoints)} Endpoints)</h2>
<table><thead><tr><th>Hostname</th><th>IP</th><th>MAC</th><th>OS</th><th>State</th><th>Signed-in User</th><th>Quarantined</th></tr></thead><tbody>{ep_rows}</tbody></table>
</body></html>"""
    return Response(content=body, media_type="text/html; charset=utf-8")
