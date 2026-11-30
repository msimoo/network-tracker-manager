import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type EndpointSummary,
  type Inventory,
  type InventoryDrift,
} from "../api";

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

export function EndpointsView({
  canCollect,
  canManage,
}: {
  canCollect: boolean;
  canManage: boolean;
}) {
  const [endpoints, setEndpoints] = useState<EndpointSummary[]>([]);
  const [ready, setReady] = useState(false);
  const [selected, setSelected] = useState("");
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [drift, setDrift] = useState<InventoryDrift | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [enrolling, setEnrolling] = useState(false);
  const [form, setForm] = useState({ hostname: "", site: "" });
  const [confirmId, setConfirmId] = useState("");

  const loadEndpoints = useCallback(async () => {
    const body = await api.endpoints();
    setEndpoints(body.items);
    setReady(body.collector_ready);
    setSelected((current) => current || body.items[0]?.id || "");
    return body.items;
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
      setStatus(`Enrolled ${created.hostname} in ${created.site}.`);
      setEnrolling(false);
      setForm({ hostname: "", site: "" });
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
              <span className="chip">{endpoints.length}</span>
              <span className="spacer" />
              <span className="node-kind">
                {ready ? "collector ready" : "collector disabled"}
              </span>
            </div>
            <div className="table-wrap">
              <table className="grid-table">
                <thead>
                  <tr>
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
                  {endpoints.map((item) => (
                    <tr key={item.id} className={item.id === selected ? "is-selected" : undefined}>
                      <td>
                        <button
                          type="button"
                          className="linkish"
                          aria-pressed={item.id === selected}
                          onClick={() => setSelected(item.id)}
                        >
                          {item.hostname}
                        </button>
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

      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
