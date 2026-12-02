import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type AuditEvent,
  type DirectorySummary,
  type NetworkDevice,
  type NetworkInterface,
  type SamplePoint,
  type AlertPage,
} from "../api";
import { Faceplate } from "../components/Faceplate";
import { NetworkScene3D, type NetworkNode3D } from "../components/NetworkScene3D";
import { PageGuide } from "../components/PageGuide";
import { TrafficChart } from "../components/TrafficChart";
import { Button } from "@/components/ui/button";
import { useUi } from "../i18n";

type Destination =
  | "alerts"
  | "directory"
  | "telemetry"
  | "activity"
  | "endpoints"
  | "infrastructure"
  | "ops"
  | "hospital"
  | "advanced";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function clock(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function outcomeClass(outcome: string) {
  if (outcome === "succeeded") return "chip ok";
  if (outcome === "rejected" || outcome === "failed") return "chip crit";
  if (outcome === "duplicate_ignored") return "chip";
  return "chip warn";
}

export function Overview({ onNavigate }: { onNavigate: (view: Destination) => void }) {
  const { lang } = useUi();
  const isAr = lang === "ar";
  const [summary, setSummary] = useState<DirectorySummary | null>(null);
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [ports, setPorts] = useState<NetworkInterface[]>([]);
  const [portId, setPortId] = useState("");
  const [points, setPoints] = useState<SamplePoint[]>([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [alertPage, setAlertPage] = useState<AlertPage | null>(null);
  const [auto, setAuto] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    setNote("");
    const [summaryResult, deviceResult, eventResult, alertResult] = await Promise.allSettled([
      api.summary(),
      api.devices(),
      api.events(6),
      api.alerts("active"),
    ]);
    setSummary(summaryResult.status === "fulfilled" ? summaryResult.value : null);
    if (deviceResult.status === "fulfilled") {
      setDevices(deviceResult.value.items);
      setDeviceId((current) => current || deviceResult.value.items[0]?.id || "");
    }
    setEvents(eventResult.status === "fulfilled" ? eventResult.value.items : []);
    setAlertPage(alertResult.status === "fulfilled" ? alertResult.value : null);
    setBusy(false);
  }, []);

  useEffect(() => {
    if (!auto) {
      return;
    }
    const timer = window.setInterval(() => void load(), 30000);
    return () => window.clearInterval(timer);
  }, [auto, load]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!deviceId) {
      setPorts([]);
      return;
    }
    let cancelled = false;
    api
      .interfaces(deviceId)
      .then((body) => {
        if (cancelled) {
          return;
        }
        setPorts(body.items);
        const busiest = [...body.items].sort(
          (a, b) => (b.latest?.in_mbps ?? -1) - (a.latest?.in_mbps ?? -1),
        )[0];
        setPortId(busiest?.id ?? "");
      })
      .catch((error) => {
        if (!cancelled) {
          setNote(describe(error));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [deviceId]);

  useEffect(() => {
    if (!portId) {
      setPoints([]);
      return;
    }
    let cancelled = false;
    api
      .samples(portId, 1440)
      .then((body) => {
        if (!cancelled) {
          setPoints(body.points);
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setNote(describe(error));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [portId]);

  const device = devices.find((item) => item.id === deviceId) ?? null;
  const selectedPort = ports.find((port) => port.id === portId) ?? null;
  const totalPorts = devices.reduce((sum, device) => sum + device.interface_count, 0);
  const peak = ports.reduce((highest, port) => Math.max(highest, port.latest?.in_mbps ?? 0), 0);
  const locked = summary?.locked_users ?? 0;
  const failing = devices.filter((device) => device.status === "error");
  const activeAlerts = alertPage?.items ?? [];
  const alertCount = (alertPage?.counts.open ?? 0) + (alertPage?.counts.acknowledged ?? 0);

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Overview</h1>
          <p>Directory health and switch throughput for the pilot scope.</p>
        </div>
        <div className="view-actions">
          <a
            className="btn ghost"
            href="/api/v1/reports/compliance.html"
            target="_blank"
            rel="noreferrer"
          >
            Executive report (PDF)
          </a>
          <a className="btn ghost" href="/api/v1/reports/compliance.csv">
            Compliance CSV
          </a>
          <button
            type="button"
            className="btn ghost"
            aria-pressed={auto}
            onClick={() => setAuto((current) => !current)}
          >
            {auto ? "Auto-refresh on" : "Auto-refresh off"}
          </button>
          <button type="button" className="btn ghost" onClick={() => void load()} disabled={busy}>
            Refresh
          </button>
        </div>
      </div>

      <PageGuide
        title="Overview"
        summary="Live operational snapshot of Active Directory totals, active alerts, switch traffic, and recent audit events."
        steps={[
          { label: "Check KPIs", detail: "Spot locked AD accounts, active alerts, and switch link status at a glance." },
          { label: "Jump directly", detail: "Click any section card or sidebar group to act on users, PCs, switches, or policies." },
          { label: "Auto-refresh", detail: "Toggle Auto-refresh in the top-right to keep switch throughput charts updating live." },
        ]}
      />

      {/* Signature Live Network Health Pulse Hero */}
      {(() => {
        const issueTotal = (locked > 0 ? 1 : 0) + (failing.length > 0 ? 1 : 0) + (alertCount > 0 ? 1 : 0);
        const hasIssues = issueTotal > 0;
        return (
          <section className={`health-hero${hasIssues ? " is-alert" : ""}`} aria-label="Local network health">
            <div className="health-hero-left">
              <span className="health-beacon" aria-hidden="true" />
              <div>
                <h2>
                  {hasIssues
                    ? isAr
                      ? `يوجد ${issueTotal} مشكلة تحتاج انتباهك الآن`
                      : `${issueTotal} issue${issueTotal === 1 ? "" : "s"} need your attention right now`
                    : isAr
                      ? "الشبكة المحلية والدليل النشط يعملان بشكل ممتاز"
                      : "All local network & Active Directory systems healthy"}
                </h2>
                <p>
                  {isAr
                    ? `${summary?.users ?? "—"} مستخدم · ${devices.length} سويتش (${totalPorts} منفذ) · ${alertCount} تنبيه نشط`
                    : `${summary?.users ?? "—"} users in scope · ${devices.length} switch${devices.length === 1 ? "" : "es"} (${totalPorts} ports) · ${alertCount} active alert${alertCount === 1 ? "" : "s"}`}
                </p>
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <Button type="button" onClick={() => onNavigate("endpoints")}>
                {isAr ? "التحكم بالأجهزة (PCs)" : "Control PCs & RDP"}
              </Button>
              <Button type="button" variant="outline" onClick={() => onNavigate("infrastructure")}>
                {isAr ? "خريطة الشبكة والفحص" : "Topology & LAN Scan"}
              </Button>
            </div>
          </section>
        );
      })()}

      {/* Plain-Language "Needs Attention Now" Triage Strip */}
      {(locked > 0 || failing.length > 0 || alertCount > 0) && (
        <div className="triage-strip" aria-label="Issues needing attention">
          {locked > 0 && (
            <div className="triage-card">
              <div>
                <strong>
                  {isAr ? `${locked} حساب مقفل في الدليل النشط` : `${locked} locked AD account${locked === 1 ? "" : "s"}`}
                </strong>
                <span>{isAr ? "الموظف لا يستطيع تسجيل الدخول" : "Staff cannot sign in until unlocked"}</span>
              </div>
              <button type="button" className="btn tiny" onClick={() => onNavigate("directory")}>
                {isAr ? "فك القفل" : "Unlock →"}
              </button>
            </div>
          )}
          {failing.length > 0 && (
            <div className="triage-card is-crit">
              <div>
                <strong>
                  {isAr ? `${failing.length} سويتش لا يستجيب` : `${failing.length} switch${failing.length === 1 ? "" : "es"} unreachable`}
                </strong>
                <span>{failing.map((d) => d.name).join(", ")}</span>
              </div>
              <button type="button" className="btn tiny" onClick={() => onNavigate("telemetry")}>
                {isAr ? "فحص السويتش" : "Inspect →"}
              </button>
            </div>
          )}
          {alertCount > 0 && (
            <div className="triage-card is-crit">
              <div>
                <strong>
                  {isAr ? `${alertCount} تنبيه نشط على الشبكة` : `${alertCount} active network alert${alertCount === 1 ? "" : "s"}`}
                </strong>
                <span>{isAr ? "راجع التنبيهات واعتمدها أو أغلقها" : "Review, acknowledge, or resolve"}</span>
              </div>
              <button type="button" className="btn tiny" onClick={() => onNavigate("alerts")}>
                {isAr ? "عرض التنبيهات" : "Open Alerts →"}
              </button>
            </div>
          )}
        </div>
      )}

      {/* 6-Tile Plain-Language Quick Task Launcher for Mid/Low-Level Staff */}
      <div className="quick-grid" aria-label="Common IT tasks">
        <button type="button" className="quick-tile" onClick={() => onNavigate("directory")}>
          <span className="quick-tile-kicker">{isAr ? "المستخدمون" : "Users & AD"}</span>
          <strong>{isAr ? "فك قفل / كلمة مرور" : "Unlock or Reset User"}</strong>
          <small>{isAr ? "ابحث عن موظف، فك القفل، أو أعد تعيين كلمة المرور" : "Find staff, unlock accounts, reset passwords"}</small>
        </button>
        <button type="button" className="quick-tile" onClick={() => onNavigate("endpoints")}>
          <span className="quick-tile-kicker">{isAr ? "أجهزة الكمبيوتر" : "Workstations"}</span>
          <strong>{isAr ? "تحكم بجهاز / RDP" : "Find PC or Open RDP"}</strong>
          <small>{isAr ? "حدد جهاز الموظف، أعد التشغيل، أو افتح سطح المكتب البعيد" : "Locate user's PC, restart, clear print queue, RDP"}</small>
        </button>
        <button type="button" className="quick-tile" onClick={() => onNavigate("hospital")}>
          <span className="quick-tile-kicker">{isAr ? "السويتشات و QR" : "Ports & QR"}</span>
          <strong>{isAr ? "تحديد منفذ السويتش" : "Locate Switch Port"}</strong>
          <small>{isAr ? "اعرف منفذ السويتش لأي جهاز أو امسح رمز QR للأصل" : "See which port any PC is plugged into or scan QR"}</small>
        </button>
        <button type="button" className="quick-tile" onClick={() => onNavigate("infrastructure")}>
          <span className="quick-tile-kicker">{isAr ? "الشبكة المحلية" : "Local LAN"}</span>
          <strong>{isAr ? "فحص الشبكة والخريطة" : "Scan LAN & Topology"}</strong>
          <small>{isAr ? "اكشف الأجهزة الدخيلة وراقب خريطة الشبكة و DNS/DHCP" : "Spot rogue IPs, view live map, manage DNS/DHCP"}</small>
        </button>
        <button type="button" className="quick-tile" onClick={() => onNavigate("ops")}>
          <span className="quick-tile-kicker">{isAr ? "الدعم والأصول" : "Helpdesk"}</span>
          <strong>{isAr ? "التذاكر والأصول" : "Tickets & Asset Labels"}</strong>
          <small>{isAr ? "عالج بلاغات الأقسام، اطبع ملصقات QR، أو احظر IP" : "Resolve tickets, print QR stickers, block rogue IP"}</small>
        </button>
        <button type="button" className="quick-tile" onClick={() => onNavigate("advanced")}>
          <span className="quick-tile-kicker">{isAr ? "متقدم" : "Automation"}</span>
          <strong>{isAr ? "واي فاي، تحديثات، SSH" : "Wi-Fi, Patches & SSH"}</strong>
          <small>{isAr ? "خرائط الواي فاي، تحديثات CVE، NetFlow، وتعيين الموظفين" : "Wi-Fi heatmap, CVE patches, NetFlow, onboarding"}</small>
        </button>
      </div>

      {/* Interactive Three.js 3D Local Network Topology */}
      <NetworkScene3D
        title={isAr ? "خريطة الشبكة المحلية ثلاثية الأبعاد (3D)" : "Live 3D Local Network Topology"}
        subtitle={
          isAr
            ? "اسحب للتدوير · الأخضر = سليم · الأحمر = يحتاج مراجعة"
            : "Drag to orbit · Emerald = Healthy · Red = Needs Attention"
        }
        nodes={
          devices.map(
            (d): NetworkNode3D => ({
              id: d.id,
              label: d.name,
              role: "switch",
              status: d.status === "error" ? "error" : "ok",
            }),
          )
        }
      />

      <dl className="kpis">
        <div className="kpi">
          <dt>Users in scope</dt>
          <dd>
            {summary?.users ?? "—"}
            <span className="unit">accounts</span>
          </dd>
        </div>
        <div className={`kpi${locked > 0 ? " alert" : ""}`}>
          <dt>Locked accounts</dt>
          <dd>
            {summary ? locked : "—"}
            <span className="unit">need review</span>
          </dd>
        </div>
        <div className="kpi">
          <dt>Ports observed</dt>
          <dd>
            {totalPorts}
            <span className="unit">
              on {devices.length} switch{devices.length === 1 ? "" : "es"}
            </span>
          </dd>
        </div>
        <div className="kpi">
          <dt>Peak inbound</dt>
          <dd>
            {ports.length === 0 ? "—" : peak.toFixed(1)}
            <span className="unit">Mbps</span>
          </dd>
        </div>
      </dl>

      <div className="grid">
        <div className="stack">
          <section className="panel" aria-labelledby="faceplate-title">
            <div className="panel-head">
              <h2 className="panel-title" id="faceplate-title">
                Faceplate
              </h2>
              <span className="chip">{ports.length} ports</span>
              <span className="spacer" />
              <button type="button" className="btn ghost tiny" onClick={() => onNavigate("telemetry")}>
                Open telemetry
              </button>
            </div>
            {devices.length > 1 && (
              <div className="device-tabs">
                {devices.map((device) => (
                  <button
                    key={device.id}
                    type="button"
                    className="device-tab"
                    aria-pressed={device.id === deviceId}
                    onClick={() => setDeviceId(device.id)}
                  >
                    {device.name}
                  </button>
                ))}
              </div>
            )}
            <Faceplate ports={ports} selectedId={portId} onSelect={setPortId} />
            {selectedPort && (
              <div className="port-readout">
                <strong>{selectedPort.name}</strong>
                <span className="metric">
                  <em>In</em>
                  {selectedPort.latest?.in_mbps?.toFixed(1) ?? "—"} Mbps
                </span>
                <span className="metric">
                  <em>Out</em>
                  {selectedPort.latest?.out_mbps?.toFixed(1) ?? "—"} Mbps
                </span>
                <span className="metric">
                  <em>Link</em>
                  {selectedPort.speed_mbps ? `${selectedPort.speed_mbps} Mbps` : "unknown"}
                </span>
                <span className={selectedPort.latest?.quality === "ok" ? "chip ok" : "chip warn"}>
                  {selectedPort.latest?.quality ?? "no data"}
                </span>
              </div>
            )}
          </section>

          <section className="panel" aria-labelledby="traffic-title">
            <div className="panel-head">
              <h2 className="panel-title" id="traffic-title">
                Traffic — {selectedPort?.name ?? "no port selected"}
              </h2>
              <span className="chip">last 24 h</span>
              {device?.last_polled_at && (
                <span className="node-kind">
                  polled{" "}
                  {new Date(device.last_polled_at).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </span>
              )}
            </div>
            <TrafficChart
              points={points}
              label={selectedPort?.name ?? "port"}
              emptyHint="No samples in the last 24 hours. Poll the switch from Telemetry to start a series."
            />
            {points.length > 0 && points.length < 4 && (
              <p className="node-kind" style={{ padding: "0 16px 14px" }}>
                Only {points.length} sample{points.length === 1 ? "" : "s"} in this window — poll
                again to build a series.
              </p>
            )}
          </section>
        </div>

        <div className="stack">
          <section className="panel" aria-labelledby="attention-title">
            <div className="panel-head">
              <h2 className="panel-title" id="attention-title">
                Needs attention
              </h2>
              <span className="spacer" />
              {alertCount > 0 && (
                <span className="chip crit">
                  {alertCount} alert{alertCount === 1 ? "" : "s"}
                </span>
              )}
            </div>
            {locked === 0 && failing.length === 0 && activeAlerts.length === 0 ? (
              <p className="empty">Nothing needs attention in the pilot scope.</p>
            ) : (
              <div className="attn">
                {activeAlerts.slice(0, 3).map((alert) => (
                  <div className="attn-item" key={alert.id}>
                    <span
                      className={
                        alert.severity === "critical" ? "attn-count crit" : "attn-count"
                      }
                    >
                      {alert.severity === "critical" ? "!" : "▲"}
                    </span>
                    <span className="attn-copy">
                      <strong>{alert.summary}</strong>
                      <small>
                        {alert.state === "acknowledged" ? "acknowledged" : "open"} ·{" "}
                        {alert.occurrences} observation{alert.occurrences === 1 ? "" : "s"}
                      </small>
                    </span>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      style={{ marginLeft: "auto" }}
                      onClick={() => onNavigate("alerts")}
                    >
                      View
                    </button>
                  </div>
                ))}
                {alertCount > activeAlerts.length && (
                  <p className="node-kind" style={{ padding: "0 16px 10px" }}>
                    {alertCount - activeAlerts.length} more active alert(s) in the queue.
                  </p>
                )}
                {locked > 0 && (
                  <div className="attn-item">
                    <span className="attn-count">{locked}</span>
                    <span className="attn-copy">
                      <strong>Accounts locked out</strong>
                      <small>Sign-in blocked until unlocked</small>
                    </span>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      style={{ marginLeft: "auto" }}
                      onClick={() => onNavigate("directory")}
                    >
                      Review
                    </button>
                  </div>
                )}
                {failing.map((device) => (
                  <div className="attn-item" key={device.id}>
                    <span className="attn-count">!</span>
                    <span className="attn-copy">
                      <strong>{device.name}</strong>
                      <small>{device.status_detail ?? "Collection failed"}</small>
                    </span>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      style={{ marginLeft: "auto" }}
                      onClick={() => onNavigate("telemetry")}
                    >
                      Inspect
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="panel" aria-labelledby="activity-title">
            <div className="panel-head">
              <h2 className="panel-title" id="activity-title">
                Recent activity
              </h2>
              <span className="spacer" />
              <button type="button" className="btn ghost tiny" onClick={() => onNavigate("activity")}>
                All
              </button>
            </div>
            {events.length === 0 ? (
              <p className="empty">No audit events yet. Helpdesk actions appear here as they happen.</p>
            ) : (
              <ul className="activity">
                {events.map((event) => (
                  <li key={event.id}>
                    <time dateTime={event.created_at}>{clock(event.created_at)}</time>
                    <span className="act-main">
                      <b>{event.action.replaceAll("_", " ")}</b>
                      <small>{event.target_type.replaceAll("_", " ")}</small>
                    </span>
                    <span className={outcomeClass(event.outcome)}>{event.outcome.replaceAll("_", " ")}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      {devices.length > 0 && (
        <section className="panel" aria-labelledby="fleet-title" style={{ marginTop: 18 }}>
          <div className="panel-head">
            <h2 className="panel-title" id="fleet-title">
              Fleet
            </h2>
            <span className="chip">
              {devices.length} switch{devices.length === 1 ? "" : "es"}
            </span>
            <span className="spacer" />
            <button type="button" className="btn ghost tiny" onClick={() => onNavigate("telemetry")}>
              Open telemetry
            </button>
          </div>
          <div className="table-wrap">
            <table className="grid-table">
              <thead>
                <tr>
                  <th scope="col">Switch</th>
                  <th scope="col">Site</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="num right">
                    Ports
                  </th>
                  <th scope="col" className="num right">
                    Last poll
                  </th>
                </tr>
              </thead>
              <tbody>
                {devices.map((item) => (
                  <tr key={item.id} className={item.id === deviceId ? "is-selected" : undefined}>
                    <td>
                      <button
                        type="button"
                        className="linkish"
                        aria-pressed={item.id === deviceId}
                        onClick={() => setDeviceId(item.id)}
                      >
                        {item.name}
                      </button>
                    </td>
                    <td className="num">{item.site}</td>
                    <td>
                      <span
                        className={
                          item.status === "ok"
                            ? "chip ok"
                            : item.status === "error"
                              ? "chip crit"
                              : "chip"
                        }
                      >
                        {item.status}
                      </span>
                    </td>
                    <td className="num right">{item.interface_count}</td>
                    <td className="num right">
                      {item.last_polled_at
                        ? new Date(item.last_polled_at).toLocaleTimeString([], {
                            hour: "2-digit",
                            minute: "2-digit",
                          })
                        : "never"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {note && (
        <p role="status" className="status">
          {note}
        </p>
      )}
    </>
  );
}
