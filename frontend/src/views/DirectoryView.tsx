import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

import { ApiError, api, type DirectoryObject, type DirectorySummary } from "../api";

const ROOT_KEY = "root";
const MAX_PAGES = 10;

function parentKey(parentId: string | null) {
  return parentId ?? ROOT_KEY;
}

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function logon(value: string | null | undefined) {
  if (!value) {
    return "never signed in";
  }
  return `last logon ${new Date(value).toLocaleDateString()}`;
}

export function DirectoryView({ permissions }: { permissions: string[] }) {
  const [childrenByParent, setChildrenByParent] = useState<Record<string, DirectoryObject[]>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [resetTarget, setResetTarget] = useState<DirectoryObject | null>(null);
  const [moveTarget, setMoveTarget] = useState<DirectoryObject | null>(null);
  const [moveDestination, setMoveDestination] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [summary, setSummary] = useState<DirectorySummary | null>(null);

  const can = (permission: string) => permissions.includes(permission);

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

  useEffect(() => {
    void loadChildren(null).catch((error) => setStatus(describe(error)));
    void api.summary().then(setSummary).catch(() => setSummary(null));
  }, [loadChildren]);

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
        setStatus(describe(error));
      }
    }
  }

  async function unlockAccount(target: DirectoryObject) {
    setBusy(true);
    setStatus("");
    try {
      const result = await api.unlock(target.id);
      setStatus(
        result.detail_code === "already_unlocked"
          ? `${target.name} was already unlocked`
          : `${target.name} unlocked`,
      );
      await loadChildren(target.parent_id);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function enableAccount(target: DirectoryObject) {
    setBusy(true);
    setStatus("");
    try {
      const result = await api.enableUser(target.id);
      setStatus(
        result.detail_code === "already_enabled"
          ? `${target.name} was already enabled`
          : `${target.name} enabled`,
      );
      await loadChildren(target.parent_id);
    } catch (error) {
      setStatus(describe(error));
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
      setStatus("Passwords do not match");
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const result = await api.resetPassword(resetTarget.id, password);
      setStatus(
        `Password reset for ${resetTarget.name} · operation ${result.operation_id.slice(0, 8)}`,
      );
      setResetTarget(null);
      setPassword("");
      setConfirmation("");
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const destinations = Object.values(childrenByParent)
    .flat()
    .filter(
      (node) =>
        node.object_type === "ou" &&
        node.id !== moveTarget?.parent_id &&
        node.id !== moveTarget?.id,
    );

  async function submitMove(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!moveTarget || !moveDestination) {
      return;
    }
    const destination = destinations.find((item) => item.id === moveDestination);
    const previousParent = moveTarget.parent_id;
    setBusy(true);
    setStatus("");
    try {
      await api.moveUser(moveTarget.id, moveDestination, moveTarget.distinguished_name);
      setStatus(`Moved ${moveTarget.name} to ${destination?.name ?? "the selected OU"}`);
      setMoveTarget(null);
      setMoveDestination("");
      await loadChildren(previousParent);
      await loadChildren(moveDestination);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  function renderNode(node: DirectoryObject): ReactNode {
    const isOu = node.object_type === "ou";
    const isOpen = expanded.has(node.id);
    const children = childrenByParent[node.id];
    const disabled = node.object_type === "user" && node.enabled === false;
    return (
      <li key={node.id}>
        <div className="node">
          {isOu ? (
            <button
              type="button"
              className="tree-toggle"
              aria-expanded={isOpen}
              onClick={() => void toggleOu(node)}
            >
              <span className="caret" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="1.6">
                  {isOpen ? <path d="M2 4l3 3 3-3" /> : <path d="M4 2l3 3-3 3" />}
                </svg>
              </span>
              {node.name}
            </button>
          ) : (
            <span className="node-name">{node.name}</span>
          )}
          <span className="node-kind">{node.object_type}</span>
          {isOu && children && <span className="node-kind">{children.length} inside</span>}
          {node.object_type === "user" && (
            <span
              className={disabled ? "chip crit" : node.account_locked ? "chip warn" : "chip ok"}
            >
              {disabled ? "disabled" : node.account_locked ? "locked" : "active"}
            </span>
          )}
          {node.object_type === "user" && (
            <span className="node-kind">{logon(node.last_logon_at)}</span>
          )}
          {node.object_type === "user" && (
            <span className="node-actions">
              {disabled ? (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Enable ${node.name}`}
                  disabled={busy || !can("ad.user.enable")}
                  onClick={() => void enableAccount(node)}
                >
                  Enable
                </button>
              ) : (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Unlock ${node.name}`}
                  disabled={busy || !can("ad.user.unlock")}
                  onClick={() => void unlockAccount(node)}
                >
                  Unlock
                </button>
              )}
              <button
                type="button"
                className="btn ghost tiny"
                aria-label={`Reset password for ${node.name}`}
                disabled={busy || !can("ad.user.reset")}
                onClick={() => {
                  setResetTarget(node);
                  setPassword("");
                  setConfirmation("");
                  setStatus("");
                }}
              >
                Reset password
              </button>
              <button
                type="button"
                className="btn ghost tiny"
                aria-label={`Move ${node.name}`}
                disabled={busy || !can("ad.user.move")}
                onClick={() => {
                  setMoveTarget(node);
                  setMoveDestination("");
                  setStatus("");
                }}
              >
                Move
              </button>
            </span>
          )}
        </div>
        {isOu && isOpen && children && (
          <ul className="tree">
            {children.length === 0 ? <li className="empty">No objects in scope</li> : null}
            {children.map((child) => renderNode(child))}
          </ul>
        )}
      </li>
    );
  }

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Directory</h1>
          <p>Objects inside your assigned scope. Expand an OU to reach its accounts and computers.</p>
        </div>
      </div>

      <section className="panel" aria-labelledby="directory-title">
        <div className="panel-head">
          <h2 className="panel-title" id="directory-title">
            Scoped tree
          </h2>
          {summary && (
            <span className="chip">
              {summary.users} users · {summary.computers} computers
              {summary.locked_users > 0 ? ` · ${summary.locked_users} locked` : ""}
            </span>
          )}
        </div>
        <div className="panel-body">
          <ul className="tree" aria-label="Directory tree">
            {(childrenByParent[ROOT_KEY] ?? []).map((node) => renderNode(node))}
            {childrenByParent[ROOT_KEY]?.length === 0 && (
              <li className="empty">No objects in scope</li>
            )}
          </ul>

          {status && (
            <p role="status" className="status">
              {status}
            </p>
          )}

          {resetTarget && (
            <form
              className="form-panel"
              aria-label={`Reset password for ${resetTarget.name}`}
              onSubmit={(event) => void submitReset(event)}
            >
              <h3>Reset password</h3>
              <p className="target">{resetTarget.distinguished_name}</p>
              <label className="field">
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
              <label className="field">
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
              <p className="form-note">
                At least 12 characters with upper case, lower case, and a digit. The password is sent
                once and never stored.
              </p>
              <div className="form-actions">
                <button type="submit" className="btn" disabled={busy}>
                  Reset password
                </button>
                <button
                  type="button"
                  className="btn ghost"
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

          {moveTarget && (
            <form
              className="form-panel"
              aria-label={`Move ${moveTarget.name}`}
              onSubmit={(event) => void submitMove(event)}
            >
              <h3>Move account</h3>
              <p className="target">{moveTarget.distinguished_name}</p>
              <label className="field">
                Destination OU
                <select
                  value={moveDestination}
                  onChange={(event) => setMoveDestination(event.target.value)}
                  required
                >
                  <option value="">Select an organizational unit…</option>
                  {destinations.map((node) => (
                    <option key={node.id} value={node.id}>
                      {node.name}
                    </option>
                  ))}
                </select>
              </label>
              <p className="form-note">
                Only OUs already visible in your scope can be targets. The current DN is sent as a
                concurrency check.
              </p>
              <div className="form-actions">
                <button type="submit" className="btn" disabled={busy || !moveDestination}>
                  Move
                </button>
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => {
                    setMoveTarget(null);
                    setMoveDestination("");
                  }}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>
      </section>
    </>
  );
}
