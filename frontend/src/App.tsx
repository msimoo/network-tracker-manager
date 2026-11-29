import { useCallback, useEffect, useState } from "react";

import { ApiError, api, type CurrentUser } from "./api";
import { DirectoryPanel } from "./DirectoryPanel";
import { NetworkPanel } from "./NetworkPanel";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function App() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");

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

  async function signIn(role: "helpdesk" | "platform_admin") {
    setMessage("");
    try {
      await api.signInLocally(role);
      await loadSession();
    } catch (error) {
      setMessage(describe(error));
    }
  }

  async function signOut() {
    try {
      await api.signOut();
      setUser(null);
      setMessage("Signed out");
    } catch (error) {
      setMessage(describe(error));
    }
  }

  async function runFixtureJob() {
    setMessage("Submitting fixture job…");
    try {
      const body = await api.runFixtureJob();
      setMessage(`Job accepted: ${body.job_id}`);
    } catch (error) {
      setMessage(describe(error));
    }
  }

  const can = (permission: string) => Boolean(user?.permissions?.includes(permission));

  return (
    <main>
      <p className="eyebrow">Network operations</p>
      <h1>AD-NMS</h1>

      <section aria-labelledby="access-status">
        <h2 id="access-status">Access status</h2>
        {loading ? (
          <p>Checking session…</p>
        ) : user ? (
          <>
            <p>
              Signed in as <strong>{user.display_name}</strong>
            </p>
            <dl>
              <div>
                <dt>Role</dt>
                <dd>{user.role}</dd>
              </div>
              <div>
                <dt>Scope</dt>
                <dd>{user.scopes.join(", ") || "None"}</dd>
              </div>
            </dl>
            <div className="actions">
              <button className="secondary" onClick={() => void signOut()}>
                Sign out
              </button>
              {user.role === "platform_admin" && (
                <button className="secondary" onClick={() => void runFixtureJob()}>
                  Run fixture job
                </button>
              )}
            </div>
          </>
        ) : (
          <>
            <p>Sign in to access scoped operations.</p>
            <div className="actions">
              {import.meta.env.DEV && (
                <>
                  <button onClick={() => void signIn("helpdesk")}>Local fixture sign-in</button>
                  <button className="secondary" onClick={() => void signIn("platform_admin")}>
                    Platform admin sign-in
                  </button>
                </>
              )}
              <a className="button secondary" href="/api/v1/auth/login">
                Organization sign-in
              </a>
            </div>
          </>
        )}
        {message && (
          <p role="status" className="status">
            {message}
          </p>
        )}
      </section>

      {user && can("ad.read") && <DirectoryPanel />}
      {user && can("network.read") && <NetworkPanel canPoll={can("network.poll")} />}
    </main>
  );
}
