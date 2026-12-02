import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type AssetLookupResult,
  type BackupRunView,
  type BackupScheduleView,
  type NetworkDevice,
  type ShiftHandoverDigest,
  type SwitchPortView,
} from "../api";
import { PageGuide } from "../components/PageGuide";

type Props = {
  sites: string[];
  canPoll: boolean;
  canConfigure: boolean;
  initialAssetTag?: string;
};

export function HospitalToolsView({ sites, canPoll, canConfigure, initialAssetTag }: Props) {
  const defaultSite = sites[0] ?? "lab-a";
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [selectedDevice, setSelectedDevice] = useState("");
  const [ports, setPorts] = useState<SwitchPortView[]>([]);
  const [portSearch, setPortSearch] = useState("");
  const [polling, setPolling] = useState(false);

  const [schedules, setSchedules] = useState<BackupScheduleView[]>([]);
  const [runs, setRuns] = useState<BackupRunView[]>([]);
  const [digest, setDigest] = useState<ShiftHandoverDigest | null>(null);
  const [schedName, setSchedName] = useState("Daily LAB_NAS Backup");
  const [schedPath, setSchedPath] = useState("\\\\192.0.2.15\\Backups\\AD-NMS");
  const [schedCron, setSchedCron] = useState("0 8 * * *");

  const [qrTag, setQrTag] = useState(initialAssetTag ?? "");
  const [assetResult, setAssetResult] = useState<AssetLookupResult | null>(null);
  const [notice, setNotice] = useState("");

  const loadAll = useCallback(async () => {
    const [devRes, portRes, schedRes, runRes, digestRes] = await Promise.allSettled([
      api.devices(),
      api.switchPorts(),
      api.backupSchedules(),
      api.backupRuns(),
      api.shiftHandoverDigest(defaultSite),
    ]);
    if (devRes.status === "fulfilled") {
      const items = devRes.value.items;
      setDevices(items);
      if (items.length > 0) {
        setSelectedDevice((prev) => prev || items[0].id);
      }
    }
    if (portRes.status === "fulfilled") setPorts(portRes.value);
    if (schedRes.status === "fulfilled") setSchedules(schedRes.value);
    if (runRes.status === "fulfilled") setRuns(runRes.value);
    if (digestRes.status === "fulfilled") setDigest(digestRes.value);
  }, [defaultSite]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const runAssetLookup = useCallback(async (tag: string) => {
    if (!tag.trim()) return;
    setNotice("");
    try {
      const res = await api.lookupAssetByTag(tag.trim());
      setAssetResult(res);
    } catch (error) {
      setAssetResult(null);
      setNotice(error instanceof ApiError ? error.message : "Asset not found");
    }
  }, []);

  useEffect(() => {
    if (initialAssetTag) {
      setQrTag(initialAssetTag);
      void runAssetLookup(initialAssetTag);
    }
  }, [initialAssetTag, runAssetLookup]);

  async function handlePollSwitch() {
    if (!selectedDevice) return;
    setPolling(true);
    setNotice("");
    try {
      const res = await api.pollSwitchPorts(selectedDevice);
      setNotice(
        `Polled ${res.device_name}: ${res.active_ports}/${res.ports_polled} ports UP, ${res.matched_endpoints} PC(s) matched.`,
      );
      setPorts(await api.switchPorts(selectedDevice));
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Switch port poll failed");
    } finally {
      setPolling(false);
    }
  }

  async function handlePortSearch(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    try {
      const rows = portSearch.trim()
        ? await api.locateSwitchPort(portSearch.trim())
        : await api.switchPorts(selectedDevice || undefined);
      setPorts(rows);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Port search failed");
    }
  }

  async function handleCreateSchedule(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    try {
      await api.createBackupSchedule({
        name: schedName.trim(),
        site: defaultSite,
        target_path: schedPath.trim(),
        schedule_cron: schedCron.trim(),
        include_db: true,
        include_switch_configs: true,
        send_digest: true,
      });
      setNotice("Scheduled backup created.");
      setSchedules(await api.backupSchedules());
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Failed to create schedule");
    }
  }

  async function handleRunSchedule(id: string) {
    setNotice("");
    try {
      const run = await api.runBackupSchedule(id);
      setNotice(`Backup run (${run.status}): ${run.summary}`);
      const [s, r, d] = await Promise.all([
        api.backupSchedules(),
        api.backupRuns(),
        api.shiftHandoverDigest(defaultSite),
      ]);
      setSchedules(s);
      setRuns(r);
      setDigest(d);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Backup run failed");
    }
  }

  async function copyDigest() {
    if (!digest) return;
    try {
      await navigator.clipboard.writeText(digest.markdown_summary);
      setNotice("Shift-handover digest copied to clipboard.");
    } catch {
      setNotice("Could not access clipboard.");
    }
  }

  return (
    <div className="stack">
      <PageGuide
        title="Switch Ports, NAS Backups & QR Scanner"
        summary="Locate which exact switch port any hospital PC is plugged into, automate daily NAS backups & shift-handover digests, and scan asset QR labels on mobile."
        steps={[
          {
            label: "QR Asset Quick-Lookup",
            detail: "Scan a printed asset sticker or enter an asset tag/hostname to see room, warranty, online IP, and switch port.",
          },
          {
            label: "Switch Port-to-MAC Table",
            detail: "Select a switch (e.g. Cisco 192.0.2.5), click Poll Ports, then search any PC name, IP, or MAC.",
          },
          {
            label: "Daily NAS Backups & Digest",
            detail: "Configure backups to LAB_NAS (192.0.2.15) and copy or send the morning shift-handover digest.",
          },
        ]}
      />

      {notice && (
        <p role="status" className="status">
          {notice}
        </p>
      )}

      {/* 1. Mobile QR / Barcode Asset Scanner & Quick-Lookup */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>QR / Barcode Asset Quick-Lookup</h2>
            <p className="muted">
              Scan a printed label with a phone or USB barcode scanner, or type an Asset Tag / Hostname.
            </p>
          </div>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runAssetLookup(qrTag);
          }}
          style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
        >
          <input
            value={qrTag}
            onChange={(e) => setQrTag(e.target.value)}
            placeholder="e.g. HOSP-ER-01 or LAB-PC-01"
            style={{ flex: 1, minWidth: 220 }}
          />
          <button type="submit" className="btn primary">
            Lookup Asset
          </button>
        </form>

        {assetResult && (
          <div
            style={{
              marginTop: 12,
              padding: 14,
              borderRadius: 8,
              border: "1px solid var(--border)",
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
              gap: 10,
            }}
          >
            <div>
              <span className="muted" style={{ fontSize: 11 }}>Asset & Hostname</span>
              <div><strong>{assetResult.asset_tag}</strong> · {assetResult.hostname}</div>
            </div>
            <div>
              <span className="muted" style={{ fontSize: 11 }}>Department & Room</span>
              <div>{assetResult.department} · {assetResult.room_location ?? "—"}</div>
            </div>
            <div>
              <span className="muted" style={{ fontSize: 11 }}>Live PC Status</span>
              <div>{assetResult.endpoint_status ?? "unlinked"} · {assetResult.endpoint_ip ?? "—"}</div>
            </div>
            <div>
              <span className="muted" style={{ fontSize: 11 }}>Switch Port Location</span>
              <div>
                {assetResult.switch_name
                  ? `${assetResult.switch_name} (${assetResult.switch_port}, VLAN ${assetResult.vlan_id ?? "—"})`
                  : "Not polled yet"}
              </div>
            </div>
            <div>
              <span className="muted" style={{ fontSize: 11 }}>Open IT Tickets</span>
              <div><strong>{assetResult.open_ticket_count}</strong></div>
            </div>
          </div>
        )}
      </section>

      {/* 2. Switch Port-to-MAC Explorer */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>SNMP Switch Port-to-MAC Explorer</h2>
            <p className="muted">
              See which switch port, VLAN, and bandwidth belongs to every connected hospital PC.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <select
              value={selectedDevice}
              onChange={(e) => setSelectedDevice(e.target.value)}
              aria-label="Select switch"
            >
              {devices.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.management_address})
                </option>
              ))}
            </select>
            {canPoll && (
              <button
                type="button"
                className="btn primary"
                disabled={polling || !selectedDevice}
                onClick={() => void handlePollSwitch()}
              >
                {polling ? "Polling..." : "Poll Switch Ports"}
              </button>
            )}
          </div>
        </div>

        <form onSubmit={(e) => void handlePortSearch(e)} style={{ display: "flex", gap: 8, marginBottom: 12 }}>
          <input
            value={portSearch}
            onChange={(e) => setPortSearch(e.target.value)}
            placeholder="Locate PC, IP, MAC, or VLAN (e.g. 192.0.2.42 or Gi0/4)..."
            style={{ flex: 1 }}
          />
          <button type="submit" className="btn">Locate Port</button>
        </form>

        <div style={{ overflowX: "auto" }}>
          <table className="table">
            <thead>
              <tr>
                <th>Switch</th>
                <th>Port</th>
                <th>Status</th>
                <th>VLAN</th>
                <th>Speed</th>
                <th>In / Out (kbps)</th>
                <th>Connected PC</th>
                <th>IP & MAC</th>
              </tr>
            </thead>
            <tbody>
              {ports.length === 0 ? (
                <tr>
                  <td colSpan={8} className="muted">
                    No switch ports polled yet. Select a switch and click Poll Switch Ports.
                  </td>
                </tr>
              ) : (
                ports.slice(0, 48).map((p) => (
                  <tr key={p.id}>
                    <td>{p.device_name}</td>
                    <td><strong>{p.port_name}</strong></td>
                    <td>
                      <span className={`chip ${p.oper_status === "up" ? "ok" : ""}`}>
                        {p.oper_status}
                      </span>
                    </td>
                    <td>{p.vlan_id ?? "—"}</td>
                    <td>{p.speed_mbps ? `${p.speed_mbps}M` : "—"}</td>
                    <td>
                      {p.in_kbps ?? 0} / {p.out_kbps ?? 0}
                    </td>
                    <td>{p.connected_hostname ?? "—"}</td>
                    <td style={{ fontSize: 12 }}>
                      {p.connected_ip ?? "—"} {p.connected_mac ? `· ${p.connected_mac}` : ""}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* 3. Automated Daily NAS Backups & Shift-Handover Digest */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
          gap: 16,
        }}
      >
        <section className="panel">
          <div className="panel-head">
            <h2>Automated NAS Backup Schedules</h2>
          </div>
          {canConfigure && (
            <form onSubmit={(e) => void handleCreateSchedule(e)} style={{ display: "grid", gap: 8, marginBottom: 14 }}>
              <input
                required
                value={schedName}
                onChange={(e) => setSchedName(e.target.value)}
                placeholder="Schedule name"
              />
              <input
                required
                value={schedPath}
                onChange={(e) => setSchedPath(e.target.value)}
                placeholder="\\192.0.2.15\Backups\AD-NMS"
              />
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  required
                  value={schedCron}
                  onChange={(e) => setSchedCron(e.target.value)}
                  placeholder="0 8 * * *"
                  style={{ width: 130 }}
                />
                <button type="submit" className="btn primary">Add Schedule</button>
              </div>
            </form>
          )}
          <div className="stack" style={{ gap: 8 }}>
            {schedules.map((s) => (
              <div
                key={s.id}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: 10,
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 8,
                }}
              >
                <div>
                  <strong>{s.name}</strong>{" "}
                  <span className="muted" style={{ fontSize: 12 }}>({s.schedule_cron})</span>
                  <div className="muted" style={{ fontSize: 12 }}>{s.target_path}</div>
                  {s.last_status && (
                    <div className="muted" style={{ fontSize: 11 }}>
                      Last: {s.last_status} — {s.last_message}
                    </div>
                  )}
                </div>
                {canConfigure && (
                  <button
                    type="button"
                    className="btn tiny"
                    onClick={() => void handleRunSchedule(s.id)}
                  >
                    Run Now
                  </button>
                )}
              </div>
            ))}
            {runs.length > 0 && (
              <div style={{ marginTop: 8 }}>
                <strong style={{ fontSize: 12 }}>Recent Runs</strong>
                {runs.slice(0, 5).map((r) => (
                  <div key={r.id} className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                    [{r.status}] {r.schedule_name} · {r.bytes_written} B — {r.summary}
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Daily Shift-Handover Digest</h2>
            <button type="button" className="btn tiny" onClick={() => void copyDigest()}>
              Copy Markdown
            </button>
          </div>
          {digest ? (
            <>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(2, 1fr)",
                  gap: 8,
                  marginBottom: 12,
                }}
              >
                <div className="metric-box">
                  <span className="muted" style={{ fontSize: 11 }}>Endpoints Online</span>
                  <strong>{digest.endpoints_online} / {digest.endpoints_total}</strong>
                </div>
                <div className="metric-box">
                  <span className="muted" style={{ fontSize: 11 }}>Open Tickets</span>
                  <strong>{digest.open_tickets} ({digest.critical_tickets} critical)</strong>
                </div>
                <div className="metric-box">
                  <span className="muted" style={{ fontSize: 11 }}>Expiring in 30d</span>
                  <strong>{digest.expiring_certs} certs · {digest.expiring_warranties} warranties</strong>
                </div>
                <div className="metric-box">
                  <span className="muted" style={{ fontSize: 11 }}>Latest Backup</span>
                  <strong>{digest.latest_backup_status}</strong>
                </div>
              </div>
              <pre
                style={{
                  whiteSpace: "pre-wrap",
                  fontSize: 12,
                  padding: 10,
                  borderRadius: 8,
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  margin: 0,
                }}
              >
                {digest.markdown_summary}
              </pre>
            </>
          ) : (
            <p className="muted">Loading shift-handover summary…</p>
          )}
        </section>
      </div>
    </div>
  );
}
