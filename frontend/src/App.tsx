import { useCallback, useEffect, useState } from "react";

import { ApiError, api, type AlertCounts, type CurrentUser } from "./api";
import { ActivityView } from "./views/ActivityView";
import { AlertsView } from "./views/AlertsView";
import { DirectoryView } from "./views/DirectoryView";
import { EndpointsView } from "./views/EndpointsView";
import { InfrastructureView } from "./views/InfrastructureView";
import { NetworkView } from "./views/NetworkView";
import { Overview } from "./views/Overview";
import { StatusView } from "./views/StatusView";
import { ReviewView } from "./views/ReviewView";

type View =
  | "overview"
  | "alerts"
  | "directory"
  | "review"
  | "telemetry"
  | "infrastructure"
  | "endpoints"
  | "activity"
  | "status";

const NAV: { id: View; label: string; permission: string | null }[] = [
  { id: "overview", label: "Overview", permission: null },
  { id: "alerts", label: "Alerts", permission: "alert.read" },
  { id: "directory", label: "Directory", permission: "ad.read" },
  { id: "review", label: "Review", permission: "ad.read" },
  { id: "telemetry", label: "Telemetry", permission: "network.read" },
  { id: "infrastructure", label: "Infrastructure", permission: "network.read" },
  { id: "endpoints", label: "Endpoints", permission: "endpoint.read" },
  { id: "activity", label: "Activity", permission: "audit.read" },
  { id: "status", label: "Status", permission: null },
];

function NavIcon({ view }: { view: View }) {
  const common = {
    width: 16,
    height: 16,
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.4,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  if (view === "overview") {
    return (
      <svg {...common}>
        <rect x="2" y="2" width="5" height="5" rx="1" />
        <rect x="9" y="2" width="5" height="5" rx="1" />
        <rect x="2" y="9" width="5" height="5" rx="1" />
        <rect x="9" y="9" width="5" height="5" rx="1" />
      </svg>
    );
  }
  if (view === "alerts") {
    return (
      <svg {...common}>
        <path d="M8 2.5l5.5 10h-11z" />
        <path d="M8 6.5v3" />
        <path d="M8 11.2v.1" />
      </svg>
    );
  }
  if (view === "directory") {
    return (
      <svg {...common}>
        <path d="M3 3v10" />
        <path d="M3 5h4" />
        <path d="M3 11h4" />
        <rect x="8" y="3.5" width="5" height="3" rx="1" />
        <rect x="8" y="9.5" width="5" height="3" rx="1" />
      </svg>
    );
  }
  if (view === "status") {
    return (
      <svg {...common}>
        <circle cx="8" cy="8" r="5.5" />
        <path d="M8 5.5v3l2 1.2" />
      </svg>
    );
  }
  if (view === "endpoints") {
    return (
      <svg {...common}>
        <rect x="1.5" y="2.5" width="13" height="8" rx="1" />
        <path d="M8 10.5v3" />
        <path d="M5 13.5h6" />
      </svg>
    );
  }
  if (view === "telemetry") {
    return (
      <svg {...common}>
        <path d="M1.5 9h3l2-5 3 8.5 2-3.5h3" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M2.5 4h11" />
      <path d="M2.5 8h11" />
      <path d="M2.5 12h6" />
    </svg>
  );
}

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function App() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [view, setView] = useState<View>("overview");
  const [alertCounts, setAlertCounts] = useState<AlertCounts | null>(null);

  const loadSession = useCallback(async () => {
    try {
      setUser(await api.me());
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) {
        setMessage("API unavailable");
      }
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSession().catch(() => {
      setMessage("API unavailable");
      setLoading(false);
    });
  }, [loadSession]);

  useEffect(() => {
    if (!user?.permissions?.includes("alert.read")) {
      setAlertCounts(null);
      return;
    }
    let cancelled = false;
    const refresh = () => {
      api
        .alertSummary()
        .then((body) => {
          if (!cancelled) {
            setAlertCounts(body.counts);
          }
        })
        .catch(() => undefined);
    };
    refresh();
    const timer = window.setInterval(refresh, 60000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [user]);

  async function signIn(
    role: "helpdesk" | "platform_admin" | "endpoint_operator" | "dc_admin",
    identity?: { subject: string; display_name: string },
  ) {
    setMessage("");
    try {
      await api.signInLocally(role, identity);
      await loadSession();
    } catch (error) {
      setMessage(describe(error));
    }
  }

  async function signOut() {
    try {
      await api.signOut();
      setUser(null);
      setView("overview");
      setMessage("Signed out");
    } catch (error) {
      setMessage(describe(error));
    }
  }

  const can = (permission: string | null) =>
    permission === null || Boolean(user?.permissions?.includes(permission));

  if (!user) {
    return (
      <div className="app is-guest">
        <header className="topbar">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <i />
              <i />
              <i />
              <i />
            </span>
            <span className="brand-name">AD-NMS</span>
          </div>
          <span className="brand-sub">operations console</span>
        </header>
        <main className="guest">
          <div className="guest-card">
            <p className="eyebrow">Restricted access</p>
            <h1>AD-NMS</h1>
            <p>
              {loading
                ? "Checking session…"
                : "Sign in to browse the directory and switch telemetry for your assigned scope."}
            </p>
            {!loading && (
              <div className="guest-actions">
                {import.meta.env.DEV && (
                  <>
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        void signIn("dc_admin", {
                          subject: "fixture-dc-admin",
                          display_name: "DC Admin",
                        })
                      }
                    >
                      DC Admin sign-in
                    </button>
                    <button type="button" className="btn ghost" onClick={() => void signIn("helpdesk")}>
                      Local fixture sign-in
                    </button>
                    <button
                      type="button"
                      className="btn ghost"
                      onClick={() => void signIn("platform_admin")}
                    >
                      Platform admin sign-in
                    </button>
                    <button
                      type="button"
                      className="btn ghost"
                      onClick={() =>
                        void signIn("platform_admin", {
                          subject: "fixture-approver",
                          display_name: "A. Approver",
                        })
                      }
                    >
                      Approver sign-in
                    </button>
                    <button
                      type="button"
                      className="btn ghost"
                      onClick={() =>
                        void signIn("endpoint_operator", {
                          subject: "fixture-endpoint",
                          display_name: "E. Operator",
                        })
                      }
                    >
                      Endpoint operator sign-in
                    </button>
                  </>
                )}
                <a className="btn ghost" href="/api/v1/auth/login">
                  Organization sign-in
                </a>
              </div>
            )}
            {message && (
              <p role="status" className="status">
                {message}
              </p>
            )}
          </div>
        </main>
      </div>
    );
  }

  const activeAlertCount = (alertCounts?.open ?? 0) + (alertCounts?.acknowledged ?? 0);
  const available = NAV.filter((item) => can(item.permission));
  const active = available.some((item) => item.id === view) ? view : available[0]?.id ?? "overview";

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
          <span className="brand-name">AD-NMS</span>
        </div>
        <span className="brand-sub">operations console</span>
        <div className="topbar-right">
          <span className="chip">{user.role.replaceAll("_", " ")}</span>
          <div className="who">
            <strong>{user.display_name}</strong>
            <span>
              {user.scopes.find((scope) => scope.startsWith("site:")) ??
                user.scopes[0] ??
                "no scope"}
            </span>
          </div>
          <button type="button" className="btn ghost tiny" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      </header>

      <nav className="rail" aria-label="Sections">
        <span className="rail-label">Console</span>
        {available.map((item) => (
          <button
            key={item.id}
            type="button"
            className="nav-item"
            aria-current={active === item.id ? "page" : undefined}
            onClick={() => setView(item.id)}
          >
            <NavIcon view={item.id} />
            {item.label}
            {item.id === "alerts" && activeAlertCount > 0 && (
              <span className="nav-badge" aria-label={`${activeAlertCount} active alerts`}>
                {activeAlertCount}
              </span>
            )}
          </button>
        ))}
        <dl className="rail-foot">
          <dt>Session scope</dt>
          <dd>{user.scopes.length > 0 ? user.scopes.join(", ") : "none assigned"}</dd>
        </dl>
      </nav>

      <main className="content">
        {active === "overview" && <Overview onNavigate={setView} />}
        {active === "alerts" && (
          <AlertsView canManage={can("alert.manage")} canConfigure={can("alert.configure")} />
        )}
        {active === "directory" && <DirectoryView permissions={user.permissions} />}
        {active === "review" && (
          <ReviewView canApprove={can("ad.user.disable.approve")} subject={user.subject} />
        )}
        {active === "telemetry" && (
          <NetworkView
            canPoll={can("network.poll")}
            canConfigure={can("network.configure")}
          />
        )}
        {active === "infrastructure" && (
          <InfrastructureView
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
            subject={user.subject}
            canPoll={can("network.poll")}
            canRequestBounce={can("network.change.request")}
            canApproveBounce={can("network.change.approve")}
            canManageInfra={can("network.infra.manage")}
          />
        )}
        {active === "endpoints" && (
          <EndpointsView
            canCollect={can("endpoint.change")}
            canManage={can("endpoint.change")}
            canControl={can("endpoint.control")}
            canPower={can("endpoint.power")}
            canBulk={can("endpoint.bulk")}
            canSyncAd={can("endpoint.change") && can("ad.read")}
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
          />
        )}
        {active === "activity" && <ActivityView />}
        {active === "status" && <StatusView permissions={user.permissions} />}
        {message && (
          <p role="status" className="status">
            {message}
          </p>
        )}
      </main>
    </div>
  );
}
