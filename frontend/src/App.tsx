import { useEffect, useState } from "react";

type CurrentUser = {
  display_name: string;
  role: string;
  scopes: string[];
};

type DirectoryObject = {
  id: string;
  object_type: "ou" | "user" | "computer";
  name: string;
};

function getCookie(name: string) {
  const prefix = `${name}=`;
  const cookie = document.cookie.split("; ").find((value) => value.startsWith(prefix));
  return cookie ? decodeURIComponent(cookie.slice(prefix.length)) : "";
}

export function App() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [directoryObjects, setDirectoryObjects] = useState<DirectoryObject[]>([]);

  async function loadSession() {
    const response = await fetch("/api/v1/auth/me", { credentials: "same-origin" });
    setUser(response.ok ? await response.json() : null);
    setLoading(false);
  }

  useEffect(() => {
    void loadSession().catch(() => {
      setMessage("API unavailable");
      setLoading(false);
    });
  }, []);

  async function signInLocally() {
    setMessage("");
    const response = await fetch("/api/v1/auth/dev-session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role: "platform_admin", scopes: ["fixture:local", "ou:pilot"] }),
    });
    if (!response.ok) {
      setMessage("Local fixture sign-in is unavailable");
      return;
    }
    await loadSession();
  }

  async function runFixtureJob() {
    setMessage("Submitting fixture job…");
    const response = await fetch("/api/v1/fixtures/jobs", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": getCookie("adnms_csrf"),
      },
      body: JSON.stringify({ payload: "browser-demo" }),
    });
    const body = await response.json();
    setMessage(response.ok ? `Job accepted: ${body.job_id}` : body.detail || "Job failed");
  }

  async function signOut() {
    const response = await fetch("/api/v1/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRF-Token": getCookie("adnms_csrf") },
    });
    if (response.ok) {
      setUser(null);
      setDirectoryObjects([]);
      setMessage("Signed out");
    }
  }

  async function browseDirectory() {
    setMessage("Loading directory…");
    const response = await fetch("/api/v1/ad/objects", { credentials: "same-origin" });
    const body = await response.json();
    if (!response.ok) {
      setMessage(body.detail || "Directory request failed");
      return;
    }
    setDirectoryObjects(body.items);
    setMessage(`${body.items.length} directory objects loaded`);
  }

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
              <button onClick={() => void browseDirectory()}>Browse AD fixture</button>
              <button onClick={() => void runFixtureJob()}>Run fixture job</button>
              <button className="secondary" onClick={() => void signOut()}>Sign out</button>
            </div>
            {directoryObjects.length > 0 && (
              <ul className="directory-list" aria-label="Directory objects">
                {directoryObjects.map((object) => (
                  <li key={object.id}>
                    <span>{object.object_type}</span>
                    {object.name}
                  </li>
                ))}
              </ul>
            )}
          </>
        ) : (
          <>
            <p>Sign in to access scoped operations.</p>
            <div className="actions">
              {import.meta.env.DEV && <button onClick={() => void signInLocally()}>Local fixture sign-in</button>}
              <a className="button secondary" href="/api/v1/auth/login">Organization sign-in</a>
            </div>
          </>
        )}
        {message && <p role="status" className="status">{message}</p>}
      </section>
    </main>
  );
}
