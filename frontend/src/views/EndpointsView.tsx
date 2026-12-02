import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type EndpointActionName,
  type EndpointActionView,
  type EndpointSummary,
  type EventLogView,
  type Inventory,
  type InventoryDrift,
  type LocalAdminView,
  type MaintenanceWindowView,
  type ProcessView,
  type ScheduledTaskView,
  type ServiceView,
  type SessionView,
  type StartupItemView,
} from "../api";
import { PageGuide } from "../components/PageGuide";
import { useUi } from "../i18n";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function when(value: string | null) {
  if (!value) {
    return "never";
  }
  return new Date(value).toLocaleString([], {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function age(value: string | null) {
  if (!value) {
    return "no snapshot";
  }
  const days = Math.floor((Date.now() - new Date(value).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  return `${days}d old`;
}

function inferDepartment(ep: EndpointSummary): string {
  const name = ep.hostname.toUpperCase();
  const os = (ep.os_name ?? "").toUpperCase();
  if (os.includes("DOMAIN CONTROLLER") || name.includes("DC") || name.includes("SERVER") || name.includes("DB") || name.includes("KASPERSKY") || name.includes("BIOTIME")) {
    return "Servers & DCs";
  }
  if (name.includes("PHARM")) return "Pharmacy";
  if (name.includes("RADIO") || name.includes("X-RAY") || name.includes("CT-") || name.includes("LAB") || name.includes("ENDISCOP")) return "Radiology & Lab";
  if (name.includes("FINANCE") || name.includes("ACCOUNT") || name.includes("MANAGE") || name.includes("MARKET")) return "Finance & Admin";
  if (name.includes("CONTRAC")) return "Contracts";
  if (name.includes("ER") || name.includes("CCU") || name.includes("OBS") || name.includes("MEDICAL") || name.includes("ADDMISSION") || name.includes("RECSPTION")) return "Clinical & Reception";
  if (name.includes("IT-") || name.includes("DESKTOP-2P4RQ80")) return "IT & Network";
  return "Workstations";
}

export function EndpointsView({
  canCollect,
  canManage,
  canControl = false,
  canPower = false,
  canBulk = false,
  canSyncAd = false,
  sites = [],
}: {
  canCollect: boolean;
  canManage: boolean;
  canControl?: boolean;
  canPower?: boolean;
  canBulk?: boolean;
  canSyncAd?: boolean;
  sites?: string[];
}) {
  const { t } = useUi();
  const [endpoints, setEndpoints] = useState<EndpointSummary[]>([]);
  const [ready, setReady] = useState(false);
  const [wolReady, setWolReady] = useState(false);
  const [selected, setSelected] = useState("");
  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [drift, setDrift] = useState<InventoryDrift | null>(null);
  const [actions, setActions] = useState<EndpointActionView[]>([]);
  const [sessions, setSessions] = useState<SessionView[] | null>(null);
  const [services, setServices] = useState<ServiceView[] | null>(null);
  const [processes, setProcesses] = useState<ProcessView[] | null>(null);
  const [eventLogs, setEventLogs] = useState<EventLogView[] | null>(null);
  const [localAdmins, setLocalAdmins] = useState<LocalAdminView[] | null>(null);
  const [scheduledTasks, setScheduledTasks] = useState<ScheduledTaskView[] | null>(null);
  const [startupItems, setStartupItems] = useState<StartupItemView[] | null>(null);
  const [schedules, setSchedules] = useState<MaintenanceWindowView[]>([]);
  const [controlTab, setControlTab] = useState<"triage" | "apps" | "security" | "power">("triage");
  const [searchTerm, setSearchTerm] = useState("");
  const [deptFilter, setDeptFilter] = useState("all");
  const [stateFilter, setStateFilter] = useState<"all" | "online" | "offline" | "winrm">("all");
  const [locateQuery, setLocateQuery] = useState("");
  const [locateMatches, setLocateMatches] = useState<EndpointSummary[] | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [enrolling, setEnrolling] = useState(false);
  const [form, setForm] = useState({ hostname: "", site: "", ip_address: "", mac_address: "" });
  const [confirmId, setConfirmId] = useState("");
  const [toolPanel, setToolPanel] = useState<
    | ""
    | "message"
    | "printer"
    | "rename"
    | "bulk_message"
    | "software"
    | "local_admin"
    | "schedule"
    | "push_file"
  >("");
  const [pushFileForm, setPushFileForm] = useState({ filename: "", content: "" });
  const [msgText, setMsgText] = useState("");
  const [printerUnc, setPrinterUnc] = useState("");
  const [renameValue, setRenameValue] = useState("");
  const [packageId, setPackageId] = useState("");
  const [packageMode, setPackageMode] = useState<"software_install" | "software_uninstall">(
    "software_install",
  );
  const [adminAccount, setAdminAccount] = useState("");
  const [schedForm, setSchedForm] = useState({
    name: "",
    action: "gpupdate" as EndpointActionName,
    warning_message: "",
    scheduled_for: "",
  });

  const loadEndpoints = useCallback(async () => {
    const body = await api.endpoints();
    setEndpoints(body.items);
    setReady(body.collector_ready);
    setWolReady(Boolean(body.wol_ready));
    setSelected((current) => current || body.items[0]?.id || "");
    return body.items;
  }, []);

  const loadActions = useCallback(async (endpointId: string) => {
    if (!endpointId) {
      setActions([]);
      return;
    }
    try {
      setActions(await api.endpointActions(endpointId));
    } catch {
      setActions([]);
    }
  }, []);

  useEffect(() => {
    void loadEndpoints().catch((error) => setStatus(describe(error)));
  }, [loadEndpoints]);

  useEffect(() => {
    if (!selected) {
      setInventory(null);
      return;
    }
    let cancelled = false;
    setStatus("");
    api
      .inventory(selected)
      .then((body) => {
        if (!cancelled) {
          setInventory(body);
        }
      })
      .catch((error) => {
        if (cancelled) {
          return;
        }
        setInventory(null);
        if (!(error instanceof ApiError && error.status === 404)) {
          setStatus(describe(error));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  useEffect(() => {
    if (!selected) {
      setDrift(null);
      return;
    }
    let cancelled = false;
    api
      .drift(selected)
      .then((body) => {
        if (!cancelled) {
          setDrift(body);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDrift(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  useEffect(() => {
    setSessions(null);
    setServices(null);
    setProcesses(null);
    setEventLogs(null);
    setLocalAdmins(null);
    if (!selected || !canControl) {
      setActions([]);
      return;
    }
    void loadActions(selected);
  }, [selected, canControl, loadActions]);

  useEffect(() => {
    if (!canBulk) return;
    api
      .maintenanceWindows()
      .then(setSchedules)
      .catch(() => setSchedules([]));
  }, [canBulk]);

  async function syncFromAd() {
    const targetSite = sites[0] ?? endpoints[0]?.site ?? "lab-a";
    setBusy(true);
    setStatus("");
    try {
      const result = await api.syncEndpointsFromAd(targetSite);
      setStatus(
        `AD sync for ${result.site}: ${result.created} added, ${result.existing} already enrolled (${result.total_computers} AD computers).`,
      );
      await loadEndpoints();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function runAction(action: EndpointActionName, parameters: Record<string, unknown> = {}) {
    if (!selected) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const result = await api.runEndpointAction(selected, action, parameters);
      setStatus(`${action}: ${result.output ?? result.outcome}`);
      setToolPanel("");
      setMsgText("");
      setPrinterUnc("");
      setRenameValue("");
      await Promise.all([loadEndpoints(), loadActions(selected)]);
    } catch (error) {
      setStatus(describe(error));
      await loadActions(selected);
    } finally {
      setBusy(false);
    }
  }

  async function runBulk(action: EndpointActionName, parameters: Record<string, unknown> = {}) {
    if (checkedIds.length === 0) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const res = await api.runBulkEndpointAction(checkedIds, action, parameters);
      setStatus(`Bulk ${res.action}: ${res.succeeded} succeeded, ${res.failed} failed.`);
      setToolPanel("");
      setMsgText("");
      await loadEndpoints();
      if (selected) {
        await loadActions(selected);
      }
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function loadLiveSessions() {
    if (!selected) return;
    setBusy(true);
    setStatus("");
    try {
      setSessions(await api.endpointSessions(selected));
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function loadLiveServices() {
    if (!selected) return;
    setBusy(true);
    setStatus("");
    try {
      setServices(await api.endpointServices(selected));
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  function toggleChecked(id: string) {
    setCheckedIds((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );
  }

  async function collect() {
    if (!selected) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      await api.collectInventory(selected);
      setStatus("Collection queued. The snapshot appears when the worker finishes.");
      await loadEndpoints();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function enrollEndpoint(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const created = await api.createEndpoint(form.hostname.trim(), form.site.trim());
      if (form.ip_address.trim() || form.mac_address.trim()) {
        await api.updateEndpoint(created.id, {
          ip_address: form.ip_address.trim() || null,
          mac_address: form.mac_address.trim() || null,
        });
      }
      setStatus(`Enrolled ${created.hostname} in ${created.site}.`);
      setEnrolling(false);
      setForm({ hostname: "", site: "", ip_address: "", mac_address: "" });
      await loadEndpoints();
      setSelected(created.id);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function removeEndpoint(id: string) {
    setBusy(true);
    try {
      await api.deleteEndpoint(id);
      setStatus("Endpoint removed with its snapshots.");
      setConfirmId("");
      if (selected === id) {
        setSelected("");
        setInventory(null);
      }
      await loadEndpoints();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const endpoint = endpoints.find((item) => item.id === selected) ?? null;
  const departments = Array.from(new Set(endpoints.map(inferDepartment))).sort();
  const filteredEndpoints = endpoints.filter((item) => {
    if (deptFilter !== "all" && inferDepartment(item) !== deptFilter) return false;
    if (stateFilter === "online" && item.online !== true) return false;
    if (stateFilter === "offline" && item.online === true) return false;
    if (stateFilter === "winrm" && !(item.os_name ?? "").toLowerCase().includes("winrm") && !(item.os_name ?? "").toLowerCase().includes("domain controller")) return false;
    const q = searchTerm.trim().toLowerCase();
    if (!q) return true;
    return (
      item.hostname.toLowerCase().includes(q) ||
      (item.ip_address ?? "").toLowerCase().includes(q) ||
      (item.mac_address ?? "").toLowerCase().includes(q) ||
      (item.logged_in_user ?? "").toLowerCase().includes(q)
    );
  });
  const collected = endpoints.filter((item) => item.snapshot_at).length;
  const stale = endpoints.filter(
    (item) =>
      !item.snapshot_at || Date.now() - new Date(item.snapshot_at).getTime() > 7 * 86_400_000,
  ).length;
  const failed = endpoints.filter((item) => item.status === "error").length;

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Endpoints</h1>
          <p>
            Software snapshots collected over WinRM. A failed or stale collection keeps the last
            known list.
          </p>
        </div>
        <div className="view-actions">
          {canControl && (
            <button
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setStatus("");
                try {
                  const res = await api.sweepFleetHealth();
                  setStatus(
                    `Health sweep: ${res.online} online, ${res.offline} offline (${res.probed} probed).`,
                  );
                  await loadEndpoints();
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
            >
              Sweep health
            </button>
          )}
          {canSyncAd && (
            <button
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={() => void syncFromAd()}
            >
              Sync from AD
            </button>
          )}
          {canManage && (
            <button
              type="button"
              className="btn ghost"
              onClick={() => setEnrolling((current) => !current)}
            >
              {enrolling ? "Close" : "Add endpoint"}
            </button>
          )}
          {canCollect && (
            <button
              type="button"
              className="btn"
              disabled={busy || !selected || !ready}
              title={ready ? undefined : "WinRM is not configured"}
              onClick={() => void collect()}
            >
              Collect now
            </button>
          )}
        </div>
      </div>

      <PageGuide
        title="Endpoints"
        summary="Control every Windows PC on your local network: live triage, app deployment, security policies, power, and scheduled maintenance."
        steps={[
          { label: "1. Sync or enroll PCs", detail: "Click Sync from AD to import domain computers automatically, or Add endpoint manually with IP/MAC." },
          { label: "2. Select a PC", detail: "Click any hostname to view its installed software, drift history, and open the categorized Remote Control panel below." },
          { label: "3. Bulk fleet actions", detail: "Check multiple PCs in the table to run Probe, GPUpdate, Broadcast, Restart, or Wake-on-LAN across all of them at once." },
          { label: "4. Schedule maintenance", detail: "Use Scheduled maintenance windows at the bottom to queue after-hours updates or restarts with user warnings." },
        ]}
      />

      <dl className="kpis">
        <div className="kpi">
          <dt>Enrolled</dt>
          <dd>
            {endpoints.length}
            <span className="unit">hosts</span>
          </dd>
        </div>
        <div className="kpi">
          <dt>With a snapshot</dt>
          <dd>
            {collected}
            <span className="unit">collected</span>
          </dd>
        </div>
        <div className={`kpi${stale > 0 ? " alert" : ""}`}>
          <dt>Stale beyond 7 days</dt>
          <dd>
            {stale}
            <span className="unit">{stale === 1 ? "host" : "hosts"}</span>
          </dd>
        </div>
        <div className={`kpi${failed > 0 ? " alert" : ""}`}>
          <dt>Failed last attempt</dt>
          <dd>
            {failed}
            <span className="unit">errors</span>
          </dd>
        </div>
      </dl>

      {!ready && (
        <section className="panel" aria-labelledby="winrm-title" style={{ marginBottom: 18 }}>
          <div className="panel-head">
            <h2 className="panel-title" id="winrm-title">
              Collection is not configured
            </h2>
            <span className="chip crit">disabled</span>
            <span className="spacer" />
            <span className="node-kind">read-only until WinRM is enabled</span>
          </div>
          <ul className="rows">
            <li>
              <span className="row-main">
                <strong>1. Give the collector an identity</strong>
                <small>
                  Set ADNMS_WINRM_USER and ADNMS_WINRM_PASSWORD to an account with remote
                  management rights, then restart the API.
                </small>
              </span>
            </li>
            <li>
              <span className="row-main">
                <strong>2. Prove the transport</strong>
                <small>
                  Run scripts/verify_winrm.py --host &lt;host&gt;. It uses the same payload as the
                  worker and modifies nothing.
                </small>
              </span>
            </li>
            <li>
              <span className="row-main">
                <strong>3. Collect once</strong>
                <small>
                  Collect now runs a single read-only registry query. The second snapshot is what
                  makes drift visible.
                </small>
              </span>
            </li>
          </ul>
          <p className="node-kind" style={{ padding: "0 16px 14px" }}>
            The full procedure, expected output, and rollback live in
            docs/runbooks/winrm-enablement.md.
          </p>
        </section>
      )}

      {enrolling && (
        <form
          className="form-panel"
          aria-label="Enroll an endpoint"
          onSubmit={(event) => void enrollEndpoint(event)}
          style={{ marginBottom: 18 }}
        >
          <h3>Enroll an endpoint</h3>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <label className="field">
              Hostname
              <input
                required
                placeholder="LAB-CLIENT-01"
                value={form.hostname}
                onChange={(event) => setForm({ ...form, hostname: event.target.value })}
              />
            </label>
            <label className="field">
              Site
              <input
                required
                placeholder="lab-a"
                value={form.site}
                onChange={(event) => setForm({ ...form, site: event.target.value })}
              />
            </label>
            <label className="field">
              IP address (optional)
              <input
                placeholder="192.168.10.21"
                value={form.ip_address}
                onChange={(event) => setForm({ ...form, ip_address: event.target.value })}
              />
            </label>
            <label className="field">
              MAC address for Wake-on-LAN (optional)
              <input
                placeholder="AA:BB:CC:DD:EE:01"
                value={form.mac_address}
                onChange={(event) => setForm({ ...form, mac_address: event.target.value })}
              />
            </label>
          </div>
          <p className="form-note">
            Enrollment only registers the host; collection still needs WinRM credentials.
          </p>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy}>
              Enroll
            </button>
            <button type="button" className="btn ghost" onClick={() => setEnrolling(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {endpoints.length === 0 ? (
        <section className="panel">
          <p className="empty">
            No endpoints are enrolled for your sites. Add one with{" "}
            <code>scripts/enroll_endpoint.py</code>.
          </p>
        </section>
      ) : (
        <div className="grid">
          <section className="panel" aria-labelledby="endpoint-list-title">
            <div className="panel-head">
              <h2 className="panel-title" id="endpoint-list-title">
                Enrolled endpoints
              </h2>
              <span className="chip">
                {filteredEndpoints.length}
                {filteredEndpoints.length !== endpoints.length ? ` / ${endpoints.length}` : ""}
              </span>
              <span className="spacer" />
              <span className="node-kind">
                {ready ? "collector ready" : "collector disabled"}
              </span>
            </div>
            <div
              className="panel-body"
              style={{
                display: "flex",
                flexWrap: "wrap",
                gap: 8,
                alignItems: "center",
                borderBottom: "1px solid var(--rule-soft)",
              }}
            >
              <input
                type="search"
                aria-label="Filter endpoints"
                placeholder="Search hostname, IP, MAC, or user…"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                style={{ flex: "1 1 180px" }}
              />
              <select
                aria-label="Filter by department"
                value={deptFilter}
                onChange={(e) => setDeptFilter(e.target.value)}
              >
                <option value="all">All departments</option>
                {departments.map((dept) => (
                  <option key={dept} value={dept}>
                    {dept}
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter by status"
                value={stateFilter}
                onChange={(e) =>
                  setStateFilter(e.target.value as "all" | "online" | "offline" | "winrm")
                }
              >
                <option value="all">All states</option>
                <option value="online">Online</option>
                <option value="offline">Offline</option>
                <option value="winrm">WinRM Ready</option>
              </select>
              {canBulk && filteredEndpoints.length > 0 && (
                <button
                  type="button"
                  className="btn ghost tiny"
                  onClick={() => setCheckedIds(filteredEndpoints.map((ep) => ep.id))}
                >
                  Select filtered ({filteredEndpoints.length})
                </button>
              )}
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!locateQuery.trim()) {
                    setLocateMatches(null);
                    return;
                  }
                  setBusy(true);
                  try {
                    const hits = await api.locateUser(locateQuery.trim());
                    setLocateMatches(hits);
                    if (hits.length === 1) {
                      setSelected(hits[0].id);
                    }
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
                style={{ display: "flex", gap: 6, alignItems: "center" }}
              >
                <input
                  type="search"
                  aria-label="Locate signed-in user"
                  placeholder="Locate user on PC…"
                  value={locateQuery}
                  onChange={(e) => {
                    setLocateQuery(e.target.value);
                    if (!e.target.value.trim()) setLocateMatches(null);
                  }}
                  style={{ width: 150 }}
                />
                <button type="submit" className="btn ghost tiny" disabled={busy}>
                  Locate
                </button>
              </form>
            </div>
            {locateMatches !== null && (
              <div
                className="panel-body"
                style={{ borderBottom: "1px solid var(--rule-soft)", fontSize: 12 }}
              >
                {locateMatches.length === 0 ? (
                  <span className="node-kind">No PC currently reports "{locateQuery}" signed in.</span>
                ) : (
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                    <span className="chip ok">Found on {locateMatches.length} PC(s)</span>
                    {locateMatches.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        className="btn ghost tiny"
                        onClick={() => setSelected(m.id)}
                      >
                        {m.hostname} ({m.logged_in_user})
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            {canBulk && checkedIds.length > 0 && (
              <div
                className="panel-body"
                aria-label="Bulk fleet controls"
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  gap: 8,
                  alignItems: "center",
                  borderBottom: "1px solid var(--rule-soft)",
                }}
              >
                <span className="chip">{checkedIds.length} selected</span>
                <button
                  type="button"
                  className="btn ghost tiny"
                  disabled={busy}
                  onClick={() => void runBulk("probe")}
                >
                  Probe
                </button>
                <button
                  type="button"
                  className="btn ghost tiny"
                  disabled={busy || !ready}
                  onClick={() => void runBulk("gpupdate")}
                >
                  GPUpdate
                </button>
                <button
                  type="button"
                  className="btn ghost tiny"
                  disabled={busy || !ready}
                  onClick={() => setToolPanel("bulk_message")}
                >
                  Broadcast message
                </button>
                {canPower && (
                  <>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      disabled={busy || !ready}
                      onClick={() => void runBulk("restart")}
                    >
                      Restart
                    </button>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      disabled={busy || !ready}
                      onClick={() => void runBulk("shutdown")}
                    >
                      Shutdown
                    </button>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      disabled={busy || !wolReady}
                      onClick={() => void runBulk("wol")}
                    >
                      Wake-on-LAN
                    </button>
                  </>
                )}
                <button
                  type="button"
                  className="btn ghost tiny"
                  onClick={() => setCheckedIds([])}
                >
                  Clear
                </button>
              </div>
            )}
            {toolPanel === "bulk_message" && (
              <form
                className="form-panel"
                style={{ margin: 12 }}
                onSubmit={(event) => {
                  event.preventDefault();
                  void runBulk("message", { message: msgText });
                }}
              >
                <label className="field">
                  Broadcast message to {checkedIds.length} PC(s)
                  <input
                    required
                    maxLength={240}
                    placeholder="System maintenance begins in 5 minutes."
                    value={msgText}
                    onChange={(event) => setMsgText(event.target.value)}
                  />
                </label>
                <div className="form-actions">
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Send to selected
                  </button>
                  <button
                    type="button"
                    className="btn ghost tiny"
                    onClick={() => setToolPanel("")}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}
            <div className="table-wrap">
              <table className="grid-table">
                <thead>
                  <tr>
                    {canBulk && <th scope="col" aria-label="Select" />}
                    <th scope="col">Host</th>
                    <th scope="col">Site</th>
                    <th scope="col">OS</th>
                    <th scope="col">Snapshot</th>
                    <th scope="col" className="num right">
                      Apps
                    </th>
                    <th scope="col" />

                  </tr>
                </thead>
                <tbody>
                  {filteredEndpoints.map((item) => (
                    <tr key={item.id} className={item.id === selected ? "is-selected" : undefined}>
                      {canBulk && (
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`Select ${item.hostname}`}
                            checked={checkedIds.includes(item.id)}
                            onChange={() => toggleChecked(item.id)}
                          />
                        </td>
                      )}
                      <td>
                        <button
                          type="button"
                          className="linkish"
                          aria-pressed={item.id === selected}
                          onClick={() => setSelected(item.id)}
                        >
                          {item.hostname}
                        </button>
                        {(item.online !== null && item.online !== undefined) || item.logged_in_user ? (
                          <div className="node-kind" style={{ marginTop: 2 }}>
                            {item.online === true ? (
                              <span className="chip ok">online</span>
                            ) : item.online === false ? (
                              <span className="chip crit">offline</span>
                            ) : null}{" "}
                            {item.logged_in_user ? item.logged_in_user : ""}
                          </div>
                        ) : null}
                      </td>
                      <td className="num">{item.site}</td>
                      <td>{item.os_name ?? "unknown"}</td>
                      <td>
                        <span className={item.status === "ok" ? "chip ok" : item.status === "error" ? "chip crit" : "chip"}>
                          {item.snapshot_status ?? item.status}
                        </span>
                        <span className="node-kind" style={{ marginLeft: 8 }}>
                          {age(item.snapshot_at)}
                        </span>
                      </td>
                      <td className="num right">{item.item_count}</td>
                      <td>
                        {canManage && (
                          <span style={{ display: "flex", gap: 6 }}>
                            {confirmId === item.id ? (
                              <>
                                <button
                                  type="button"
                                  className="btn ghost tiny"
                                  disabled={busy}
                                  onClick={() => void removeEndpoint(item.id)}
                                >
                                  Confirm
                                </button>
                                <button
                                  type="button"
                                  className="btn ghost tiny"
                                  onClick={() => setConfirmId("")}
                                >
                                  Keep
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                className="btn ghost tiny"
                                aria-label={`Remove ${item.hostname}`}
                                onClick={() => setConfirmId(item.id)}
                              >
                                Remove
                              </button>
                            )}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="inventory-title">
            <div className="panel-head">
              <h2 className="panel-title" id="inventory-title">
                {endpoint ? `Software — ${endpoint.hostname}` : "Software"}
              </h2>
              {inventory && <span className="chip">{inventory.item_count} apps</span>}
              <span className="spacer" />
              {inventory && endpoint && (
                <a
                  className="btn ghost tiny"
                  href={`/api/v1/endpoints/${encodeURIComponent(endpoint.id)}/inventory.csv`}
                >
                  Export CSV
                </a>
              )}
            </div>
            {!inventory ? (
              <p className="empty">
                No inventory snapshot yet. {endpoint?.last_error ? `Last error: ${endpoint.last_error}.` : "Collect one to populate this list."}
              </p>
            ) : (
              <>
                <div className="panel-body" style={{ borderBottom: "1px solid var(--rule-soft)" }}>
                  <p className="node-kind">
                    {inventory.os_name ?? "unknown OS"} {inventory.os_version ?? ""} · collected{" "}
                    {when(inventory.collected_at)}
                  </p>
                </div>
                <ul className="rows" style={{ maxHeight: 420, overflowY: "auto" }}>
                  {inventory.items.map((item) => (
                    <li key={`${item.name}-${item.version}-${item.registry_view}`}>
                      <span className="row-main">
                        <strong>{item.name}</strong>
                        <small>
                          {item.version ?? "no version"}
                          {item.publisher ? ` · ${item.publisher}` : ""}
                        </small>
                      </span>
                      <span className="row-end">
                        <span className="chip">{item.registry_view}-bit</span>
                      </span>
                    </li>
                  ))}
                </ul>
                {drift && (
                  <div className="drift-group">
                    <h3>Changes since the previous snapshot</h3>
                    {drift.baseline_at === null ? (
                      <p className="node-kind">
                        No baseline yet. One more collection gives you a comparison.
                      </p>
                    ) : (
                      <>
                        <p className="node-kind" style={{ marginTop: 0 }}>
                          Compared with {when(drift.baseline_at)} · {drift.unchanged} unchanged
                        </p>
                        {drift.added.length === 0 &&
                        drift.removed.length === 0 &&
                        drift.upgraded.length === 0 ? (
                          <p className="node-kind">No software changes.</p>
                        ) : (
                          <>
                            {drift.added.length > 0 && (
                              <ul className="drift-list" aria-label="Added software">
                                {drift.added.map((item) => (
                                  <li key={`added-${item.name}-${item.version}`}>
                                    <span className="chip ok">added</span>
                                    {item.name}
                                    <em>{item.version ?? "no version"}</em>
                                  </li>
                                ))}
                              </ul>
                            )}
                            {drift.removed.length > 0 && (
                              <ul className="drift-list" aria-label="Removed software">
                                {drift.removed.map((item) => (
                                  <li key={`removed-${item.name}-${item.version}`}>
                                    <span className="chip crit">removed</span>
                                    {item.name}
                                    <em>{item.version ?? "no version"}</em>
                                  </li>
                                ))}
                              </ul>
                            )}
                            {drift.upgraded.length > 0 && (
                              <ul className="drift-list" aria-label="Upgraded software">
                                {drift.upgraded.map((item) => (
                                  <li key={`upgraded-${item.name}`}>
                                    <span className="chip warn">upgraded</span>
                                    {item.name}
                                    <em>
                                      {item.from_version ?? "?"} → {item.to_version ?? "?"}
                                    </em>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </>
                        )}
                      </>
                    )}
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {endpoint && canControl && (
        <section
          className="panel"
          aria-labelledby="pc-control-title"
          style={{ marginTop: 18 }}
        >
          <div className="panel-head">
            <h2 className="panel-title" id="pc-control-title">
              Remote control — {endpoint.hostname}
            </h2>
            {endpoint.ip_address && <span className="chip">{endpoint.ip_address}</span>}
            {endpoint.mac_address && <span className="chip">{endpoint.mac_address}</span>}
            <span className="chip">{inferDepartment(endpoint)}</span>
            <span className="spacer" />
            <a
              className="btn ghost tiny"
              href={`/api/v1/endpoints/${encodeURIComponent(endpoint.id)}/rdp`}
            >
              Launch RDP (.rdp)
            </a>
            <span className="node-kind">
              {endpoint.logged_in_user ? `Signed in: ${endpoint.logged_in_user}` : "No active user recorded"}
            </span>
          </div>
          <div className="panel-body">
            <div className="control-tabs" role="tablist" aria-label="PC control categories">
              <button
                type="button"
                role="tab"
                className="control-tab"
                aria-selected={controlTab === "triage"}
                onClick={() => setControlTab("triage")}
              >
                {t("tab.triage")}
              </button>
              <button
                type="button"
                role="tab"
                className="control-tab"
                aria-selected={controlTab === "apps"}
                onClick={() => setControlTab("apps")}
              >
                {t("tab.apps")}
              </button>
              <button
                type="button"
                role="tab"
                className="control-tab"
                aria-selected={controlTab === "security"}
                onClick={() => setControlTab("security")}
              >
                {t("tab.security")}
              </button>
              <button
                type="button"
                role="tab"
                className="control-tab"
                aria-selected={controlTab === "power"}
                onClick={() => setControlTab("power")}
              >
                {t("tab.power")}
              </button>
            </div>

            {controlTab === "triage" && (
              <div className="control-grid">
                <button
                  type="button"
                  className="control-btn"
                  aria-label="Probe now"
                  disabled={busy}
                  onClick={() => void runAction("probe")}
                >
                  <strong>Probe now</strong>
                  <small>Check online status, active user, CPU, RAM & IP/MAC</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void loadLiveSessions()}
                >
                  <strong>Live sessions</strong>
                  <small>List active interactive & RDP users with per-session logoff</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      setProcesses(await api.endpointProcesses(endpoint.id));
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <strong>Processes</strong>
                  <small>Inspect top memory/CPU processes and kill hung PIDs</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void loadLiveServices()}
                >
                  <strong>Services</strong>
                  <small>View Windows services and restart Print Spooler, etc.</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      setEventLogs(await api.endpointEventLogs(endpoint.id, "System", 20));
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <strong>Event logs</strong>
                  <small>Pull latest 20 System error/warning events</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const hw = await api.endpointHardware(endpoint.id);
                      setStatus(
                        `Hardware: ${hw.manufacturer ?? ""} ${hw.model ?? ""} · SN ${hw.serial_number ?? "?"} · ${hw.ram_gb ?? "?"} GB RAM · ${hw.disks.length} disk(s)`,
                      );
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <strong>Hardware & SMART</strong>
                  <small>Read BIOS serial, model, RAM, and SSD/HDD SMART health</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      setScheduledTasks(await api.endpointScheduledTasks(endpoint.id));
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <strong>Scheduled tasks</strong>
                  <small>Inspect Windows Scheduled Tasks, run or disable them</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      setStartupItems(await api.endpointStartupItems(endpoint.id));
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <strong>Startup apps</strong>
                  <small>Audit HKLM/HKCU Run entries and disable unwanted apps</small>
                </button>
              </div>
            )}

            {controlTab === "apps" && (
              <div className="control-grid">
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("gpupdate")}
                >
                  <strong>GPUpdate /force</strong>
                  <small>Force immediate Group Policy refresh on this PC</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("klist_purge")}
                >
                  <strong>Purge Kerberos</strong>
                  <small>Refresh Kerberos tickets so new AD groups apply now</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => setToolPanel((p) => (p === "software" ? "" : "software"))}
                >
                  <strong>Deploy / Remove app</strong>
                  <small>Silently install or uninstall software via winget ID</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("windows_update", { install: true })}
                >
                  <strong>Windows Update</strong>
                  <small>Check missing patches, pending reboot, and trigger scan</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("disk_cleanup")}
                >
                  <strong>Disk cleanup</strong>
                  <small>Purge Windows Temp and Update download cache</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("network_repair", { mode: "flush_dns" })}
                >
                  <strong>Flush DNS</strong>
                  <small>Run ipconfig /flushdns to clear stale DNS cache</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("network_repair", { mode: "renew_dhcp" })}
                >
                  <strong>Renew DHCP</strong>
                  <small>Run ipconfig /renew to refresh LAN IP lease</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => setToolPanel((p) => (p === "printer" ? "" : "printer"))}
                >
                  <strong>Map printer</strong>
                  <small>Connect PC to a centralized print server UNC queue</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => setToolPanel((p) => (p === "message" ? "" : "message"))}
                >
                  <strong>Send message</strong>
                  <small>Pop up a maintenance notice to logged-in users</small>
                </button>
                {canPower && (
                  <button
                    type="button"
                    className="control-btn"
                    disabled={busy || !ready}
                    onClick={() => setToolPanel((p) => (p === "push_file" ? "" : "push_file"))}
                  >
                    <strong>Push staged file</strong>
                    <small>Deliver a config/script to C:\IT-Stage (max 256 KB)</small>
                  </button>
                )}
              </div>
            )}

            {controlTab === "security" && (
              <div className="control-grid">
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("defender_status")}
                >
                  <strong>Defender status</strong>
                  <small>Check real-time protection and AV signature age</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("defender_scan", { scan_type: "QuickScan" })}
                >
                  <strong>Defender quick scan</strong>
                  <small>Update signatures and trigger Windows Defender scan</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("bitlocker_status")}
                >
                  <strong>BitLocker status</strong>
                  <small>Check drive encryption percentage and protection state</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      setLocalAdmins(await api.endpointLocalAdmins(endpoint.id));
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <strong>Local admins</strong>
                  <small>Audit local Administrators group and add/remove accounts</small>
                </button>
                {canPower && (
                  <>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => void runAction("usb_storage", { enabled: false })}
                    >
                      <strong>Block USB storage</strong>
                      <small>Disable USB mass storage drives via USBSTOR policy</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => void runAction("usb_storage", { enabled: true })}
                    >
                      <strong>Allow USB storage</strong>
                      <small>Re-enable USB mass storage on this workstation</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => void runAction("usb_whitelist_apply")}
                    >
                      <strong>Apply USB whitelist</strong>
                      <small>Allow only approved USB hardware IDs from Security tab</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => void runAction("toggle_rdp", { enabled: true })}
                    >
                      <strong>Enable RDP</strong>
                      <small>Allow Remote Desktop connections to this PC</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => void runAction("toggle_rdp", { enabled: false })}
                    >
                      <strong>Disable RDP</strong>
                      <small>Block Remote Desktop connections to this PC</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn is-danger"
                      disabled={busy || !ready}
                      onClick={() =>
                        void runAction(endpoint.quarantined ? "unquarantine" : "quarantine")
                      }
                    >
                      <strong>{endpoint.quarantined ? "Lift quarantine" : "Quarantine PC"}</strong>
                      <small>
                        {endpoint.quarantined
                          ? "Restore firewall rules and re-enable AD computer"
                          : "Disable AD account, force logoff & isolate outbound traffic"}
                      </small>
                    </button>
                  </>
                )}
              </div>
            )}

            {controlTab === "power" && (
              <div className="control-grid">
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("lock_screen")}
                >
                  <strong>Lock screen</strong>
                  <small>Immediately lock the workstation console screen</small>
                </button>
                <button
                  type="button"
                  className="control-btn"
                  disabled={busy || !ready}
                  onClick={() => void runAction("power_plan", { mode: "prevent_sleep" })}
                >
                  <strong>Prevent sleep</strong>
                  <small>Disable AC standby timeout for always-on kiosks/PCs</small>
                </button>
                {canPower && (
                  <>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => void runAction("logoff")}
                    >
                      <strong>Force logoff</strong>
                      <small>Sign out all active interactive/RDP user sessions</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn is-danger"
                      disabled={busy || !ready}
                      onClick={() => void runAction("restart")}
                    >
                      <strong>Restart PC</strong>
                      <small>Schedule a remote reboot with user countdown warning</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn is-danger"
                      disabled={busy || !ready}
                      onClick={() => void runAction("shutdown")}
                    >
                      <strong>Shutdown PC</strong>
                      <small>Schedule a remote power-off with countdown warning</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !wolReady || !endpoint.mac_address}
                      title={
                        !wolReady
                          ? "Wake-on-LAN is not configured"
                          : !endpoint.mac_address
                            ? "Record a MAC address first"
                            : undefined
                      }
                      onClick={() => void runAction("wol")}
                    >
                      <strong>Wake-on-LAN</strong>
                      <small>Send magic packet to wake a powered-off PC</small>
                    </button>
                    <button
                      type="button"
                      className="control-btn"
                      disabled={busy || !ready}
                      onClick={() => setToolPanel((p) => (p === "rename" ? "" : "rename"))}
                    >
                      <strong>Rename PC</strong>
                      <small>Safely rename domain-joined computer (NetBIOS 1-15)</small>
                    </button>
                  </>
                )}
              </div>
            )}

            {toolPanel === "push_file" && (
              <form
                className="form-panel"
                style={{ marginBottom: 12 }}
                onSubmit={(event) => {
                  event.preventDefault();
                  const b64 = btoa(unescape(encodeURIComponent(pushFileForm.content)));
                  void runAction("push_file", {
                    filename: pushFileForm.filename,
                    content_b64: b64,
                  });
                  setPushFileForm({ filename: "", content: "" });
                }}
              >
                <label className="field">
                  Filename (saved to C:\IT-Stage\)
                  <input
                    required
                    placeholder="vpn-profile.conf"
                    value={pushFileForm.filename}
                    onChange={(e) => setPushFileForm({ ...pushFileForm, filename: e.target.value })}
                  />
                </label>
                <label className="field">
                  File contents
                  <textarea
                    required
                    rows={3}
                    value={pushFileForm.content}
                    onChange={(e) => setPushFileForm({ ...pushFileForm, content: e.target.value })}
                    style={{ width: "100%", fontFamily: "monospace" }}
                  />
                </label>
                <div className="form-actions">
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Push file
                  </button>
                  <button type="button" className="btn ghost tiny" onClick={() => setToolPanel("")}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {scheduledTasks !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Scheduled tasks ({scheduledTasks.length})</h3>
                <ul className="rows" style={{ maxHeight: 200, overflowY: "auto" }}>
                  {scheduledTasks.map((t) => (
                    <li key={`${t.path}-${t.name}`}>
                      <span className="row-main">
                        <strong>{t.name}</strong>
                        <small>{t.path}</small>
                      </span>
                      <span className="row-end" style={{ display: "flex", gap: 6 }}>
                        <span className="chip">{t.state}</span>
                        <button
                          type="button"
                          className="btn ghost tiny"
                          disabled={busy}
                          onClick={() =>
                            void runAction("scheduled_task_control", {
                              task_name: t.name,
                              task_action: "run",
                            })
                          }
                        >
                          Run
                        </button>
                        <button
                          type="button"
                          className="btn ghost tiny"
                          disabled={busy}
                          onClick={() =>
                            void runAction("scheduled_task_control", {
                              task_name: t.name,
                              task_action: "disable",
                            })
                          }
                        >
                          Disable
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {startupItems !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Startup apps ({startupItems.length})</h3>
                <ul className="rows" style={{ maxHeight: 200, overflowY: "auto" }}>
                  {startupItems.map((item) => (
                    <li key={`${item.location}-${item.name}`}>
                      <span className="row-main">
                        <strong>{item.name}</strong>
                        <small>{item.command}</small>
                      </span>
                      <span className="row-end">
                        <button
                          type="button"
                          className="btn ghost tiny"
                          disabled={busy}
                          onClick={() =>
                            void runAction("disable_startup_item", {
                              name: item.name,
                              location: item.location,
                            })
                          }
                        >
                          Remove
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {toolPanel === "message" && (
              <form
                className="form-panel"
                style={{ marginBottom: 12 }}
                onSubmit={(event) => {
                  event.preventDefault();
                  void runAction("message", { message: msgText });
                }}
              >
                <label className="field">
                  Message to logged-in users on {endpoint.hostname}
                  <input
                    required
                    maxLength={240}
                    placeholder="Please save your work; maintenance in 5 minutes."
                    value={msgText}
                    onChange={(event) => setMsgText(event.target.value)}
                  />
                </label>
                <div className="form-actions">
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Send
                  </button>
                  <button type="button" className="btn ghost tiny" onClick={() => setToolPanel("")}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {toolPanel === "printer" && (
              <form
                className="form-panel"
                style={{ marginBottom: 12 }}
                onSubmit={(event) => {
                  event.preventDefault();
                  void runAction("map_printer", { unc_path: printerUnc });
                }}
              >
                <label className="field">
                  Print server UNC path
                  <input
                    required
                    placeholder="\\print01\Floor2-Laser"
                    value={printerUnc}
                    onChange={(event) => setPrinterUnc(event.target.value)}
                  />
                </label>
                <div className="form-actions">
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Map printer
                  </button>
                  <button type="button" className="btn ghost tiny" onClick={() => setToolPanel("")}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {toolPanel === "rename" && (
              <form
                className="form-panel"
                style={{ marginBottom: 12 }}
                onSubmit={(event) => {
                  event.preventDefault();
                  void runAction("rename", { new_name: renameValue, restart: false });
                }}
              >
                <label className="field">
                  New NetBIOS computer name (1-15 chars)
                  <input
                    required
                    maxLength={15}
                    placeholder="FIN-WS-01"
                    value={renameValue}
                    onChange={(event) => setRenameValue(event.target.value)}
                  />
                </label>
                <div className="form-actions">
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Rename
                  </button>
                  <button type="button" className="btn ghost tiny" onClick={() => setToolPanel("")}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {toolPanel === "software" && (
              <form
                className="form-panel"
                style={{ marginBottom: 12 }}
                onSubmit={(event) => {
                  event.preventDefault();
                  void runAction(packageMode, { package_id: packageId });
                }}
              >
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <select
                    value={packageMode}
                    onChange={(e) =>
                      setPackageMode(e.target.value as "software_install" | "software_uninstall")
                    }
                  >
                    <option value="software_install">Install (winget)</option>
                    <option value="software_uninstall">Uninstall (winget)</option>
                  </select>
                  <input
                    required
                    placeholder="7zip.7zip or Google.Chrome"
                    value={packageId}
                    onChange={(e) => setPackageId(e.target.value)}
                  />
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Run
                  </button>
                  <button type="button" className="btn ghost tiny" onClick={() => setToolPanel("")}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {processes !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Running processes ({processes.length})</h3>
                <ul className="rows" style={{ maxHeight: 200, overflowY: "auto" }}>
                  {processes.map((proc) => (
                    <li key={proc.pid}>
                      <span className="row-main">
                        <strong>{proc.name}</strong>
                        <small>
                          PID {proc.pid} · {proc.memory_mb} MB
                        </small>
                      </span>
                      <span className="row-end">
                        <button
                          type="button"
                          className="btn ghost tiny"
                          disabled={busy}
                          onClick={() => void runAction("kill_process", { pid: proc.pid })}
                        >
                          Kill
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {eventLogs !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Recent Windows Event Logs ({eventLogs.length})</h3>
                <ul className="rows" style={{ maxHeight: 200, overflowY: "auto" }}>
                  {eventLogs.map((ev, idx) => (
                    <li key={`${ev.event_id}-${idx}`}>
                      <span className="row-main">
                        <strong>
                          [{ev.level}] #{ev.event_id} · {ev.provider}
                        </strong>
                        <small>{ev.message}</small>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {localAdmins !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Local Administrators ({localAdmins.length})</h3>
                <ul className="rows" style={{ marginBottom: 8 }}>
                  {localAdmins.map((m) => (
                    <li key={m.name}>
                      <span className="row-main">
                        <strong>{m.name}</strong>
                        <small>
                          {m.object_class} · {m.principal_source}
                        </small>
                      </span>
                      {canPower && (
                        <span className="row-end">
                          <button
                            type="button"
                            className="btn ghost tiny"
                            disabled={busy}
                            onClick={() =>
                              void runAction("local_admin", { mode: "remove", account: m.name })
                            }
                          >
                            Remove
                          </button>
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
                {canPower && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void runAction("local_admin", { mode: "add", account: adminAccount });
                      setAdminAccount("");
                    }}
                    style={{ display: "flex", gap: 6 }}
                  >
                    <input
                      required
                      placeholder="DOMAIN\\user"
                      value={adminAccount}
                      onChange={(e) => setAdminAccount(e.target.value)}
                    />
                    <button type="submit" className="btn tiny" disabled={busy}>
                      Add local admin
                    </button>
                  </form>
                )}
              </div>
            )}

            {sessions !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Active user sessions ({sessions.length})</h3>
                {sessions.length === 0 ? (
                  <p className="node-kind">No interactive sessions active.</p>
                ) : (
                  <ul className="rows">
                    {sessions.map((sess) => (
                      <li key={sess.session_id}>
                        <span className="row-main">
                          <strong>{sess.username}</strong>
                          <small>
                            Session #{sess.session_id} · {sess.state}
                          </small>
                        </span>
                        {canPower && (
                          <span className="row-end">
                            <button
                              type="button"
                              className="btn ghost tiny"
                              disabled={busy}
                              onClick={() =>
                                void runAction("logoff", { session_id: sess.session_id })
                              }
                            >
                              Log off
                            </button>
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {services !== null && (
              <div style={{ marginBottom: 12 }}>
                <h3 style={{ margin: "0 0 6px" }}>Windows services ({services.length})</h3>
                <ul className="rows" style={{ maxHeight: 240, overflowY: "auto" }}>
                  {services.map((svc) => (
                    <li key={svc.name}>
                      <span className="row-main">
                        <strong>{svc.display_name}</strong>
                        <small>{svc.name}</small>
                      </span>
                      <span className="row-end" style={{ display: "flex", gap: 6 }}>
                        <span className={svc.status === "Running" ? "chip ok" : "chip"}>
                          {svc.status}
                        </span>
                        <button
                          type="button"
                          className="btn ghost tiny"
                          disabled={busy}
                          onClick={() =>
                            void runAction("service_control", {
                              service_name: svc.name,
                              service_action: "restart",
                            })
                          }
                        >
                          Restart
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {actions.length > 0 && (
              <div>
                <h3 style={{ margin: "0 0 6px" }}>Recent control actions</h3>
                <ul className="rows" style={{ maxHeight: 220, overflowY: "auto" }}>
                  {actions.map((item) => (
                    <li key={item.id}>
                      <span className="row-main">
                        <strong>{item.action}</strong>
                        <small>
                          {item.actor_subject} · {when(item.created_at)}
                          {item.output ? ` · ${item.output}` : ""}
                        </small>
                      </span>
                      <span className="row-end">
                        <span
                          className={
                            item.outcome === "succeeded"
                              ? "chip ok"
                              : item.outcome === "failed" || item.outcome === "rejected"
                                ? "chip crit"
                                : "chip"
                          }
                        >
                          {item.outcome}
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      )}

      {canBulk && endpoints.length > 0 && (
        <section className="panel" aria-labelledby="sched-title" style={{ marginTop: 18 }}>
          <div className="panel-head">
            <h2 className="panel-title" id="sched-title">
              Scheduled maintenance windows
            </h2>
            <span className="chip">{schedules.length}</span>
            <span className="spacer" />
            <button
              type="button"
              className="btn ghost tiny"
              onClick={() => setToolPanel((p) => (p === "schedule" ? "" : "schedule"))}
            >
              {toolPanel === "schedule" ? "Close" : "Schedule window"}
            </button>
          </div>
          <div className="panel-body">
            {toolPanel === "schedule" && (
              <form
                className="form-panel"
                style={{ marginBottom: 12 }}
                onSubmit={async (e) => {
                  e.preventDefault();
                  const targets = checkedIds.length > 0 ? checkedIds : selected ? [selected] : [];
                  if (targets.length === 0) return;
                  setBusy(true);
                  try {
                    await api.createMaintenanceWindow({
                      name: schedForm.name,
                      site: sites[0] ?? endpoints[0].site,
                      endpoint_ids: targets,
                      action: schedForm.action,
                      warning_message: schedForm.warning_message || null,
                      scheduled_for: new Date(schedForm.scheduled_for).toISOString(),
                    });
                    setSchedules(await api.maintenanceWindows());
                    setToolPanel("");
                    setStatus("Maintenance window scheduled.");
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <label className="field">
                    Window name
                    <input
                      required
                      placeholder="Sunday 2AM Patch Restart"
                      value={schedForm.name}
                      onChange={(e) => setSchedForm({ ...schedForm, name: e.target.value })}
                    />
                  </label>
                  <label className="field">
                    Action
                    <select
                      value={schedForm.action}
                      onChange={(e) =>
                        setSchedForm({ ...schedForm, action: e.target.value as EndpointActionName })
                      }
                    >
                      <option value="gpupdate">GPUpdate /force</option>
                      <option value="windows_update">Windows Update</option>
                      <option value="restart">Restart PCs</option>
                      <option value="shutdown">Shutdown PCs</option>
                    </select>
                  </label>
                  <label className="field">
                    Scheduled time
                    <input
                      type="datetime-local"
                      required
                      value={schedForm.scheduled_for}
                      onChange={(e) =>
                        setSchedForm({ ...schedForm, scheduled_for: e.target.value })
                      }
                    />
                  </label>
                  <label className="field">
                    Countdown warning message
                    <input
                      placeholder="Scheduled restart in 60 seconds"
                      value={schedForm.warning_message}
                      onChange={(e) =>
                        setSchedForm({ ...schedForm, warning_message: e.target.value })
                      }
                    />
                  </label>
                </div>
                <div className="form-actions">
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Save schedule
                  </button>
                </div>
              </form>
            )}
            <ul className="rows">
              {schedules.length === 0 ? (
                <li className="empty">No maintenance windows scheduled.</li>
              ) : (
                schedules.map((w) => (
                  <li key={w.id}>
                    <span className="row-main">
                      <strong>
                        {w.name} ({w.action})
                      </strong>
                      <small>
                        {w.endpoint_ids.length} PC(s) · {when(w.scheduled_for)} · by {w.created_by}
                      </small>
                    </span>
                    <span className="row-end" style={{ display: "flex", gap: 6 }}>
                      <span className={w.state === "completed" ? "chip ok" : "chip"}>{w.state}</span>
                      {w.state === "scheduled" && (
                        <>
                          <button
                            type="button"
                            className="btn ghost tiny"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await api.runMaintenanceWindowNow(w.id);
                                setSchedules(await api.maintenanceWindows());
                              } catch (err) {
                                setStatus(describe(err));
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            Run now
                          </button>
                          <button
                            type="button"
                            className="btn ghost tiny"
                            disabled={busy}
                            onClick={async () => {
                              await api.cancelMaintenanceWindow(w.id);
                              setSchedules(await api.maintenanceWindows());
                            }}
                          >
                            Cancel
                          </button>
                        </>
                      )}
                    </span>
                  </li>
                ))
              )}
            </ul>
          </div>
        </section>
      )}

      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
