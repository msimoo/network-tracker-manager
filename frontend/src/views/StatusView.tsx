import { useCallback, useEffect, useState } from "react";

import { ApiError, api, type SystemStatus } from "../api";
import { PageGuide } from "../components/PageGuide";

const CONTROLS: { label: string; where: string; permission: string }[] = [
  { label: "Unlock a locked account", where: "Directory", permission: "ad.user.unlock" },
  { label: "Reset an account password", where: "Directory", permission: "ad.user.reset" },
  { label: "Enable a disabled account", where: "Directory", permission: "ad.user.enable" },
  { label: "Move an account between OUs", where: "Directory", permission: "ad.user.move" },
  { label: "Review inactive accounts", where: "Review", permission: "ad.read" },
  { label: "Draft a disable plan", where: "Review", permission: "ad.user.disable" },
  { label: "Approve someone else's plan", where: "Review", permission: "ad.user.disable.approve" },
  { label: "Poll a switch now", where: "Telemetry", permission: "network.poll" },
  { label: "Enroll or remove a switch", where: "Telemetry", permission: "platform.configure" },
  { label: "Manage SNMP credentials", where: "Telemetry", permission: "platform.configure" },
  { label: "Classify a port", where: "Telemetry", permission: "network.configure" },
  { label: "Acknowledge or resolve an alert", where: "Alerts", permission: "alert.manage" },
  { label: "Tune alert rules", where: "Alerts", permission: "alert.configure" },
  { label: "Collect endpoint inventory", where: "Endpoints", permission: "endpoint.change" },
  { label: "Read the audit trail", where: "Activity", permission: "audit.read" },
];

const MODE_LABEL: Record<string, string> = {
  live: "live",
  fixture: "fixture",
  disabled: "not configured",
};

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function modeChip(mode: string) {
  if (mode === "live") return "chip ok";
  if (mode === "fixture") return "chip warn";
  return "chip";
}

function roadmapChip(status: string) {
  if (status === "done") return "chip ok";
  if (status === "ready") return "chip warn";
  if (status === "blocked") return "chip crit";
  return "chip";
}

const OPERATIONS: { name: "purge-samples" | "maintain-partitions" | "forward-audit"; label: string; hint: string }[] = [
  { name: "purge-samples", label: "Run retention", hint: "Drop samples past the retention window" },
  { name: "maintain-partitions", label: "Create partitions", hint: "Add the next months before inserts miss" },
  { name: "forward-audit", label: "Flush audit", hint: "Push any undelivered audit events" },
];

export function StatusView({ permissions }: { permissions: string[] }) {
  const [data, setData] = useState<SystemStatus | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [operationResult, setOperationResult] = useState("");

  const load = useCallback(async () => {
    setBusy(true);
    setStatus("");
    try {
      setData(await api.status());
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(name: "purge-samples" | "maintain-partitions" | "forward-audit") {
    setBusy(true);
    setOperationResult("");
    try {
      const result = await api.runOperation(name);
      setOperationResult(`${result.operation}: ${result.detail}`);
      await load();
    } catch (error) {
      setOperationResult(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const canOperate = permissions.includes("platform.configure");

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Status</h1>
          <p>What this deployment can do right now, and what is still waiting on hardware.</p>
        </div>
        <div className="view-actions">
          <button type="button" className="btn ghost" onClick={() => void load()} disabled={busy}>
            Refresh
          </button>
        </div>
      </div>

      <PageGuide
        title="Status"
        summary="Verify live integrations (LDAPS, WinRM, SNMPv3, Syslog, OIDC), check your session's permissions, and trigger maintenance jobs."
        steps={[
          { label: "Integration status", detail: "Check whether AD, WinRM, SNMP, and OIDC are running in live, fixture, or disabled mode." },
          { label: "Your controls", detail: "Review the Controls table to see which actions your current role can run." },
          { label: "On-demand maintenance", detail: "Run telemetry retention purge, partition creation, or syslog forwarding immediately." },
        ]}
      />

      <dl className="kpis">
        <div className="kpi">
          <dt>Switches</dt>
          <dd>
            {data?.counts.devices ?? "—"}
            <span className="unit">enrolled</span>
          </dd>
        </div>
        <div className="kpi">
          <dt>Ports observed</dt>
          <dd>
            {data?.counts.interfaces ?? "—"}
            <span className="unit">interfaces</span>
          </dd>
        </div>
        <div className="kpi">
          <dt>Endpoints</dt>
          <dd>
            {data?.counts.endpoints ?? "—"}
            <span className="unit">registered</span>
          </dd>
        </div>
        <div className={`kpi${(data?.counts.pending_plans ?? 0) > 0 ? " alert" : ""}`}>
          <dt>Pending approvals</dt>
          <dd>
            {data?.counts.pending_plans ?? "—"}
            <span className="unit">
              {(data?.counts.pending_plans ?? 0) === 1 ? "plan" : "plans"}
            </span>
          </dd>
        </div>
      </dl>

      <div className="grid">
        <div className="stack">
          <section className="panel" aria-labelledby="integrations-title">
            <div className="panel-head">
              <h2 className="panel-title" id="integrations-title">
                Integrations
              </h2>
              <span className="spacer" />
              <span className="node-kind">
                {data ? `${data.counts.audit_events} audit events · ${data.counts.samples} samples` : ""}
              </span>
            </div>
            {!data ? (
              <p className="empty">{status || "Loading status…"}</p>
            ) : (
              <ul className="rows">
                {data.integrations.map((item) => (
                  <li key={item.key}>
                    <span className="row-main">
                      <strong>{item.label}</strong>
                      <small>{item.detail}</small>
                    </span>
                    <span className="row-end">
                      <span className={modeChip(item.mode)}>{MODE_LABEL[item.mode] ?? item.mode}</span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="panel" aria-labelledby="roadmap-title">
            <div className="panel-head">
              <h2 className="panel-title" id="roadmap-title">
                Roadmap
              </h2>
              <span className="spacer" />
              <span className="node-kind">done · ready · blocked · planned</span>
            </div>
            <ul className="rows">
              {(data?.roadmap ?? []).map((item) => (
                <li key={item.title}>
                  <span className="row-main">
                    <strong>{item.title}</strong>
                    <small>{item.detail}</small>
                  </span>
                  <span className="row-end">
                    <span className={roadmapChip(item.status)}>{item.status}</span>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </div>

        <div className="stack">
        <section className="panel" aria-labelledby="operations-title">
          <div className="panel-head">
            <h2 className="panel-title" id="operations-title">
              Operations
            </h2>
            <span className="spacer" />
            <span className="node-kind">on demand</span>
          </div>
          <ul className="rows">
            {OPERATIONS.map((operation) => (
              <li key={operation.name}>
                <span className="row-main">
                  <strong>{operation.label}</strong>
                  <small>{operation.hint}</small>
                </span>
                <span className="row-end">
                  <button
                    type="button"
                    className="btn ghost tiny"
                    aria-label={`Run ${operation.name}`}
                    disabled={busy || !canOperate}
                    onClick={() => void run(operation.name)}
                  >
                    Run
                  </button>
                </span>
              </li>
            ))}
          </ul>
          {operationResult && (
            <p className="status" style={{ margin: 12 }} role="status">
              {operationResult}
            </p>
          )}
        </section>

        <section className="panel" aria-labelledby="controls-title">
          <div className="panel-head">
            <h2 className="panel-title" id="controls-title">
              Your controls
            </h2>
            <span className="spacer" />
            <span className="node-kind">{permissions.length} permissions</span>
          </div>
          <ul className="rows">
            {CONTROLS.map((control) => {
              const allowed = permissions.includes(control.permission);
              return (
                <li key={control.label}>
                  <span className="row-main">
                    <strong>{control.label}</strong>
                    <small>
                      {control.where} · {control.permission}
                    </small>
                  </span>
                  <span className="row-end">
                    <span className={allowed ? "chip" : "chip warn"}>
                      {allowed ? "allowed" : "locked"}
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
        </div>
      </div>

      {status && data && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
