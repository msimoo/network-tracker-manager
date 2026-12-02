import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type BlacklistView,
  type BlacklistViolation,
  type DcHealthReport,
  type DirectoryObject,
  type EndpointSummary,
  type GpoPolicyView,
  type JitGrantView,
  type RunbookView,
  type ThreatSignal,
  type UsbWhitelistView,
} from "../api";
import { PageGuide } from "../components/PageGuide";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function SecurityView({
  canManageGpo,
  canConfigure,
  canPower,
  canControl,
}: {
  canManageGpo: boolean;
  canConfigure: boolean;
  canPower: boolean;
  canControl: boolean;
}) {
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const [signals, setSignals] = useState<ThreatSignal[]>([]);
  const [dcHealth, setDcHealth] = useState<DcHealthReport | null>(null);
  const [gpos, setGpos] = useState<GpoPolicyView[]>([]);
  const [runbooks, setRunbooks] = useState<RunbookView[]>([]);
  const [jitGrants, setJitGrants] = useState<JitGrantView[]>([]);
  const [blacklist, setBlacklist] = useState<BlacklistView[]>([]);
  const [violations, setViolations] = useState<BlacklistViolation[] | null>(null);
  const [usbList, setUsbList] = useState<UsbWhitelistView[]>([]);
  const [endpoints, setEndpoints] = useState<EndpointSummary[]>([]);
  const [ous, setOus] = useState<DirectoryObject[]>([]);
  const [linkOuByGpo, setLinkOuByGpo] = useState<Record<string, string>>({});

  // Forms
  const [gpoName, setGpoName] = useState("");
  const [gpoDesc, setGpoDesc] = useState("");
  const [rbForm, setRbForm] = useState({ name: "", description: "", script_body: "" });
  const [rbTargetId, setRbTargetId] = useState("");
  const [jitForm, setJitForm] = useState({
    endpoint_id: "",
    account: "",
    reason: "",
    duration_minutes: 60,
  });
  const [blForm, setBlForm] = useState({
    pattern: "",
    reason: "",
    severity: "critical" as "warning" | "critical",
  });
  const [usbForm, setUsbForm] = useState({ device_id: "", label: "" });

  const loadAll = useCallback(async () => {
    const [sig, dc, g, rb, jit, bl, usb, eps, rootObjs] = await Promise.all([
      api.threatSignals().catch(() => []),
      api.dcHealth().catch(() => null),
      api.gpos().catch(() => []),
      api.runbooks().catch(() => []),
      api.jitGrants().catch(() => []),
      api.blacklist().catch(() => []),
      api.usbWhitelist().catch(() => []),
      api.endpoints().catch(() => ({ collector_ready: false, items: [] })),
      api.listChildren(null).catch(() => ({ items: [], next_cursor: null })),
    ]);
    const collectedOus: DirectoryObject[] = [...rootObjs.items.filter((o) => o.object_type === "ou")];
    for (const root of rootObjs.items.filter((o) => o.object_type === "ou")) {
      const sub = await api.listChildren(root.id).catch(() => ({ items: [], next_cursor: null }));
      collectedOus.push(...sub.items.filter((o) => o.object_type === "ou"));
    }
    setOus(collectedOus);
    setSignals(sig);
    setDcHealth(dc);
    setGpos(g);
    setRunbooks(rb);
    setJitGrants(jit);
    setBlacklist(bl);
    setUsbList(usb);
    setEndpoints(eps.items);
    if (eps.items[0]?.id) {
      setRbTargetId((c) => c || eps.items[0].id);
      setJitForm((f) => (f.endpoint_id ? f : { ...f, endpoint_id: eps.items[0].id }));
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function addGpo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.createGpo(gpoName, gpoDesc);
      setGpoName("");
      setGpoDesc("");
      setGpos(await api.gpos());
      setStatus("GPO created.");
    } catch (err) {
      setStatus(describe(err));
    } finally {
      setBusy(false);
    }
  }

  async function addRunbook(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.createRunbook({ ...rbForm, requires_power: false });
      setRbForm({ name: "", description: "", script_body: "" });
      setRunbooks(await api.runbooks());
      setStatus("Allowlisted runbook saved.");
    } catch (err) {
      setStatus(describe(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Security & Policy</h1>
          <p>
            Domain Controller health, Group Policy links, allowlisted runbooks, Just-in-Time local
            admin grants, software blacklist, and threat signals.
          </p>
        </div>
      </div>

      <PageGuide
        title="Security & Policy"
        summary="Central hub for DC health, Group Policy linking, approved automation, and zero-trust compliance."
        steps={[
          { label: "Threat Signals & DC Health", detail: "Review locked accounts, quarantined PCs, blacklisted apps, and LDAPS/FSMO replication status." },
          { label: "GPO Explorer", detail: "Create GPOs, link them to an OU, and toggle Enabled or Enforced on each link." },
          { label: "Runbooks & JIT Admin", detail: "Save reusable PowerShell runbooks to run on PCs, or grant temporary local admin with auto-expiry." },
          { label: "Blacklist & USB Whitelist", detail: "Ban unauthorized apps (Scan fleet to find them) and whitelist approved USB hardware IDs." },
        ]}
      />

      {/* Threat Signals + DC Health */}
      <div className="grid">
        <section className="panel" aria-labelledby="threat-title">
          <div className="panel-head">
            <h2 className="panel-title" id="threat-title">
              AD threat & anomaly signals
            </h2>
            <span className={signals.length > 0 ? "chip warn" : "chip ok"}>{signals.length}</span>
          </div>
          <div className="panel-body">
            {signals.length === 0 ? (
              <p className="node-kind">No active threat or compliance anomalies detected.</p>
            ) : (
              <ul className="rows">
                {signals.map((sig) => (
                  <li key={sig.code}>
                    <span className="row-main">
                      <strong>{sig.title}</strong>
                      <small>{sig.detail}</small>
                    </span>
                    <span className="row-end">
                      <span
                        className={
                          sig.severity === "critical"
                            ? "chip crit"
                            : sig.severity === "warning"
                              ? "chip warn"
                              : "chip"
                        }
                      >
                        {sig.count}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>

        <section className="panel" aria-labelledby="dc-health-title">
          <div className="panel-head">
            <h2 className="panel-title" id="dc-health-title">
              Domain Controller health & replication
            </h2>
            {dcHealth && (
              <span className={dcHealth.ldaps_ok ? "chip ok" : "chip crit"}>
                {dcHealth.ldaps_ok ? "healthy" : "degraded"}
              </span>
            )}
          </div>
          <div className="panel-body">
            {dcHealth ? (
              <ul className="rows">
                <li>
                  <span className="row-main">
                    <strong>{dcHealth.dc_host}</strong>
                    <small>
                      LDAPS {dcHealth.ldaps_latency_ms ?? "?"} ms · NTP drift{" "}
                      {dcHealth.ntp_drift_ms} ms
                    </small>
                  </span>
                  <span className="chip">{dcHealth.mode}</span>
                </li>
                <li>
                  <span className="row-main">
                    <strong>Replication & SYSVOL</strong>
                    <small>
                      {dcHealth.replication_status} · {dcHealth.sysvol_status} ·{" "}
                      {dcHealth.dns_status}
                    </small>
                  </span>
                </li>
                <li>
                  <span className="row-main">
                    <strong>FSMO role holders</strong>
                    <small>
                      {Object.entries(dcHealth.fsmo_roles)
                        .map(([role, holder]) => `${role}: ${holder}`)
                        .join(" · ")}
                    </small>
                  </span>
                </li>
              </ul>
            ) : (
              <p className="node-kind">DC health unavailable.</p>
            )}
          </div>
        </section>
      </div>

      {/* GPO Explorer + Allowlisted Runbooks */}
      <div className="grid" style={{ marginTop: 18 }}>
        <section className="panel" aria-labelledby="gpo-title">
          <div className="panel-head">
            <h2 className="panel-title" id="gpo-title">
              GPO explorer & OU links
            </h2>
            <span className="chip">{gpos.length}</span>
          </div>
          <div className="panel-body">
            {canManageGpo && (
              <form
                onSubmit={(e) => void addGpo(e)}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
              >
                <input
                  required
                  placeholder="New GPO name"
                  value={gpoName}
                  onChange={(e) => setGpoName(e.target.value)}
                />
                <input
                  placeholder="Description"
                  value={gpoDesc}
                  onChange={(e) => setGpoDesc(e.target.value)}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Create GPO
                </button>
              </form>
            )}
            <ul className="rows">
              {gpos.length === 0 ? (
                <li className="empty">No GPOs tracked yet.</li>
              ) : (
                gpos.map((g) => (
                  <li key={g.id} style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span className="row-main">
                        <strong>{g.name}</strong>
                        <small>
                          {g.description ?? "No description"} · {g.links.length} OU link(s)
                        </small>
                      </span>
                      {canManageGpo && (
                        <span className="row-end">
                          <button
                            type="button"
                            className="btn ghost tiny"
                            onClick={async () => {
                              await api.deleteGpo(g.id);
                              setGpos(await api.gpos());
                            }}
                          >
                            Delete
                          </button>
                        </span>
                      )}
                    </div>
                    {g.links.map((lk) => (
                      <div
                        key={lk.id}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          paddingLeft: 12,
                          fontSize: 12,
                        }}
                      >
                        <span className="node-kind">OU: {lk.ou_name}</span>
                        <span className={lk.enabled ? "chip ok" : "chip"}>
                          {lk.enabled ? "enabled" : "disabled"}
                        </span>
                        {lk.enforced && <span className="chip warn">enforced</span>}
                        <span className="spacer" />
                        {canManageGpo && (
                          <>
                            <button
                              type="button"
                              className="btn ghost tiny"
                              onClick={async () => {
                                await api.updateGpoLink(lk.id, { enabled: !lk.enabled });
                                setGpos(await api.gpos());
                              }}
                            >
                              {lk.enabled ? "Disable" : "Enable"}
                            </button>
                            <button
                              type="button"
                              className="btn ghost tiny"
                              onClick={async () => {
                                await api.updateGpoLink(lk.id, { enforced: !lk.enforced });
                                setGpos(await api.gpos());
                              }}
                            >
                              {lk.enforced ? "Un-enforce" : "Enforce"}
                            </button>
                            <button
                              type="button"
                              className="btn ghost tiny"
                              onClick={async () => {
                                await api.deleteGpoLink(lk.id);
                                setGpos(await api.gpos());
                              }}
                            >
                              Unlink
                            </button>
                          </>
                        )}
                      </div>
                    ))}
                    {canManageGpo && ous.length > 0 && (
                      <div style={{ display: "flex", gap: 6, paddingLeft: 12 }}>
                        <select
                          aria-label={`Link ${g.name} to OU`}
                          value={linkOuByGpo[g.id] ?? ""}
                          onChange={(e) =>
                            setLinkOuByGpo({ ...linkOuByGpo, [g.id]: e.target.value })
                          }
                        >
                          <option value="">Link to OU…</option>
                          {ous.map((ou) => (
                            <option key={ou.id} value={ou.id}>
                              {ou.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className="btn ghost tiny"
                          disabled={busy || !linkOuByGpo[g.id]}
                          onClick={async () => {
                            try {
                              await api.linkGpo(g.id, linkOuByGpo[g.id]);
                              setGpos(await api.gpos());
                              setLinkOuByGpo({ ...linkOuByGpo, [g.id]: "" });
                              setStatus(`Linked ${g.name} to OU.`);
                            } catch (err) {
                              setStatus(describe(err));
                            }
                          }}
                        >
                          Link OU
                        </button>
                      </div>
                    )}
                  </li>
                ))
              )}
            </ul>
          </div>
        </section>

        <section className="panel" aria-labelledby="runbooks-title">
          <div className="panel-head">
            <h2 className="panel-title" id="runbooks-title">
              Allowlisted PowerShell runbooks
            </h2>
            <span className="chip">{runbooks.length}</span>
          </div>
          <div className="panel-body">
            {canConfigure && (
              <form
                onSubmit={(e) => void addRunbook(e)}
                style={{ display: "grid", gap: 6, marginBottom: 12 }}
              >
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    required
                    placeholder="Runbook name"
                    value={rbForm.name}
                    onChange={(e) => setRbForm({ ...rbForm, name: e.target.value })}
                  />
                  <input
                    required
                    placeholder="Description"
                    value={rbForm.description}
                    onChange={(e) => setRbForm({ ...rbForm, description: e.target.value })}
                  />
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    required
                    placeholder="PowerShell command (e.g. Clear-DnsClientCache)"
                    value={rbForm.script_body}
                    onChange={(e) => setRbForm({ ...rbForm, script_body: e.target.value })}
                    style={{ flex: 1 }}
                  />
                  <button type="submit" className="btn tiny" disabled={busy}>
                    Save
                  </button>
                </div>
              </form>
            )}
            {endpoints.length > 0 && runbooks.length > 0 && (
              <div style={{ marginBottom: 8 }}>
                <select
                  aria-label="Runbook target PC"
                  value={rbTargetId}
                  onChange={(e) => setRbTargetId(e.target.value)}
                >
                  {endpoints.map((ep) => (
                    <option key={ep.id} value={ep.id}>
                      Target: {ep.hostname}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <ul className="rows">
              {runbooks.map((rb) => (
                <li key={rb.id}>
                  <span className="row-main">
                    <strong>{rb.name}</strong>
                    <small>{rb.description}</small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    {canControl && rbTargetId && (
                      <button
                        type="button"
                        className="btn tiny"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            const r = await api.executeRunbook(rb.id, [rbTargetId]);
                            setStatus(
                              `Runbook ${rb.name}: ${r.succeeded} succeeded, ${r.failed} failed.`,
                            );
                          } catch (err) {
                            setStatus(describe(err));
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        Run
                      </button>
                    )}
                    {canConfigure && (
                      <button
                        type="button"
                        className="btn ghost tiny"
                        onClick={async () => {
                          await api.deleteRunbook(rb.id);
                          setRunbooks(await api.runbooks());
                        }}
                      >
                        Delete
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </div>

      {/* JIT Local Admin + Software Blacklist + USB Whitelist */}
      <div className="grid" style={{ marginTop: 18 }}>
        <section className="panel" aria-labelledby="jit-title">
          <div className="panel-head">
            <h2 className="panel-title" id="jit-title">
              Just-in-Time (JIT) local admin grants
            </h2>
            <span className="chip">{jitGrants.length}</span>
            <span className="spacer" />
            {canPower && (
              <button
                type="button"
                className="btn ghost tiny"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const r = await api.sweepJitGrants();
                    setStatus(`JIT sweep: ${r.revoked} expired grant(s) revoked.`);
                    setJitGrants(await api.jitGrants());
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Sweep expired
              </button>
            )}
          </div>
          <div className="panel-body">
            {canPower && endpoints.length > 0 && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  setBusy(true);
                  try {
                    await api.createJitGrant(jitForm);
                    setJitForm({ ...jitForm, account: "", reason: "" });
                    setJitGrants(await api.jitGrants());
                    setStatus("JIT local admin granted.");
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
              >
                <select
                  value={jitForm.endpoint_id}
                  onChange={(e) => setJitForm({ ...jitForm, endpoint_id: e.target.value })}
                >
                  {endpoints.map((ep) => (
                    <option key={ep.id} value={ep.id}>
                      {ep.hostname}
                    </option>
                  ))}
                </select>
                <input
                  required
                  placeholder="CORP\\user"
                  value={jitForm.account}
                  onChange={(e) => setJitForm({ ...jitForm, account: e.target.value })}
                  style={{ width: 110 }}
                />
                <input
                  required
                  minLength={5}
                  placeholder="Reason / ticket"
                  value={jitForm.reason}
                  onChange={(e) => setJitForm({ ...jitForm, reason: e.target.value })}
                  style={{ width: 130 }}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Grant (60m)
                </button>
              </form>
            )}
            <ul className="rows">
              {jitGrants.map((g) => (
                <li key={g.id}>
                  <span className="row-main">
                    <strong>{g.account}</strong>
                    <small>
                      {g.reason} · expires {new Date(g.expires_at).toLocaleTimeString()}
                    </small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <span className={g.state === "active" ? "chip warn" : "chip"}>{g.state}</span>
                    {g.state === "active" && canPower && (
                      <button
                        type="button"
                        className="btn ghost tiny"
                        onClick={async () => {
                          await api.revokeJitGrant(g.id);
                          setJitGrants(await api.jitGrants());
                        }}
                      >
                        Revoke
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="panel" aria-labelledby="bl-title">
          <div className="panel-head">
            <h2 className="panel-title" id="bl-title">
              Software blacklist & USB whitelist
            </h2>
            <span className="spacer" />
            <button
              type="button"
              className="btn ghost tiny"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  setViolations(await api.scanBlacklist());
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
            >
              Scan fleet
            </button>
          </div>
          <div className="panel-body">
            {canConfigure && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  await api.createBlacklistRule(blForm.pattern, blForm.reason, blForm.severity);
                  setBlForm({ ...blForm, pattern: "", reason: "" });
                  setBlacklist(await api.blacklist());
                }}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 10 }}
              >
                <input
                  required
                  placeholder="Banned app (e.g. AnyDesk)"
                  value={blForm.pattern}
                  onChange={(e) => setBlForm({ ...blForm, pattern: e.target.value })}
                />
                <input
                  required
                  placeholder="Reason"
                  value={blForm.reason}
                  onChange={(e) => setBlForm({ ...blForm, reason: e.target.value })}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Ban app
                </button>
              </form>
            )}
            <ul className="rows" style={{ marginBottom: 10 }}>
              {blacklist.map((r) => (
                <li key={r.id}>
                  <span className="row-main">
                    <strong>{r.pattern}</strong>
                    <small>{r.reason}</small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <span className={r.severity === "critical" ? "chip crit" : "chip warn"}>
                      {r.severity}
                    </span>
                    {canConfigure && (
                      <button
                        type="button"
                        className="btn ghost tiny"
                        onClick={async () => {
                          await api.deleteBlacklistRule(r.id);
                          setBlacklist(await api.blacklist());
                        }}
                      >
                        Delete
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            {violations !== null && (
              <p className="node-kind">
                Blacklist scan: {violations.length} violation(s) found across snapshots.
              </p>
            )}
            {canPower && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    await api.addUsbWhitelist(usbForm.device_id, usbForm.label);
                    setUsbForm({ device_id: "", label: "" });
                    setUsbList(await api.usbWhitelist());
                  } catch (err) {
                    setStatus(describe(err));
                  }
                }}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 }}
              >
                <input
                  required
                  placeholder="USB\\VID_1050&PID_0407"
                  value={usbForm.device_id}
                  onChange={(e) => setUsbForm({ ...usbForm, device_id: e.target.value })}
                />
                <input
                  required
                  placeholder="Label (YubiKey 5)"
                  value={usbForm.label}
                  onChange={(e) => setUsbForm({ ...usbForm, label: e.target.value })}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Allow USB ID
                </button>
              </form>
            )}
            {usbList.length > 0 && (
              <ul className="rows" style={{ marginTop: 8 }}>
                {usbList.map((u) => (
                  <li key={u.id}>
                    <span className="row-main">
                      <strong>{u.label}</strong>
                      <small>{u.device_id}</small>
                    </span>
                    {canPower && (
                      <span className="row-end">
                        <button
                          type="button"
                          className="btn ghost tiny"
                          onClick={async () => {
                            await api.deleteUsbWhitelist(u.id);
                            setUsbList(await api.usbWhitelist());
                          }}
                        >
                          Remove
                        </button>
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>

      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
