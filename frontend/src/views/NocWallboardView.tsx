import { useEffect, useState } from "react";

import { api, type NocSummary } from "../api";

export function NocWallboardView({
  site,
  onExit,
}: {
  site?: string;
  onExit: () => void;
}) {
  const [data, setData] = useState<NocSummary | null>(null);
  const [slide, setSlide] = useState(0);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    let active = true;
    const load = () => {
      api
        .nocSummary(site)
        .then((res) => {
          if (active) setData(res);
        })
        .catch(() => undefined);
    };
    load();
    const poll = window.setInterval(load, 15000);
    return () => {
      active = false;
      window.clearInterval(poll);
    };
  }, [site]);

  useEffect(() => {
    if (paused) return;
    const rot = window.setInterval(() => setSlide((s) => (s + 1) % 3), 12000);
    return () => window.clearInterval(rot);
  }, [paused]);

  const titles = [
    "1/3 · FLEET, SERVERS & SECURITY POSTURE",
    "2/3 · NETWORK TOP TALKERS & WI-FI HEATMAP",
    "3/3 · ACTIVE HELPDESK QUEUE",
  ];

  return (
    <div
      style={{
        minHeight: "100vh",
        background: "#05090f",
        color: "#f8fafc",
        padding: 24,
        fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif",
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          borderBottom: "1px solid #1e293b",
          paddingBottom: 14,
          marginBottom: 20,
        }}
      >
        <div>
          <div style={{ fontSize: 12, letterSpacing: 2, color: "#38bdf8", fontWeight: 700 }}>
            AD-NMS CENTRAL NOC WALLBOARD · {data?.site?.toUpperCase() ?? "LIVE"}
          </div>
          <h1 style={{ margin: "4px 0 0", fontSize: 28 }}>{titles[slide]}</h1>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button type="button" className="btn ghost tiny" onClick={() => setSlide((s) => (s + 1) % 3)}>
            Next Slide
          </button>
          <button type="button" className="btn ghost tiny" onClick={() => setPaused((p) => !p)}>
            {paused ? "Resume Rotation" : "Pause Rotation"}
          </button>
          <button type="button" className="btn primary tiny" onClick={onExit}>
            Exit NOC Mode
          </button>
        </div>
      </header>

      {!data ? (
        <p style={{ fontSize: 20, color: "#94a3b8" }}>Loading live NOC telemetry…</p>
      ) : (
        <>
          {slide === 0 && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 18 }}>
              {[
                { label: "ENDPOINTS ONLINE", value: `${data.endpoints_online} / ${data.endpoints_total}`, color: "#22c55e" },
                { label: "NETWORK DEVICES", value: String(data.devices_total), color: "#38bdf8" },
                { label: "LINUX / MAC SSH HOSTS", value: String(data.ssh_hosts_total), color: "#a78bfa" },
                { label: "OPEN TICKETS", value: `${data.open_tickets} (${data.critical_tickets} CRIT)`, color: data.critical_tickets > 0 ? "#ef4444" : "#f59e0b" },
                { label: "OPEN EDR INCIDENTS", value: String(data.open_edr_incidents), color: data.open_edr_incidents > 0 ? "#ef4444" : "#22c55e" },
                { label: "CRITICAL PATCHES PENDING", value: String(data.pending_critical_patches), color: data.pending_critical_patches > 0 ? "#f59e0b" : "#22c55e" },
                { label: "WI-FI CLIENTS", value: `${data.wifi_total_clients} (${data.wifi_aps_total} APs)`, color: "#06b6d4" },
              ].map((kpi) => (
                <div
                  key={kpi.label}
                  style={{
                    background: "#0f172a",
                    border: `2px solid ${kpi.color}`,
                    borderRadius: 14,
                    padding: 22,
                  }}
                >
                  <div style={{ fontSize: 13, letterSpacing: 1, color: "#94a3b8" }}>{kpi.label}</div>
                  <div style={{ fontSize: 42, fontWeight: 800, color: kpi.color, marginTop: 8 }}>{kpi.value}</div>
                </div>
              ))}
            </div>
          )}

          {slide === 1 && (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 20 }}>
              <div style={{ background: "#0f172a", borderRadius: 14, padding: 20, border: "1px solid #1e293b" }}>
                <h2 style={{ marginTop: 0, color: "#38bdf8" }}>NetFlow Top Talkers</h2>
                {data.top_talkers.length === 0 ? (
                  <p style={{ color: "#94a3b8" }}>No NetFlow samples yet.</p>
                ) : (
                  data.top_talkers.map((f) => (
                    <div key={f.id} style={{ display: "flex", justifyContent: "space-between", padding: "10px 0", borderBottom: "1px solid #1e293b", fontSize: 18 }}>
                      <span><strong>{f.src_hostname ?? f.src_ip}</strong> · {f.application}</span>
                      <span style={{ color: "#38bdf8", fontWeight: 700 }}>{f.bandwidth_mbps} Mbps</span>
                    </div>
                  ))
                )}
              </div>
              <div style={{ background: "#0f172a", borderRadius: 14, padding: 20, border: "1px solid #1e293b" }}>
                <h2 style={{ marginTop: 0, color: "#22c55e" }}>Wi-Fi Floor Heatmap</h2>
                {data.wifi_aps.length === 0 ? (
                  <p style={{ color: "#94a3b8" }}>No Wi-Fi APs polled yet.</p>
                ) : (
                  data.wifi_aps.map((ap) => (
                    <div key={ap.id} style={{ display: "flex", justifyContent: "space-between", padding: "10px 0", borderBottom: "1px solid #1e293b", fontSize: 18 }}>
                      <span><strong>{ap.name}</strong> ({ap.floor} · {ap.zone})</span>
                      <span style={{ color: ap.health === "optimal" ? "#22c55e" : "#f59e0b", fontWeight: 700 }}>
                        {ap.connected_clients} clients · {ap.interference_pct}% RF
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {slide === 2 && (
            <div style={{ background: "#0f172a", borderRadius: 14, padding: 22, border: "1px solid #1e293b" }}>
              <h2 style={{ marginTop: 0, color: "#f59e0b" }}>Open Helpdesk Queue ({data.open_tickets})</h2>
              {data.recent_tickets.length === 0 ? (
                <p style={{ fontSize: 22, color: "#22c55e" }}>All clear — zero open tickets.</p>
              ) : (
                data.recent_tickets.map((t, i) => (
                  <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "14px 0", borderBottom: "1px solid #1e293b", fontSize: 20 }}>
                    <span><strong>[{t.priority.toUpperCase()}]</strong> {t.title} — <span style={{ color: "#94a3b8" }}>{t.department}</span></span>
                    <span style={{ color: "#38bdf8" }}>{t.status}</span>
                  </div>
                ))
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
