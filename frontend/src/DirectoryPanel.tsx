import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

import { ApiError, api, type DirectoryObject } from "./api";

const ROOT_KEY = "root";
const MAX_PAGES = 10;

function parentKey(parentId: string | null) {
  return parentId ?? ROOT_KEY;
}

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function DirectoryPanel() {
  const [childrenByParent, setChildrenByParent] = useState<Record<string, DirectoryObject[]>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [resetTarget, setResetTarget] = useState<DirectoryObject | null>(null);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [status, setStatus] = useState("");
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

  useEffect(() => {
    void loadChildren(null).catch((error) => setStatus(describe(error)));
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
                  setStatus("");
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
    <section aria-labelledby="directory-heading" className="panel">
      <h2 id="directory-heading">Directory</h2>
      <p>Only objects inside your assigned scope are listed.</p>
      <ul className="tree" aria-label="Directory tree">
        {(childrenByParent[ROOT_KEY] ?? []).map((node) => renderNode(node, 0))}
        {childrenByParent[ROOT_KEY]?.length === 0 && <li className="empty">No objects in scope</li>}
      </ul>
      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}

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
  );
}
