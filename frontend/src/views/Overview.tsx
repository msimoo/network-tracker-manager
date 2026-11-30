import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type AuditEvent,
  type DirectorySummary,
  type NetworkDevice,
  type NetworkInterface,
  type SamplePoint,
} from "../api";
import { Faceplate } from "../components/Faceplate";
import { TrafficChart } from "../components/TrafficChart";

type Destination = "directory" | "telemetry" | "activity";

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
  const [summary, setSummary] = useState<DirectorySummary | null>(null);
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [ports, setPorts] = useState<NetworkInterface[]>([]);
  const [portId, setPortId] = useState("");
  const [points, setPoints] = useState<SamplePoint[]>([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    setNote("");
    const [summaryResult, deviceResult, eventResult] = await Promise.allSettled([
      api.summary(),
      api.devices(),
      api.events(6),
    ]);
    setSummary(summaryResult.status === "fulfilled" ? summaryResult.value : null);
    if (deviceResult.status === "fulfilled") {
      setDevices(deviceResult.value.items);
      setDeviceId((current) => current || deviceResult.value.items[0]?.id || "");
    }
    setEvents(eventResult.status === "fulfilled" ? eventResult.value.items : []);
    setBusy(false);
  }, []);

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
      .samples(portId)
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

  const selectedPort = ports.find((port) => port.id === portId) ?? null;
  const totalPorts = devices.reduce((sum, device) => sum + device.interface_count, 0);
  const peak = ports.reduce((highest, port) => Math.max(highest, port.latest?.in_mbps ?? 0), 0);
  const locked = summary?.locked_users ?? 0;
  const failing = devices.filter((device) => device.status === "error");

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Overview</h1>
          <p>Directory health and switch throughput for the pilot scope.</p>
        </div>
        <div className="view-actions">
          <button type="button" className="btn ghost" onClick={() => void load()} disabled={busy}>
            Refresh
          </button>
        </div>
      </div>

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
              <span className="chip">last 60 min</span>
            </div>
            <TrafficChart points={points} label={selectedPort?.name ?? "port"} />
          </section>
        </div>

        <div className="stack">
          <section className="panel" aria-labelledby="attention-title">
            <div className="panel-head">
              <h2 className="panel-title" id="attention-title">
                Needs attention
              </h2>
            </div>
            {locked === 0 && failing.length === 0 ? (
              <p className="empty">Nothing needs attention in the pilot scope.</p>
            ) : (
              <div className="attn">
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

      {note && (
        <p role="status" className="status">
          {note}
        </p>
      )}
    </>
  );
}
