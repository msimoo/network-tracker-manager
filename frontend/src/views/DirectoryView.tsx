import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

import {
  ApiError,
  api,
  type BulkImportResponse,
  type DirectoryObject,
  type DirectorySummary,
  type LapsResponse,
} from "../api";
import { PageGuide } from "../components/PageGuide";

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
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<DirectoryObject[] | null>(null);
  const [creatingUser, setCreatingUser] = useState(false);
  const [newUser, setNewUser] = useState({
    parent_ou_id: "",
    given_name: "",
    surname: "",
    sam_account_name: "",
    password: "",
  });
  const [groupTarget, setGroupTarget] = useState<DirectoryObject | null>(null);
  const [memberGroups, setMemberGroups] = useState<DirectoryObject[]>([]);
  const [allGroups, setAllGroups] = useState<DirectoryObject[]>([]);
  const [selectedGroupId, setSelectedGroupId] = useState("");
  const [profileTarget, setProfileTarget] = useState<DirectoryObject | null>(null);
  const [profileForm, setProfileForm] = useState({
    title: "",
    department: "",
    telephone_number: "",
    allowed_workstations: "",
    expires_at: "",
  });
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkOuId, setBulkOuId] = useState("");
  const [bulkCsv, setBulkCsv] = useState(
    "given_name,surname,sam_account_name,password,title,department\n",
  );
  const [bulkResult, setBulkResult] = useState<BulkImportResponse | null>(null);
  const [lapsTarget, setLapsTarget] = useState<DirectoryObject | null>(null);
  const [lapsReason, setLapsReason] = useState("");
  const [lapsResult, setLapsResult] = useState<LapsResponse | null>(null);
  const [containerOpen, setContainerOpen] = useState(false);
  const [containerKind, setContainerKind] = useState<"ou" | "group">("group");
  const [containerParent, setContainerParent] = useState("");
  const [containerName, setContainerName] = useState("");
  const [viewingGroup, setViewingGroup] = useState<DirectoryObject | null>(null);
  const [groupMemberList, setGroupMemberList] = useState<DirectoryObject[]>([]);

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
      if (moveTarget.object_type === "computer") {
        await api.moveComputer(moveTarget.id, moveDestination, moveTarget.distinguished_name);
      } else {
        await api.moveUser(moveTarget.id, moveDestination, moveTarget.distinguished_name);
      }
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

  async function disableAccount(target: DirectoryObject) {
    setBusy(true);
    setStatus("");
    try {
      if (target.object_type === "computer") {
        const result = await api.disableComputer(target.id);
        setStatus(
          result.detail_code === "already_disabled"
            ? `${target.name} was already disabled`
            : `${target.name} disabled`,
        );
      } else {
        const result = await api.disableUser(target.id);
        setStatus(
          result.detail_code === "already_disabled"
            ? `${target.name} was already disabled`
            : `${target.name} disabled`,
        );
      }
      await loadChildren(target.parent_id);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function enableComputerAccount(target: DirectoryObject) {
    setBusy(true);
    setStatus("");
    try {
      const result = await api.enableComputer(target.id);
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

  async function runSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const q = searchQuery.trim();
    if (!q) {
      setSearchResults(null);
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const page = await api.searchDirectory(q);
      setSearchResults(page.items);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function submitCreateUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const created = await api.createUser({
        parent_ou_id: newUser.parent_ou_id,
        given_name: newUser.given_name.trim(),
        surname: newUser.surname.trim(),
        sam_account_name: newUser.sam_account_name.trim(),
        password: newUser.password,
      });
      setStatus(`Created user ${created.name} (${created.sam_account_name ?? ""})`);
      setCreatingUser(false);
      setNewUser({
        parent_ou_id: "",
        given_name: "",
        surname: "",
        sam_account_name: "",
        password: "",
      });
      await loadChildren(created.parent_id);
      void api.summary().then(setSummary).catch(() => undefined);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function openGroups(target: DirectoryObject) {
    setGroupTarget(target);
    setSelectedGroupId("");
    setStatus("");
    try {
      const [current, available] = await Promise.all([api.userGroups(target.id), api.groups()]);
      setMemberGroups(current.items);
      setAllGroups(available.items);
    } catch (error) {
      setStatus(describe(error));
    }
  }

  async function addToGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!groupTarget || !selectedGroupId) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      await api.addGroupMember(selectedGroupId, groupTarget.id);
      const current = await api.userGroups(groupTarget.id);
      setMemberGroups(current.items);
      setSelectedGroupId("");
      setStatus(`Added ${groupTarget.name} to group`);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function removeFromGroup(group: DirectoryObject) {
    if (!groupTarget) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      await api.removeGroupMember(group.id, groupTarget.id);
      const current = await api.userGroups(groupTarget.id);
      setMemberGroups(current.items);
      setStatus(`Removed ${groupTarget.name} from ${group.name}`);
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
              {can("ad.group.manage") && (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Groups for ${node.name}`}
                  disabled={busy}
                  onClick={() => void openGroups(node)}
                >
                  Groups
                </button>
              )}
              {can("ad.user.create") && (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Edit profile for ${node.name}`}
                  disabled={busy}
                  onClick={() => {
                    setProfileTarget(node);
                    setProfileForm({
                      title: node.title ?? "",
                      department: node.department ?? "",
                      telephone_number: node.telephone_number ?? "",
                      allowed_workstations: node.allowed_workstations ?? "",
                      expires_at: node.account_expires_at ? node.account_expires_at.slice(0, 10) : "",
                    });
                    setStatus("");
                  }}
                >
                  Profile
                </button>
              )}
              {can("ad.user.reset") && (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Force password change for ${node.name}`}
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      await api.forcePasswordChange(node.id);
                      setStatus(`${node.name} must change password at next logon.`);
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Force pwd change
                </button>
              )}
              {!disabled && can("ad.user.disable") && (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Disable ${node.name}`}
                  disabled={busy}
                  onClick={() => void disableAccount(node)}
                >
                  Disable
                </button>
              )}
            </span>
          )}
          {node.object_type === "computer" && can("ad.computer.manage") && (
            <span className="node-actions">
              {node.enabled === false ? (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Enable ${node.name}`}
                  disabled={busy}
                  onClick={() => void enableComputerAccount(node)}
                >
                  Enable
                </button>
              ) : (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`Disable ${node.name}`}
                  disabled={busy}
                  onClick={() => void disableAccount(node)}
                >
                  Disable
                </button>
              )}
              <button
                type="button"
                className="btn ghost tiny"
                aria-label={`Move ${node.name}`}
                disabled={busy}
                onClick={() => {
                  setMoveTarget(node);
                  setMoveDestination("");
                  setStatus("");
                }}
              >
                Move
              </button>
              {can("ad.laps.read") && (
                <button
                  type="button"
                  className="btn ghost tiny"
                  aria-label={`LAPS for ${node.name}`}
                  disabled={busy}
                  onClick={() => {
                    setLapsTarget(node);
                    setLapsReason("");
                    setLapsResult(null);
                  }}
                >
                  LAPS
                </button>
              )}
            </span>
          )}
          {node.object_type === "group" && (
            <span className="node-actions">
              {node.protected && <span className="chip warn">protected</span>}
              <button
                type="button"
                className="btn ghost tiny"
                onClick={async () => {
                  setViewingGroup(node);
                  try {
                    const res = await api.groupMembers(node.id);
                    setGroupMemberList(res.items);
                  } catch (err) {
                    setStatus(describe(err));
                  }
                }}
              >
                Members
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

  const allOus = Object.values(childrenByParent)
    .flat()
    .filter((node) => node.object_type === "ou");

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Directory</h1>
          <p>Objects inside your assigned scope. Expand an OU or search across users, computers, and groups.</p>
        </div>
        <div className="view-actions">
          {can("ad.group.manage") && (
            <button
              type="button"
              className="btn ghost"
              onClick={() => setContainerOpen((current) => !current)}
            >
              {containerOpen ? "Close OU/Group" : "New OU / Group"}
            </button>
          )}
          {can("ad.user.create") && (
            <>
              <button
                type="button"
                className="btn ghost"
                onClick={() => {
                  setBulkOpen((current) => !current);
                  setBulkResult(null);
                }}
              >
                {bulkOpen ? "Close CSV" : "Bulk CSV import"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setCreatingUser((current) => !current);
                  setStatus("");
                }}
              >
                {creatingUser ? "Close" : "New user"}
              </button>
            </>
          )}
        </div>
      </div>

      <PageGuide
        title="Directory"
        summary="Manage Active Directory OUs, users, security groups, and computer accounts in your assigned scope."
        steps={[
          { label: "Browse or search", detail: "Expand an OU in the tree or use the search bar to find any user, PC, or group." },
          { label: "User controls", detail: "Unlock, reset or force password change, edit profile/workstation limits, set expiration, or manage groups." },
          { label: "Create & bulk import", detail: "Use New user, Bulk CSV import (with Dry Run), or New OU / Group at the top right." },
          { label: "Computers & LAPS", detail: "Enable, disable, move domain PCs between OUs, or retrieve audited Windows LAPS passwords." },
        ]}
      />

      {containerOpen && (
        <form
          className="form-panel"
          aria-label="Create OU or Security Group"
          style={{ marginBottom: 18 }}
          onSubmit={async (event) => {
            event.preventDefault();
            setBusy(true);
            try {
              if (containerKind === "ou") {
                await api.createOu(containerParent, containerName.trim());
                setStatus(`Created OU ${containerName.trim()}.`);
              } else {
                await api.createGroup(containerParent, containerName.trim());
                setStatus(`Created security group ${containerName.trim()}.`);
              }
              setContainerName("");
              setContainerOpen(false);
              await loadChildren(containerParent);
            } catch (err) {
              setStatus(describe(err));
            } finally {
              setBusy(false);
            }
          }}
        >
          <h3>Create Organizational Unit or Security Group</h3>
          <div style={{ display: "grid", gridTemplateColumns: "140px 1fr 1fr", gap: 10 }}>
            <label className="field">
              Type
              <select
                value={containerKind}
                onChange={(e) => setContainerKind(e.target.value as "ou" | "group")}
              >
                <option value="group">Security Group</option>
                <option value="ou">Organizational Unit</option>
              </select>
            </label>
            <label className="field">
              Parent OU
              <select
                required
                value={containerParent}
                onChange={(e) => setContainerParent(e.target.value)}
              >
                <option value="">Select parent OU…</option>
                {allOus.map((ou) => (
                  <option key={ou.id} value={ou.id}>
                    {ou.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Name
              <input
                required
                placeholder="VPN Users or Contractors"
                value={containerName}
                onChange={(e) => setContainerName(e.target.value)}
              />
            </label>
          </div>
          <div className="form-actions">
            <button type="submit" className="btn tiny" disabled={busy}>
              Create
            </button>
            <button
              type="button"
              className="btn ghost tiny"
              onClick={() => setContainerOpen(false)}
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {bulkOpen && (
        <section className="form-panel" aria-label="Bulk CSV user import" style={{ marginBottom: 18 }}>
          <h3>Bulk CSV user import</h3>
          <label className="field">
            Target OU
            <select value={bulkOuId} onChange={(e) => setBulkOuId(e.target.value)} required>
              <option value="">Select an organizational unit…</option>
              {allOus.map((ou) => (
                <option key={ou.id} value={ou.id}>
                  {ou.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            CSV rows
            <textarea
              rows={4}
              value={bulkCsv}
              onChange={(e) => setBulkCsv(e.target.value)}
              style={{ width: "100%", fontFamily: "monospace" }}
            />
          </label>
          <div className="form-actions">
            <button
              type="button"
              className="btn ghost tiny"
              disabled={busy || !bulkOuId}
              onClick={async () => {
                setBusy(true);
                try {
                  setBulkResult(await api.bulkImportUsers(bulkOuId, bulkCsv, true));
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
            >
              Dry run
            </button>
            <button
              type="button"
              className="btn tiny"
              disabled={busy || !bulkOuId}
              onClick={async () => {
                setBusy(true);
                try {
                  const res = await api.bulkImportUsers(bulkOuId, bulkCsv, false);
                  setBulkResult(res);
                  setStatus(`Imported ${res.succeeded} user(s), ${res.rejected} rejected.`);
                  await loadChildren(bulkOuId);
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
            >
              Import users
            </button>
          </div>
          {bulkResult && (
            <p className="node-kind" style={{ marginTop: 8 }}>
              {bulkResult.dry_run ? "Dry run" : "Executed"}: {bulkResult.succeeded} valid/created,{" "}
              {bulkResult.rejected} rejected.
            </p>
          )}
        </section>
      )}

      {creatingUser && (
        <form
          className="form-panel"
          aria-label="Create AD user"
          onSubmit={(event) => void submitCreateUser(event)}
          style={{ marginBottom: 18 }}
        >
          <h3>Create Active Directory user</h3>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <label className="field">
              First name
              <input
                required
                value={newUser.given_name}
                onChange={(event) => setNewUser({ ...newUser, given_name: event.target.value })}
              />
            </label>
            <label className="field">
              Last name
              <input
                required
                value={newUser.surname}
                onChange={(event) => setNewUser({ ...newUser, surname: event.target.value })}
              />
            </label>
            <label className="field">
              Logon name (sAMAccountName)
              <input
                required
                placeholder="jdoe"
                value={newUser.sam_account_name}
                onChange={(event) =>
                  setNewUser({ ...newUser, sam_account_name: event.target.value })
                }
              />
            </label>
            <label className="field">
              Target OU
              <select
                required
                value={newUser.parent_ou_id}
                onChange={(event) => setNewUser({ ...newUser, parent_ou_id: event.target.value })}
              >
                <option value="">Select an organizational unit…</option>
                {allOus.map((ou) => (
                  <option key={ou.id} value={ou.id}>
                    {ou.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="field">
            Initial password
            <input
              type="password"
              required
              minLength={12}
              autoComplete="new-password"
              value={newUser.password}
              onChange={(event) => setNewUser({ ...newUser, password: event.target.value })}
            />
          </label>
          <p className="form-note">
            Minimum 12 characters with upper case, lower case, and a digit. User must change at next
            logon.
          </p>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy}>
              Create user
            </button>
            <button type="button" className="btn ghost" onClick={() => setCreatingUser(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}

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
          <span className="spacer" />
          <form
            onSubmit={(event) => void runSearch(event)}
            style={{ display: "flex", gap: 6, alignItems: "center" }}
          >
            <input
              type="search"
              aria-label="Search directory"
              placeholder="Search users, PCs, groups…"
              value={searchQuery}
              onChange={(event) => {
                setSearchQuery(event.target.value);
                if (!event.target.value.trim()) {
                  setSearchResults(null);
                }
              }}
            />
            <button type="submit" className="btn ghost tiny" disabled={busy}>
              Search
            </button>
            {searchResults !== null && (
              <button
                type="button"
                className="btn ghost tiny"
                onClick={() => {
                  setSearchQuery("");
                  setSearchResults(null);
                }}
              >
                Clear
              </button>
            )}
          </form>
        </div>
        <div className="panel-body">
          {searchResults !== null ? (
            <ul className="tree" aria-label="Search results">
              {searchResults.length === 0 ? (
                <li className="empty">No matching objects in scope</li>
              ) : (
                searchResults.map((node) => renderNode(node))
              )}
            </ul>
          ) : (
            <ul className="tree" aria-label="Directory tree">
              {(childrenByParent[ROOT_KEY] ?? []).map((node) => renderNode(node))}
              {childrenByParent[ROOT_KEY]?.length === 0 && (
                <li className="empty">No objects in scope</li>
              )}
            </ul>
          )}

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
          {profileTarget && (
            <form
              className="form-panel"
              aria-label={`Edit profile for ${profileTarget.name}`}
              onSubmit={async (event) => {
                event.preventDefault();
                setBusy(true);
                try {
                  await api.updateUserProfile(profileTarget.id, {
                    title: profileForm.title.trim() || null,
                    department: profileForm.department.trim() || null,
                    telephone_number: profileForm.telephone_number.trim() || null,
                    allowed_workstations: profileForm.allowed_workstations.trim() || null,
                  });
                  if (can("ad.user.disable")) {
                    await api.setUserExpiration(
                      profileTarget.id,
                      profileForm.expires_at ? `${profileForm.expires_at}T23:59:59Z` : null,
                    );
                  }
                  setStatus(`Updated profile for ${profileTarget.name}.`);
                  setProfileTarget(null);
                  await loadChildren(profileTarget.parent_id);
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
            >
              <h3>Profile & restrictions — {profileTarget.name}</h3>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <label className="field">
                  Title
                  <input
                    value={profileForm.title}
                    onChange={(e) => setProfileForm({ ...profileForm, title: e.target.value })}
                  />
                </label>
                <label className="field">
                  Department
                  <input
                    value={profileForm.department}
                    onChange={(e) => setProfileForm({ ...profileForm, department: e.target.value })}
                  />
                </label>
                <label className="field">
                  Telephone
                  <input
                    value={profileForm.telephone_number}
                    onChange={(e) =>
                      setProfileForm({ ...profileForm, telephone_number: e.target.value })
                    }
                  />
                </label>
                <label className="field">
                  Allowed workstations (comma-separated)
                  <input
                    placeholder="LAB-CLIENT-01,LAB-CLIENT-02"
                    value={profileForm.allowed_workstations}
                    onChange={(e) =>
                      setProfileForm({ ...profileForm, allowed_workstations: e.target.value })
                    }
                  />
                </label>
                <label className="field">
                  Account expiration date (blank = never)
                  <input
                    type="date"
                    value={profileForm.expires_at}
                    onChange={(e) => setProfileForm({ ...profileForm, expires_at: e.target.value })}
                  />
                </label>
              </div>
              <div className="form-actions">
                <button type="submit" className="btn tiny" disabled={busy}>
                  Save profile
                </button>
                <button
                  type="button"
                  className="btn ghost tiny"
                  onClick={() => setProfileTarget(null)}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}

          {lapsTarget && (
            <div className="form-panel" aria-label={`LAPS password for ${lapsTarget.name}`}>
              <h3>Windows LAPS — {lapsTarget.name}</h3>
              <form
                onSubmit={async (event) => {
                  event.preventDefault();
                  setBusy(true);
                  try {
                    setLapsResult(await api.retrieveLaps(lapsTarget.id, lapsReason));
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
                style={{ display: "flex", gap: 8, alignItems: "center" }}
              >
                <input
                  required
                  minLength={5}
                  placeholder="Ticket / reason (audited)"
                  value={lapsReason}
                  onChange={(e) => setLapsReason(e.target.value)}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Retrieve password
                </button>
                <button
                  type="button"
                  className="btn ghost tiny"
                  onClick={() => {
                    setLapsTarget(null);
                    setLapsResult(null);
                  }}
                >
                  Close
                </button>
              </form>
              {lapsResult && (
                <p className="status" style={{ marginTop: 10 }}>
                  Account: <strong>{lapsResult.account_name}</strong> · Password:{" "}
                  <code>{lapsResult.password}</code>
                </p>
              )}
            </div>
          )}

          {viewingGroup && (
            <div className="form-panel" aria-label={`Members of ${viewingGroup.name}`}>
              <h3>Group members — {viewingGroup.name}</h3>
              {groupMemberList.length === 0 ? (
                <p className="node-kind">No members in this group.</p>
              ) : (
                <ul className="rows" style={{ marginBottom: 10 }}>
                  {groupMemberList.map((m) => (
                    <li key={m.id}>
                      <span className="row-main">
                        <strong>{m.name}</strong>
                        <small>{m.distinguished_name}</small>
                      </span>
                      <span className="chip">{m.object_type}</span>
                    </li>
                  ))}
                </ul>
              )}
              <button
                type="button"
                className="btn ghost tiny"
                onClick={() => setViewingGroup(null)}
              >
                Close
              </button>
            </div>
          )}

          {groupTarget && (
            <div className="form-panel" aria-label={`Groups for ${groupTarget.name}`}>
              <h3>Group memberships — {groupTarget.name}</h3>
              <p className="target">{groupTarget.distinguished_name}</p>
              {memberGroups.length === 0 ? (
                <p className="node-kind">No scoped group memberships.</p>
              ) : (
                <ul className="rows" style={{ marginBottom: 12 }}>
                  {memberGroups.map((group) => (
                    <li key={group.id}>
                      <span className="row-main">
                        <strong>{group.name}</strong>
                        <small>{group.distinguished_name}</small>
                      </span>
                      <span className="row-end">
                        {group.protected ? (
                          <span className="chip warn">protected</span>
                        ) : (
                          <button
                            type="button"
                            className="btn ghost tiny"
                            disabled={busy}
                            onClick={() => void removeFromGroup(group)}
                          >
                            Remove
                          </button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              <form
                onSubmit={(event) => void addToGroup(event)}
                style={{ display: "flex", gap: 8, alignItems: "center" }}
              >
                <select
                  aria-label="Add to group"
                  value={selectedGroupId}
                  onChange={(event) => setSelectedGroupId(event.target.value)}
                >
                  <option value="">Select a group to add…</option>
                  {allGroups
                    .filter((g) => !g.protected && !memberGroups.some((m) => m.id === g.id))
                    .map((group) => (
                      <option key={group.id} value={group.id}>
                        {group.name}
                      </option>
                    ))}
                </select>
                <button type="submit" className="btn tiny" disabled={busy || !selectedGroupId}>
                  Add
                </button>
                <button
                  type="button"
                  className="btn ghost tiny"
                  onClick={() => setGroupTarget(null)}
                >
                  Close
                </button>
              </form>
            </div>
          )}
        </div>
      </section>
    </>
  );
}
