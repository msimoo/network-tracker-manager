import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type AlertCounts,
  type AlertItem,
  type AlertRule,
  type NotificationChannelView,
} from "../api";
import { PageGuide } from "../components/PageGuide";

type Filter = "active" | "open" | "acknowledged" | "resolved";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "active", label: "Active" },
  { id: "open", label: "Open" },
  { id: "acknowledged", label: "Acknowledged" },
  { id: "resolved", label: "Resolved" },
];

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function stamp(iso: string) {
  return new Date(iso).toLocaleString([], {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function severityClass(severity: string) {
  if (severity === "critical") return "chip crit";
  if (severity === "warning") return "chip warn";
  return "chip";
}

export function AlertsView({
  canManage,
  canConfigure,
}: {
  canManage: boolean;
  canConfigure: boolean;
}) {
  const [filter, setFilter] = useState<Filter>("active");
  const [items, setItems] = useState<AlertItem[]>([]);
  const [counts, setCounts] = useState<AlertCounts | null>(null);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [channels, setChannels] = useState<NotificationChannelView[]>([]);
  const [chForm, setChForm] = useState({
    name: "",
    channel_type: "telegram" as "telegram" | "teams" | "webhook" | "email",
    target: "",
    min_severity: "warning" as "info" | "warning" | "critical",
  });
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (state: Filter) => {
    setBusy(true);
    try {
      const [page, ruleList] = await Promise.all([api.alerts(state), api.alertRules()]);
      setItems(page.items);
      setCounts(page.counts);
      setRules(ruleList.items);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load(filter);
  }, [filter, load]);

  useEffect(() => {
    if (!canConfigure) return;
    api.alertChannels().then(setChannels).catch(() => setChannels([]));
  }, [canConfigure]);

  async function act(alert: AlertItem, action: "acknowledge" | "resolve") {
    setBusy(true);
    setStatus("");
    try {
      if (action === "acknowledge") {
        await api.acknowledgeAlert(alert.id);
        setStatus(`Acknowledged ${alert.subject_label}.`);
      } else {
        await api.resolveAlert(alert.id);
        setStatus(`Resolved ${alert.subject_label}.`);
      }
      await load(filter);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function sweep() {
    setBusy(true);
    setStatus("");
    try {
      const result = await api.sweepAlerts();
      setStatus(
        `Sweep complete: ${result.counts.open} open, ${result.counts.acknowledged} acknowledged.`,
      );
      await load(filter);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function toggleRule(rule: AlertRule) {
    setBusy(true);
    setStatus("");
    try {
      const updated = await api.updateAlertRule(rule.key, { enabled: !rule.enabled });
      setRules((current) => current.map((item) => (item.key === updated.key ? updated : item)));
      setStatus(`${updated.label} ${updated.enabled ? "enabled" : "disabled"}.`);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function saveThreshold(rule: AlertRule, event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const raw = String(data.get("threshold") ?? "").trim();
    const value = Number(raw);
    if (raw === "" || Number.isNaN(value)) {
      setStatus("Threshold must be a number.");
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const updated = await api.updateAlertRule(rule.key, { threshold: value });
      setRules((current) => current.map((item) => (item.key === updated.key ? updated : item)));
      setStatus(`${updated.label} threshold set to ${value}${updated.unit ? ` ${updated.unit}` : ""}.`);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const active = counts ? counts.open + counts.acknowledged : null;

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Alerts</h1>
          <p>
            One episode per condition and subject, evaluated on every poll and on a five-minute
            sweep.
          </p>
        </div>
        <div className="view-actions">
          <button type="button" className="btn ghost" disabled={busy} onClick={() => void load(filter)}>
            Refresh
          </button>
          {canManage && (
            <button type="button" className="btn ghost" disabled={busy} onClick={() => void sweep()}>
              Run sweep
            </button>
          )}
        </div>
      </div>

      <PageGuide
        title="Alerts"
        summary="Track and resolve network, switch port, and endpoint health episodes."
        steps={[
          { label: "Filter episodes", detail: "Switch between Active, Open, Acknowledged, and Resolved episodes." },
          { label: "Acknowledge or resolve", detail: "Acknowledge an alert while investigating so teammates know it is owned, then Resolve when fixed." },
          { label: "Tune rules", detail: "Platform and DC admins can adjust thresholds, severity, or disable rules in the Rules panel." },
        ]}
      />

      <dl className="kpis">
        <div className={`kpi${(counts?.critical ?? 0) > 0 ? " alert" : ""}`}>
          <dt>Critical</dt>
          <dd>
            {counts?.critical ?? "—"}
            <span className="unit">active</span>
          </dd>
        </div>
        <div className="kpi">
          <dt>Warning</dt>
          <dd>
            {counts?.warning ?? "—"}
            <span className="unit">active</span>
          </dd>
        </div>
        <div className="kpi">
          <dt>Open</dt>
          <dd>
            {counts?.open ?? "—"}
            <span className="unit">unacknowledged</span>
          </dd>
        </div>
        <div className="kpi quiet">
          <dt>Acknowledged</dt>
          <dd>
            {counts?.acknowledged ?? "—"}
            <span className="unit">in hand</span>
          </dd>
        </div>
      </dl>

      <section className="panel" aria-labelledby="queue-title">
        <div className="panel-head">
          <h2 className="panel-title" id="queue-title">
            Queue
          </h2>
          <span className="chip">{items.length} shown</span>
          <span className="spacer" />
          {active !== null && (
            <span className="node-kind">
              {active} active
            </span>
          )}
        </div>
        <div className="device-tabs" role="group" aria-label="Alert filter">
          {FILTERS.map((option) => (
            <button
              key={option.id}
              type="button"
              className="device-tab"
              aria-pressed={filter === option.id}
              onClick={() => setFilter(option.id)}
            >
              {option.label}
            </button>
          ))}
        </div>

        {items.length === 0 ? (
          <p className="empty">
            {filter === "resolved"
              ? "No resolved episodes in the retention window."
              : "Nothing is firing. Alerts open when a poll fails, a port loses its link, utilisation crosses its threshold, or a subject goes stale."}
          </p>
        ) : (
          <div className="table-wrap scroll">
            <table className="grid-table">
              <thead>
                <tr>
                  <th scope="col">Severity</th>
                  <th scope="col">Alert</th>
                  <th scope="col">Subject</th>
                  <th scope="col">State</th>
                  <th scope="col" className="num right">
                    Seen
                  </th>
                  <th scope="col">Last observed</th>
                  <th scope="col" />
                </tr>
              </thead>
              <tbody>
                {items.map((alert) => (
                  <tr key={alert.id}>
                    <td>
                      <span className={severityClass(alert.severity)}>{alert.severity}</span>
                    </td>
                    <td>
                      <strong>{alert.summary}</strong>
                      {alert.detail && <small className="node-kind"> {alert.detail}</small>}
                    </td>
                    <td>
                      {alert.subject_label}
                      {alert.site && <small className="node-kind"> · {alert.site}</small>}
                    </td>
                    <td>
                      <span
                        className={
                          alert.state === "open"
                            ? "chip warn"
                            : alert.state === "acknowledged"
                              ? "chip"
                              : "chip ok"
                        }
                      >
                        {alert.state}
                      </span>
                      {alert.resolution && (
                        <small className="node-kind"> {alert.resolution.replaceAll("_", " ")}</small>
                      )}
                    </td>
                    <td className="num right">{alert.occurrences}</td>
                    <td className="num">{stamp(alert.last_seen)}</td>
                    <td>
                      {canManage && alert.state !== "resolved" && (
                        <span style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                          {alert.state === "open" && (
                            <button
                              type="button"
                              className="btn ghost tiny"
                              aria-label={`Acknowledge ${alert.subject_label}`}
                              disabled={busy}
                              onClick={() => void act(alert, "acknowledge")}
                            >
                              Acknowledge
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn ghost tiny"
                            aria-label={`Resolve ${alert.subject_label}`}
                            disabled={busy}
                            onClick={() => void act(alert, "resolve")}
                          >
                            Resolve
                          </button>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel" aria-labelledby="rules-title" style={{ marginTop: 18 }}>
        <div className="panel-head">
          <h2 className="panel-title" id="rules-title">
            Rules
          </h2>
          <span className="chip">{rules.filter((rule) => rule.enabled).length} enabled</span>
          <span className="spacer" />
          <span className="node-kind">
            {canConfigure ? "thresholds are yours to tune" : "read-only for this role"}
          </span>
        </div>
        <ul className="rows">
          {rules.map((rule) => (
            <li key={rule.key}>
              <span className="row-main">
                <strong>{rule.label}</strong>
                <small>{rule.description}</small>
              </span>
              <span className="row-end" style={{ display: "flex", gap: 8, alignItems: "center" }}>
                {rule.threshold !== null && (
                  <form
                    className="inline-form"
                    aria-label={`Threshold for ${rule.label}`}
                    onSubmit={(event) => void saveThreshold(rule, event)}
                  >
                    <input
                      name="threshold"
                      type="number"
                      step="any"
                      min="0"
                      defaultValue={rule.threshold}
                      aria-label={`${rule.label} threshold`}
                      disabled={!canConfigure || busy}
                    />
                    <span className="node-kind">{rule.unit}</span>
                    {canConfigure && (
                      <button type="submit" className="btn ghost tiny" disabled={busy}>
                        Save
                      </button>
                    )}
                  </form>
                )}
                <span className={rule.enabled ? "chip ok" : "chip"}>{rule.enabled ? "on" : "off"}</span>
                {canConfigure && (
                  <button
                    type="button"
                    className="btn ghost tiny"
                    aria-label={`Turn ${rule.enabled ? "off" : "on"} ${rule.label}`}
                    disabled={busy}
                    onClick={() => void toggleRule(rule)}
                  >
                    {rule.enabled ? "Disable" : "Enable"}
                  </button>
                )}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {canConfigure && (
        <section className="panel" aria-labelledby="channels-title" style={{ marginTop: 18 }}>
          <div className="panel-head">
            <h2 className="panel-title" id="channels-title">
              Outbound notifications (Telegram / Teams / Webhook / Email)
            </h2>
            <span className="chip">{channels.length}</span>
          </div>
          <div className="panel-body">
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setBusy(true);
                try {
                  await api.createAlertChannel(chForm);
                  setChForm({ ...chForm, name: "", target: "" });
                  setChannels(await api.alertChannels());
                  setStatus("Notification channel saved.");
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
              style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
            >
              <input
                required
                placeholder="Channel name (IT Telegram)"
                value={chForm.name}
                onChange={(e) => setChForm({ ...chForm, name: e.target.value })}
              />
              <select
                value={chForm.channel_type}
                onChange={(e) =>
                  setChForm({
                    ...chForm,
                    channel_type: e.target.value as "telegram" | "teams" | "webhook" | "email",
                  })
                }
              >
                <option value="telegram">Telegram (token|chat_id)</option>
                <option value="teams">Microsoft Teams Webhook</option>
                <option value="webhook">Generic JSON Webhook</option>
                <option value="email">Email</option>
              </select>
              <input
                required
                placeholder="Webhook URL or bot_token|chat_id"
                value={chForm.target}
                onChange={(e) => setChForm({ ...chForm, target: e.target.value })}
                style={{ flex: "1 1 200px" }}
              />
              <button type="submit" className="btn tiny" disabled={busy}>
                Add channel
              </button>
            </form>
            <ul className="rows">
              {channels.map((ch) => (
                <li key={ch.id}>
                  <span className="row-main">
                    <strong>
                      {ch.name} ({ch.channel_type})
                    </strong>
                    <small>
                      {ch.target_masked} · min severity: {ch.min_severity}
                    </small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const r = await api.testAlertChannel(ch.id);
                          setStatus(`Test ${ch.name}: ${r.delivered ? "delivered" : "failed"} (${r.detail})`);
                        } catch (err) {
                          setStatus(describe(err));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      Test
                    </button>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      onClick={async () => {
                        await api.deleteAlertChannel(ch.id);
                        setChannels(await api.alertChannels());
                      }}
                    >
                      Delete
                    </button>
                  </span>
                </li>
              ))}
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
