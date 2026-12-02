import { useEffect, useState } from "react";

import { ApiError, api, type AuditEvent } from "../api";
import { PageGuide } from "../components/PageGuide";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function stamp(iso: string) {
  const date = new Date(iso);
  return date.toLocaleString([], {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function outcomeClass(outcome: string) {
  if (outcome === "succeeded") return "chip ok";
  if (outcome === "rejected" || outcome === "failed") return "chip crit";
  if (outcome === "duplicate_ignored") return "chip";
  return "chip warn";
}

export function ActivityView() {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .events(50)
      .then((body) => setEvents(body.items))
      .catch((error) => setStatus(describe(error)))
      .finally(() => setLoading(false));
  }, []);

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Activity</h1>
          <p>Append-only record of every privileged action, newest first.</p>
        </div>
        <div className="view-actions">
          <a className="btn ghost" href="/api/v1/audit/events.csv">
            Export CSV
          </a>
        </div>
      </div>

      <PageGuide
        title="Activity"
        summary="Immutable append-only audit trail of every privileged action across AD, PCs, switches, and security policies."
        steps={[
          { label: "Trace who did what", detail: "Every password reset, LAPS read, PC restart, quarantine, or DNS change is logged with actor and outcome." },
          { label: "Export for compliance", detail: "Click Export CSV to download a spreadsheet-safe audit log, or configure Syslog forwarding in .env." },
        ]}
      />

      <section className="panel" aria-labelledby="activity-feed-title">
        <div className="panel-head">
          <h2 className="panel-title" id="activity-feed-title">
            Audit events
          </h2>
          <span className="chip">{events.length} shown</span>
          <span className="spacer" />
          <span className="node-kind">newest first</span>
        </div>
        {loading ? (
          <p className="empty">Loading audit events…</p>
        ) : events.length === 0 ? (
          <p className="empty">No audit events yet. Helpdesk actions appear here as they happen.</p>
        ) : (
          <div className="table-wrap">
            <table className="grid-table">
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Actor</th>
                  <th scope="col">Action</th>
                  <th scope="col">Target</th>
                  <th scope="col">Outcome</th>
                </tr>
              </thead>
              <tbody>
                {events.map((event) => (
                  <tr key={event.id}>
                    <td className="num">{stamp(event.created_at)}</td>
                    <td>{event.actor_subject}</td>
                    <td>{event.action.replaceAll("_", " ")}</td>
                    <td className="num">
                      {event.target_type}:{event.target_id.slice(0, 12)}
                    </td>
                    <td>
                      <span className={outcomeClass(event.outcome)}>
                        {event.outcome.replaceAll("_", " ")}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {status && (
          <p role="status" className="status" style={{ margin: 16 }}>
            {status}
          </p>
        )}
      </section>
    </>
  );
}
