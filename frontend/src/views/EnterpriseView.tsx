import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type AssetView,
  type CertView,
  type EndpointSummary,
  type FirewallBlockView,
  type NetworkDevice,
  type SwitchBackupView,
  type TicketView,
} from "../api";
import { PageGuide } from "../components/PageGuide";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function EnterpriseView({
  sites,
  canConfigure,
  canManageInfra,
  canChangeEndpoints,
}: {
  sites: string[];
  canConfigure: boolean;
  canManageInfra: boolean;
  canChangeEndpoints: boolean;
}) {
  const defaultSite = sites[0] ?? "lab-a";
  const [tab, setTab] = useState<"tickets" | "assets" | "gateway" | "certs">("tickets");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const [tickets, setTickets] = useState<TicketView[]>([]);
  const [assets, setAssets] = useState<AssetView[]>([]);
  const [blocks, setBlocks] = useState<FirewallBlockView[]>([]);
  const [backups, setBackups] = useState<SwitchBackupView[]>([]);
  const [certs, setCerts] = useState<CertView[]>([]);
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [endpoints, setEndpoints] = useState<EndpointSummary[]>([]);
  const [diffText, setDiffText] = useState("");

  // Forms
  const [tForm, setTForm] = useState({
    title: "",
    department: "Radiology",
    priority: "normal" as "low" | "normal" | "high" | "critical",
    requester_name: "",
    endpoint_id: "",
  });
  const [aForm, setAForm] = useState({
    asset_tag: "",
    device_type: "pc" as "pc" | "server" | "switch" | "printer" | "ap",
    hostname: "",
    serial_number: "",
    room_location: "",
    department: "Radiology",
    assigned_user: "",
    warranty_expires_at: "",
  });
  const [fwForm, setFwForm] = useState({
    ip_address: "",
    mac_address: "",
    reason: "",
    gateway_host: "192.0.2.3",
  });
  const [bkDeviceId, setBkDeviceId] = useState("");
  const [bkText, setBkText] = useState("");
  const [printEpId, setPrintEpId] = useState("");
  const [certForm, setCertForm] = useState({ host: "192.0.2.10", port: 636 });

  const loadAll = useCallback(async () => {
    const [t, a, fw, bk, c, d, ep] = await Promise.all([
      api.tickets().catch(() => []),
      api.assets().catch(() => []),
      api.firewallBlocks().catch(() => []),
      api.switchBackups().catch(() => []),
      api.certs().catch(() => []),
      api.devices().catch(() => ({ items: [] })),
      api.endpoints().catch(() => ({ collector_ready: false, items: [] })),
    ]);
    setTickets(t);
    setAssets(a);
    setBlocks(fw);
    setBackups(bk);
    setCerts(c);
    setDevices(d.items);
    setEndpoints(ep.items);
    if (d.items[0]?.id) setBkDeviceId((cur) => cur || d.items[0].id);
    if (ep.items[0]?.id) setPrintEpId((cur) => cur || ep.items[0].id);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Helpdesk & Ops</h1>
          <p>
            IT ticketing, hardware asset & warranty labels, pfSense gateway blocks, switch config
            backups, print queue purge, SSL cert monitor, and DB backups.
          </p>
        </div>
        <div className="view-actions">
          {canConfigure && (
            <a className="btn ghost" href="/api/v1/ops/db-backup.json">
              Download DB backup
            </a>
          )}
        </div>
      </div>

      <PageGuide
        title="Helpdesk & Ops"
        summary="Daily IT department desk: track tickets, print asset labels, block rogue IPs at pfSense, back up switch configs, and watch SSL certs."
        steps={[
          { label: "IT Tickets", detail: "Log department support tickets linked to any PC, then mark In Progress or Resolved." },
          { label: "Assets & Labels", detail: "Record asset tags, rooms, and warranty dates; click Print Label for a barcode sticker." },
          { label: "Gateway & Switches", detail: "Block rogue IPs at pfSense (192.0.2.3), save/diff switch running configs, or purge stuck print queues." },
          { label: "SSL Certs & Backup", detail: "Monitor internal HTTPS/LDAPS certificate expiry dates and download full JSON backups." },
        ]}
      />

      <div className="control-tabs" role="tablist" aria-label="Helpdesk & Ops sections">
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "tickets"} onClick={() => setTab("tickets")}>
          IT Tickets ({tickets.filter((t) => t.status === "open").length} open)
        </button>
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "assets"} onClick={() => setTab("assets")}>
          Assets & Labels ({assets.length})
        </button>
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "gateway"} onClick={() => setTab("gateway")}>
          Gateway, Switches & Print
        </button>
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "certs"} onClick={() => setTab("certs")}>
          SSL Certs & Backup ({certs.length})
        </button>
      </div>

      {tab === "tickets" && (
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">IT Helpdesk Ticket Queue</h2>
            <span className="chip">{tickets.length}</span>
          </div>
          <div className="panel-body">
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setBusy(true);
                try {
                  await api.createTicket({
                    ...tForm,
                    endpoint_id: tForm.endpoint_id || null,
                    site: defaultSite,
                  });
                  setTForm({ ...tForm, title: "", requester_name: "" });
                  setTickets(await api.tickets());
                  setStatus("Ticket logged.");
                } catch (err) {
                  setStatus(describe(err));
                } finally {
                  setBusy(false);
                }
              }}
              style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
            >
              <input required placeholder="Issue summary" value={tForm.title} onChange={(e) => setTForm({ ...tForm, title: e.target.value })} style={{ flex: "1 1 180px" }} />
              <input required placeholder="Requester" value={tForm.requester_name} onChange={(e) => setTForm({ ...tForm, requester_name: e.target.value })} style={{ width: 130 }} />
              <input placeholder="Department" value={tForm.department} onChange={(e) => setTForm({ ...tForm, department: e.target.value })} style={{ width: 110 }} />
              <select value={tForm.priority} onChange={(e) => setTForm({ ...tForm, priority: e.target.value as "low" | "normal" | "high" | "critical" })}>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
              <button type="submit" className="btn tiny" disabled={busy}>Create ticket</button>
            </form>
            <ul className="rows">
              {tickets.length === 0 ? (
                <li className="empty">No tickets logged yet.</li>
              ) : (
                tickets.map((tk) => (
                  <li key={tk.id}>
                    <span className="row-main">
                      <strong>[{tk.priority}] {tk.title}</strong>
                      <small>{tk.department} · by {tk.requester_name}</small>
                    </span>
                    <span className="row-end" style={{ display: "flex", gap: 6 }}>
                      <span className={tk.status === "resolved" ? "chip ok" : tk.status === "open" ? "chip warn" : "chip"}>{tk.status}</span>
                      {tk.status !== "resolved" && (
                        <button
                          type="button"
                          className="btn ghost tiny"
                          onClick={async () => {
                            await api.updateTicket(tk.id, { status: "resolved" });
                            setTickets(await api.tickets());
                          }}
                        >
                          Resolve
                        </button>
                      )}
                    </span>
                  </li>
                ))
              )}
            </ul>
          </div>
        </section>
      )}

      {tab === "assets" && (
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">IT Assets, Rooms & Warranty Labels</h2>
            <span className="chip">{assets.length}</span>
          </div>
          <div className="panel-body">
            {canChangeEndpoints && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  setBusy(true);
                  try {
                    await api.createAsset({
                      ...aForm,
                      warranty_expires_at: aForm.warranty_expires_at ? `${aForm.warranty_expires_at}T00:00:00Z` : null,
                      site: defaultSite,
                    });
                    setAForm({ ...aForm, asset_tag: "", hostname: "", serial_number: "", room_location: "", assigned_user: "" });
                    setAssets(await api.assets());
                    setStatus("Asset registered.");
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
              >
                <input required placeholder="Tag (HOSP-PC-01)" value={aForm.asset_tag} onChange={(e) => setAForm({ ...aForm, asset_tag: e.target.value })} style={{ width: 125 }} />
                <input required placeholder="Hostname" value={aForm.hostname} onChange={(e) => setAForm({ ...aForm, hostname: e.target.value })} style={{ width: 120 }} />
                <input placeholder="Room / Floor" value={aForm.room_location} onChange={(e) => setAForm({ ...aForm, room_location: e.target.value })} style={{ width: 110 }} />
                <input placeholder="Serial #" value={aForm.serial_number} onChange={(e) => setAForm({ ...aForm, serial_number: e.target.value })} style={{ width: 110 }} />
                <input type="date" title="Warranty expiry" value={aForm.warranty_expires_at} onChange={(e) => setAForm({ ...aForm, warranty_expires_at: e.target.value })} />
                <button type="submit" className="btn tiny" disabled={busy}>Add asset</button>
              </form>
            )}
            <ul className="rows">
              {assets.map((a) => (
                <li key={a.id}>
                  <span className="row-main">
                    <strong>{a.asset_tag} · {a.hostname}</strong>
                    <small>{a.department} · Room {a.room_location ?? "—"} · SN {a.serial_number ?? "—"}</small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <a className="btn ghost tiny" href={`/api/v1/ops/assets/${encodeURIComponent(a.id)}/label.html`} target="_blank" rel="noreferrer">
                      Print label
                    </a>
                    {canChangeEndpoints && (
                      <button type="button" className="btn ghost tiny" onClick={async () => { await api.deleteAsset(a.id); setAssets(await api.assets()); }}>
                        Delete
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      {tab === "gateway" && (
        <div className="grid">
          <section className="panel">
            <div className="panel-head">
              <h2 className="panel-title">pfSense Gateway Blocklist (192.0.2.3)</h2>
              <span className="chip">{blocks.filter((b) => b.active).length} active</span>
            </div>
            <div className="panel-body">
              {canManageInfra && (
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    setBusy(true);
                    try {
                      await api.createFirewallBlock({
                        ip_address: fwForm.ip_address,
                        mac_address: fwForm.mac_address || null,
                        reason: fwForm.reason,
                        gateway_host: fwForm.gateway_host,
                        site: defaultSite,
                      });
                      setFwForm({ ...fwForm, ip_address: "", mac_address: "", reason: "" });
                      setBlocks(await api.firewallBlocks());
                      setStatus("IP/MAC added to gateway blocklist.");
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                  style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
                >
                  <input required placeholder="Rogue IP" value={fwForm.ip_address} onChange={(e) => setFwForm({ ...fwForm, ip_address: e.target.value })} style={{ width: 115 }} />
                  <input required minLength={4} placeholder="Reason" value={fwForm.reason} onChange={(e) => setFwForm({ ...fwForm, reason: e.target.value })} style={{ flex: 1 }} />
                  <button type="submit" className="btn tiny" disabled={busy}>Block IP</button>
                </form>
              )}
              <ul className="rows">
                {blocks.map((b) => (
                  <li key={b.id}>
                    <span className="row-main">
                      <strong>{b.ip_address}</strong>
                      <small>{b.reason} · via {b.gateway_host}</small>
                    </span>
                    <span className="row-end" style={{ display: "flex", gap: 6 }}>
                      <span className={b.active ? "chip crit" : "chip"}>{b.active ? "blocked" : "lifted"}</span>
                      {b.active && canManageInfra && (
                        <button type="button" className="btn ghost tiny" onClick={async () => { await api.unblockFirewall(b.id); setBlocks(await api.firewallBlocks()); }}>
                          Unblock
                        </button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2 className="panel-title">Switch Config Backups & Print Queue Purge</h2>
            </div>
            <div className="panel-body">
              {canConfigure && devices.length > 0 && (
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    setBusy(true);
                    try {
                      await api.createSwitchBackup(bkDeviceId, bkText);
                      setBkText("");
                      setBackups(await api.switchBackups());
                      setStatus("Switch config backup saved.");
                    } catch (err) {
                      setStatus(describe(err));
                    } finally {
                      setBusy(false);
                    }
                  }}
                  style={{ display: "grid", gap: 6, marginBottom: 12 }}
                >
                  <div style={{ display: "flex", gap: 6 }}>
                    <select value={bkDeviceId} onChange={(e) => setBkDeviceId(e.target.value)}>
                      {devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                    </select>
                    <button
                      type="button"
                      className="btn ghost tiny"
                      onClick={async () => {
                        try {
                          const r = await api.diffSwitchBackups(bkDeviceId);
                          setDiffText(r.diff);
                        } catch (err) {
                          setStatus(describe(err));
                        }
                      }}
                    >
                      View diff
                    </button>
                  </div>
                  <textarea rows={2} required placeholder="Paste running-config snapshot…" value={bkText} onChange={(e) => setBkText(e.target.value)} style={{ width: "100%", fontFamily: "monospace" }} />
                  <button type="submit" className="btn tiny" disabled={busy}>Save backup</button>
                </form>
              )}
              {diffText && <pre style={{ fontSize: 11, maxHeight: 140, overflow: "auto", padding: 8, background: "var(--well)" }}>{diffText}</pre>}
              {endpoints.length > 0 && (
                <div style={{ display: "flex", gap: 6, marginTop: 10, alignItems: "center" }}>
                  <select value={printEpId} onChange={(e) => setPrintEpId(e.target.value)}>
                    {endpoints.slice(0, 40).map((ep) => <option key={ep.id} value={ep.id}>{ep.hostname}</option>)}
                  </select>
                  <button
                    type="button"
                    className="btn ghost tiny"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        const r = await api.purgePrintQueue(printEpId);
                        setStatus(r.detail);
                      } catch (err) {
                        setStatus(describe(err));
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Purge Print Spooler
                  </button>
                </div>
              )}
              <ul className="rows" style={{ marginTop: 8 }}>
                {backups.map((b) => (
                  <li key={b.id}>
                    <span className="row-main">
                      <strong>{b.device_name}</strong>
                      <small>sha256:{b.sha256.slice(0, 12)} · by {b.captured_by}</small>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        </div>
      )}

      {tab === "certs" && (
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Internal SSL / LDAPS Certificate Expiry Monitor</h2>
            <span className="chip">{certs.length}</span>
          </div>
          <div className="panel-body">
            {canConfigure && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  setBusy(true);
                  try {
                    const created = await api.addCert(certForm.host, certForm.port, defaultSite);
                    await api.checkCert(created.id);
                    setCerts(await api.certs());
                    setStatus(`Checked certificate on ${certForm.host}:${certForm.port}.`);
                  } catch (err) {
                    setStatus(describe(err));
                  } finally {
                    setBusy(false);
                  }
                }}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
              >
                <input required placeholder="Host (192.0.2.10)" value={certForm.host} onChange={(e) => setCertForm({ ...certForm, host: e.target.value })} />
                <input type="number" required value={certForm.port} onChange={(e) => setCertForm({ ...certForm, port: Number(e.target.value) })} style={{ width: 90 }} />
                <button type="submit" className="btn tiny" disabled={busy}>Add & check</button>
              </form>
            )}
            <ul className="rows">
              {certs.map((c) => (
                <li key={c.id}>
                  <span className="row-main">
                    <strong>{c.host}:{c.port}</strong>
                    <small>{c.subject ?? c.last_error ?? "Not checked yet"}{c.days_remaining !== null ? ` · ${c.days_remaining}d remaining` : ""}</small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <span className={c.status === "ok" ? "chip ok" : c.status === "expiring" ? "chip warn" : "chip crit"}>{c.status}</span>
                    <button type="button" className="btn ghost tiny" onClick={async () => { await api.checkCert(c.id); setCerts(await api.certs()); }}>Check</button>
                    {canConfigure && (
                      <button type="button" className="btn ghost tiny" onClick={async () => { await api.deleteCert(c.id); setCerts(await api.certs()); }}>Delete</button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      {status && <p role="status" className="status">{status}</p>}
    </>
  );
}
