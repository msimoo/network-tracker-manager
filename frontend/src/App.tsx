import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

import { ApiError, api, type CurrentUser, type DirectoryObject } from "./api";

const ROOT_KEY = "root";
const MAX_PAGES = 10;

function parentKey(parentId: string | null) {
  return parentId ?? ROOT_KEY;
}

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function App() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [childrenByParent, setChildrenByParent] = useState<Record<string, DirectoryObject[]>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [resetTarget, setResetTarget] = useState<DirectoryObject | null>(null);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);

  const loadChildren = useCallback(async (parentId: string | null) => {
    const items: DirectoryObject[] = [];
    let cursor: string | null = null;
    for (let page = 0; page < MAX_PAGES; page += 1) {
      const body = await api.listChildren(parentId, cursor);
      items.push(...body.items);
      cursor = body.next_cursor;
      if (!cursor) {
        break;
      }
    }
    setChildrenByParent((current) => ({ ...current, [parentKey(parentId)]: items }));
  }, []);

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
    if (!user) {
      return;
    }
    void loadChildren(null).catch((error) => setMessage(describe(error)));
  }, [user, loadChildren]);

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
      setChildrenByParent({});
      setExpanded(new Set());
      setResetTarget(null);
      setMessage("Signed out");
    } catch (error) {
      setMessage(describe(error));
    }
  }

  async function toggleOu(node: DirectoryObject) {
    if (expanded.has(node.id)) {
      setExpanded((current) => {
        const next = new Set(current);
        next.delete(node.id);
        return next;
      });
      return;
    }
    setExpanded((current) => new Set(current).add(node.id));
    if (!childrenByParent[node.id]) {
      try {
        await loadChildren(node.id);
      } catch (error) {
        setMessage(describe(error));
      }
    }
  }

  async function unlockAccount(target: DirectoryObject) {
    setBusy(true);
    setMessage("");
    try {
      const result = await api.unlock(target.id);
      setMessage(
        result.detail_code === "already_unlocked"
          ? `${target.name} was already unlocked`
          : `${target.name} unlocked`,
      );
      await loadChildren(target.parent_id);
    } catch (error) {
      setMessage(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function submitReset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!resetTarget) {
      return;
    }
    if (password !== confirmation) {
      setMessage("Passwords do not match");
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      const result = await api.resetPassword(resetTarget.id, password);
      setMessage(`Password reset for ${resetTarget.name} · operation ${result.operation_id.slice(0, 8)}`);
      setResetTarget(null);
      setPassword("");
      setConfirmation("");
    } catch (error) {
      setMessage(describe(error));
    } finally {
      setBusy(false);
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

  function renderNode(node: DirectoryObject, depth: number): ReactNode {
    const isOu = node.object_type === "ou";
    const isOpen = expanded.has(node.id);
    const children = childrenByParent[node.id];
    return (
      <li key={node.id}>
        <div className="node" style={{ paddingLeft: `${depth * 18}px` }}>
          {isOu ? (
            <button
              type="button"
              className="tree-toggle"
              aria-expanded={isOpen}
              onClick={() => void toggleOu(node)}
            >
              <span aria-hidden="true">{isOpen ? "▾" : "▸"}</span> {node.name}
            </button>
          ) : (
            <span className="node-name">{node.name}</span>
          )}
          <span className="node-type">{node.object_type}</span>
          {node.object_type === "user" && (
            <span className={node.account_locked ? "badge locked" : "badge"}>
              {node.account_locked ? "Locked" : "Active"}
            </span>
          )}
          {node.object_type === "user" && (
            <span className="row-actions">
              <button
                type="button"
                className="secondary small"
                aria-label={`Unlock ${node.name}`}
                disabled={busy}
                onClick={() => void unlockAccount(node)}
              >
                Unlock
              </button>
              <button
                type="button"
                className="secondary small"
                aria-label={`Reset password for ${node.name}`}
                disabled={busy}
                onClick={() => {
                  setResetTarget(node);
                  setPassword("");
                  setConfirmation("");
                  setMessage("");
                }}
              >
                Reset password
              </button>
            </span>
          )}
        </div>
        {isOu && isOpen && children && (
          <ul className="tree">
            {children.length === 0 ? <li className="empty">No objects in scope</li> : null}
            {children.map((child) => renderNode(child, depth + 1))}
          </ul>
        )}
      </li>
    );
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

      {user && (
        <section aria-labelledby="directory-heading" className="directory">
          <h2 id="directory-heading">Directory</h2>
          <p>Only objects inside your assigned scope are listed.</p>
          <ul className="tree" aria-label="Directory tree">
            {(childrenByParent[ROOT_KEY] ?? []).map((node) => renderNode(node, 0))}
            {childrenByParent[ROOT_KEY]?.length === 0 && <li className="empty">No objects in scope</li>}
          </ul>

          {resetTarget && (
            <form
              className="reset-form"
              aria-label={`Reset password for ${resetTarget.name}`}
              onSubmit={(event) => void submitReset(event)}
            >
              <h3>Reset password</h3>
              <p>{resetTarget.distinguished_name}</p>
              <label>
                New password
                <input
                  type="password"
                  name="new_password"
                  autoComplete="new-password"
                  minLength={12}
                  required
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </label>
              <label>
                Confirm password
                <input
                  type="password"
                  name="confirm_password"
                  autoComplete="new-password"
                  minLength={12}
                  required
                  value={confirmation}
                  onChange={(event) => setConfirmation(event.target.value)}
                />
              </label>
              <p className="hint">
                At least 12 characters with upper case, lower case, and a digit. The password is sent once
                and never stored.
              </p>
              <div className="actions">
                <button type="submit" disabled={busy}>
                  Reset password
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => {
                    setResetTarget(null);
                    setPassword("");
                    setConfirmation("");
                  }}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </section>
      )}
    </main>
  );
}
