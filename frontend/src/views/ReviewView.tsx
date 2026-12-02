import { useCallback, useEffect, useState } from "react";

import { ApiError, api, type Plan, type StaleCandidates } from "../api";
import { PageGuide } from "../components/PageGuide";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function day(value: string | null) {
  return value ? new Date(value).toLocaleDateString() : "never recorded";
}

function statusChip(candidate: { status: string }) {
  if (candidate.status === "candidate") return "chip warn";
  if (candidate.status === "manual_review") return "chip";
  return "chip ok";
}

function stateChip(state: string) {
  if (state === "succeeded") return "chip ok";
  if (state === "failed") return "chip crit";
  if (state === "needs_review") return "chip warn";
  return "chip";
}

export function ReviewView({ canApprove, subject }: { canApprove: boolean; subject: string }) {
  const [days, setDays] = useState(90);
  const [data, setData] = useState<StaleCandidates | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [plan, setPlan] = useState<Plan | null>(null);
  const [pending, setPending] = useState<Plan[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const loadPending = useCallback(async () => {
    try {
      setPending(await api.plans("awaiting_approval"));
    } catch {
      setPending([]);
    }
  }, []);

  useEffect(() => {
    setStatus("");
    setSelected(new Set());
    api
      .staleCandidates(days)
      .then(setData)
      .catch((error) => setStatus(describe(error)));
  }, [days]);

  useEffect(() => {
    void loadPending();
  }, [loadPending]);

  function toggle(id: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }

  async function createPlan() {
    if (!data || selected.size === 0) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const created = await api.createPlan([...selected], data.cutoff_days);
      setPlan(created);
      setStatus(
        `Plan drafted for ${created.accepted.length} account(s); ${created.excluded.length} excluded.`,
      );
      setSelected(new Set());
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function submitPlan() {
    if (!plan) {
      return;
    }
    setBusy(true);
    try {
      const submitted = await api.submitPlan(plan.id);
      setPlan(submitted);
      setStatus("Plan submitted. A second operator must approve it.");
      await loadPending();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function cancelPlan() {
    if (!plan) {
      return;
    }
    setBusy(true);
    try {
      const cancelled = await api.cancelPlan(plan.id);
      setPlan(cancelled);
      setStatus("Plan cancelled. No account was changed.");
      await loadPending();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function approvePlan(target: Plan) {
    setBusy(true);
    try {
      const approved = await api.approvePlan(target.id, target.digest);
      setPlan(approved);
      setStatus(`Plan ${approved.state.replaceAll("_", " ")}.`);
      await loadPending();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const selectable = data?.items.filter((item) => item.status === "candidate") ?? [];

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Review</h1>
          <p>
            Accounts inactive beyond the policy cutoff plus the directory's replication margin.
            Disabling needs a second operator.
          </p>
        </div>
        <div className="view-actions">
          <label className="field" style={{ margin: 0 }}>
            <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
              <option value={60}>60 days</option>
              <option value={90}>90 days</option>
              <option value={120}>120 days</option>
              <option value={180}>180 days</option>
            </select>
          </label>
        </div>
      </div>

      <PageGuide
        title="Stale Account Review"
        summary="Safely disable inactive AD accounts using a two-person approval workflow."
        steps={[
          { label: "1. Pick cutoff", detail: "Choose an inactivity threshold (e.g. 90 days); AD replication lag margin is added automatically." },
          { label: "2. Draft & submit plan", detail: "Select candidate users and click Draft plan to freeze the list with a cryptographic digest." },
          { label: "3. Second-operator approval", detail: "A different admin signs in and approves the plan; targets are re-checked before disabling." },
        ]}
      />

      <div className="grid">
        <section className="panel" aria-labelledby="candidates-title">
          <div className="panel-head">
            <h2 className="panel-title" id="candidates-title">
              Inactivity candidates
            </h2>
            <span className="chip">
              {selectable.length} of {data?.items.length ?? 0} eligible
            </span>
            <span className="spacer" />
            <span className="node-kind">
              cutoff {data?.cutoff_days ?? days} + {data?.margin_days ?? 14} day margin
            </span>
          </div>
          <div className="table-wrap scroll">
            <table className="grid-table">
              <thead>
                <tr>
                  <th scope="col" style={{ width: 34 }}>
                    <span className="visually-hidden">Select</span>
                  </th>
                  <th scope="col">Account</th>
                  <th scope="col">Last logon</th>
                  <th scope="col" className="num right">
                    Inactive
                  </th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {(data?.items ?? []).map((item) => {
                  const eligible = item.status === "candidate" && Boolean(data?.can_disable);
                  return (
                    <tr key={item.id} className={selected.has(item.id) ? "is-selected" : undefined}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Select ${item.name}`}
                          checked={selected.has(item.id)}
                          disabled={!eligible}
                          onChange={() => toggle(item.id)}
                        />
                      </td>
                      <td>{item.name}</td>
                      <td className="num">{day(item.last_logon_at)}</td>
                      <td className="num right">
                        {item.days_inactive === null ? "—" : `${item.days_inactive}d`}
                      </td>
                      <td>
                        <span className={statusChip(item)}>{item.status.replaceAll("_", " ")}</span>
                        {item.reason && item.status !== "candidate" ? (
                          <span className="node-kind" style={{ marginLeft: 8 }}>
                            {item.reason.replaceAll("_", " ")}
                          </span>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="panel-body" style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button
              type="button"
              className="btn"
              disabled={busy || selected.size === 0 || !data?.can_disable}
              onClick={() => void createPlan()}
            >
              Create plan
            </button>
            <span className="node-kind">
              {data?.can_disable
                ? `${selected.size} selected`
                : "Disabling is unavailable for this session"}
            </span>
          </div>
        </section>

        <div className="stack">
          {plan && (
            <section className="panel" aria-labelledby="plan-title">
              <div className="panel-head">
                <h2 className="panel-title" id="plan-title">
                  Plan
                </h2>
                <span className={stateChip(plan.state)}>{plan.state.replaceAll("_", " ")}</span>
                <span className="spacer" />
                <span className="node-kind">digest {plan.digest.slice(0, 8)}</span>
              </div>
              <div className="panel-body">
                <p className="node-kind">
                  {plan.accepted.length} accepted · {plan.excluded.length} excluded · requested by{" "}
                  {plan.requested_by}
                </p>
                {plan.excluded.length > 0 && (
                  <ul className="rows" style={{ marginTop: 10 }}>
                    {plan.excluded.map((item) => (
                      <li key={item.id}>
                        <span className="row-main">
                          <strong>{item.name}</strong>
                          <small>{item.reason.replaceAll("_", " ")}</small>
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {plan.results.length > 0 && (
                  <ul className="rows" style={{ marginTop: 10 }}>
                    {plan.results.map((result) => (
                      <li key={result.target_id}>
                        <span className="row-main">
                          <strong>{result.target_name}</strong>
                          <small>{result.detail_code?.replaceAll("_", " ") ?? "—"}</small>
                        </span>
                        <span className="row-end">
                          <span className={result.outcome === "disabled" ? "chip ok" : "chip warn"}>
                            {result.outcome}
                          </span>
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {(plan.state === "draft" || plan.state === "awaiting_approval") && (
                  <div className="form-actions" style={{ marginTop: 14 }}>
                    {plan.state === "draft" && (
                      <button
                        type="button"
                        className="btn"
                        disabled={busy}
                        onClick={() => void submitPlan()}
                      >
                        Submit for approval
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn ghost"
                      disabled={busy}
                      onClick={() => void cancelPlan()}
                    >
                      Cancel plan
                    </button>
                  </div>
                )}
              </div>
            </section>
          )}

          <section className="panel" aria-labelledby="approvals-title">
            <div className="panel-head">
              <h2 className="panel-title" id="approvals-title">
                Awaiting approval
              </h2>
              <span className="chip">{pending.length}</span>
            </div>
            {pending.length === 0 ? (
              <p className="empty">No plans are waiting for a second operator.</p>
            ) : (
              <ul className="rows">
                {pending.map((item) => {
                  const own = item.requested_by === subject;
                  return (
                    <li key={item.id}>
                      <span className="row-main">
                        <strong>{item.accepted.length} account(s)</strong>
                        <small>
                          {item.requested_by} · digest {item.digest.slice(0, 8)}
                        </small>
                      </span>
                      <span className="row-end">
                        <button
                          type="button"
                          className="btn ghost tiny"
                          aria-label={`Approve plan ${item.id}`}
                          disabled={busy || own || !canApprove}
                          title={own ? "Requires a different operator" : undefined}
                          onClick={() => void approvePlan(item)}
                        >
                          {own ? "Own plan" : "Approve"}
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>
      </div>

      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
