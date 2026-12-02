import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type AssetView,
  type CloudSyncView,
  type EdrIncidentView,
  type NetflowView,
  type PatchView,
  type RemoteSessionView,
  type SshHostView,
  type SwitchPortView,
  type WifiApView,
  type WorkflowRunView,
} from "../api";
import { PageGuide } from "../components/PageGuide";

type Props = {
  sites: string[];
  onOpenNoc: () => void;
};

type TabId = "endpoints" | "network" | "identity" | "wifi";

export function AdvancedOpsView({ sites, onOpenNoc }: Props) {
  const defaultSite = sites[0] ?? "lab-a";
  const [tab, setTab] = useState<TabId>("endpoints");
  const [notice, setNotice] = useState("");

  // Tab 1: Web-RDP, Patches, SSH
  const [remHost, setRemHost] = useState("192.0.2.10");
  const [remProto, setRemProto] = useState<"rdp" | "vnc" | "ssh">("rdp");
  const [remGw, setRemGw] = useState("");
  const [remSession, setRemSession] = useState<RemoteSessionView | null>(null);
  const [patches, setPatches] = useState<PatchView[]>([]);
  const [sshHosts, setSshHosts] = useState<SshHostView[]>([]);
  const [sshName, setSshName] = useState("LAB-NAS-LINUX");
  const [sshIp, setSshIp] = useState("192.0.2.15");
  const [sshOs, setSshOs] = useState<"linux" | "macos" | "freebsd">("linux");

  // Tab 2: VLAN/802.1X, NetFlow, EDR
  const [ports, setPorts] = useState<SwitchPortView[]>([]);
  const [vlanPortId, setVlanPortId] = useState("");
  const [vlanId, setVlanId] = useState(20);
  const [dot1x, setDot1x] = useState<"auto" | "force-authorized" | "mab" | "disabled">("auto");
  const [flows, setFlows] = useState<NetflowView[]>([]);
  const [edr, setEdr] = useState<EdrIncidentView[]>([]);
  const [edrHost, setEdrHost] = useState("ER-PC-01");
  const [edrThreat, setEdrThreat] = useState("Ransomware.Behavior.SuspiciousEncrypt");

  // Tab 3: Onboarding/Offboarding, Entra/Intune, Warranty
  const [workflows, setWorkflows] = useState<WorkflowRunView[]>([]);
  const [wfMode, setWfMode] = useState<"onboarding" | "offboarding">("onboarding");
  const [wfName, setWfName] = useState("");
  const [wfSam, setWfSam] = useState("");
  const [wfDept, setWfDept] = useState("Clinic");
  const [wfAsset, setWfAsset] = useState("");
  const [cloudSyncs, setCloudSyncs] = useState<CloudSyncView[]>([]);
  const [tenant, setTenant] = useState("example.onmicrosoft.com");
  const [assets, setAssets] = useState<AssetView[]>([]);

  // Tab 4: Wi-Fi Heatmap
  const [aps, setAps] = useState<WifiApView[]>([]);

  const loadAll = useCallback(async () => {
    const [p, s, sp, nf, ed, wf, cs, as, wa] = await Promise.allSettled([
      api.patches(),
      api.sshHosts(),
      api.switchPorts(),
      api.topTalkers(),
      api.edrIncidents(),
      api.workflows(),
      api.cloudSyncs(),
      api.assets(),
      api.wifiAps(),
    ]);
    if (p.status === "fulfilled") setPatches(p.value);
    if (s.status === "fulfilled") setSshHosts(s.value);
    if (sp.status === "fulfilled") {
      setPorts(sp.value);
      const nonUplink = sp.value.find((x) => x.port_name !== "Gi0/1");
      if (nonUplink) setVlanPortId((prev) => prev || nonUplink.id);
    }
    if (nf.status === "fulfilled") setFlows(nf.value);
    if (ed.status === "fulfilled") setEdr(ed.value);
    if (wf.status === "fulfilled") setWorkflows(wf.value);
    if (cs.status === "fulfilled") setCloudSyncs(cs.value);
    if (as.status === "fulfilled") setAssets(as.value);
    if (wa.status === "fulfilled") setAps(wa.value);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  function err(e: unknown) {
    setNotice(e instanceof ApiError ? e.message : "Action failed");
  }

  return (
    <div className="stack">
      <div className="panel-head" style={{ marginBottom: 4 }}>
        <div>
          <h1>Advanced Operations &amp; Automation</h1>
          <p className="muted">
            Web RDP/VNC, WSUS/CVE Patches, Linux/macOS SSH, Dynamic VLAN/802.1X, NetFlow, EDR Auto-Isolation, Onboarding Wizard, Entra/Intune, Warranty Lookup &amp; Wi-Fi Heatmaps.
          </p>
        </div>
        <button type="button" className="btn primary" onClick={onOpenNoc}>
          Launch NOC Wallboard (TV)
        </button>
      </div>

      <PageGuide
        title="Advanced Operations"
        summary="Enterprise automation suite covering browser remote desktop, WSUS/CVE patching, Linux SSH, dynamic VLAN/802.1X, NetFlow Top Talkers, EDR auto-isolation, onboarding/offboarding, Entra/Intune, warranty lookup, Wi-Fi heatmaps, and NOC TV mode."
        steps={[
          { label: "Endpoints, Web-RDP & SSH", detail: "Start browser RDP/VNC/SSH sessions, scan & push CVE patches, and run SSH commands on Linux/macOS hosts." },
          { label: "Network, VLAN, NetFlow & EDR", detail: "Reassign switch port VLAN/802.1X, inspect Top Talkers bandwidth, and auto-isolate EDR threats." },
          { label: "Workflows, Cloud & Warranty", detail: "Run 1-click employee onboarding/offboarding, sync Entra ID/Intune, and auto-lookup Dell/HP/Lenovo warranties." },
          { label: "Wi-Fi Heatmap & NOC TV", detail: "Monitor Access Point client load & interference by floor, or launch the auto-rotating NOC Wallboard." },
        ]}
      />

      {notice && (
        <p role="status" className="status">
          {notice}
        </p>
      )}

      <div className="control-tabs" role="tablist">
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "endpoints"} onClick={() => setTab("endpoints")}>
          Web-RDP, Patches &amp; SSH
        </button>
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "network"} onClick={() => setTab("network")}>
          VLAN/802.1X, NetFlow &amp; EDR
        </button>
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "identity"} onClick={() => setTab("identity")}>
          Workflows, Entra &amp; Warranty
        </button>
        <button type="button" role="tab" className="control-tab" aria-selected={tab === "wifi"} onClick={() => setTab("wifi")}>
          Wi-Fi Heatmap ({aps.length} APs)
        </button>
      </div>

      {/* TAB 1: Web-RDP, Patches, SSH */}
      {tab === "endpoints" && (
        <div className="stack">
          <section className="panel">
            <div className="panel-head">
              <h2>In-Browser RDP / VNC / SSH Session (Guacamole / FreeRDP Web)</h2>
            </div>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  const res = await api.createRemoteSession({
                    target_host: remHost,
                    protocol: remProto,
                    port: remProto === "rdp" ? 3389 : remProto === "vnc" ? 5900 : 22,
                    gateway_url: remGw || undefined,
                    site: defaultSite,
                  });
                  setRemSession(res);
                  setNotice(`Remote ${res.protocol.toUpperCase()} session ready: ${res.session_id}`);
                } catch (e2) {
                  err(e2);
                }
              }}
              style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
            >
              <input value={remHost} onChange={(e) => setRemHost(e.target.value)} placeholder="Target IP or Hostname" required />
              <select value={remProto} onChange={(e) => setRemProto(e.target.value as "rdp" | "vnc" | "ssh")}>
                <option value="rdp">RDP (3389)</option>
                <option value="vnc">VNC (5900)</option>
                <option value="ssh">SSH (22)</option>
              </select>
              <input value={remGw} onChange={(e) => setRemGw(e.target.value)} placeholder="Optional Guacamole Gateway URL (https://guac.local)" style={{ flex: 1, minWidth: 220 }} />
              <button type="submit" className="btn primary">Start Browser Session</button>
            </form>
            {remSession && (
              <div style={{ marginTop: 10, padding: 12, border: "1px solid var(--border)", borderRadius: 8 }}>
                <strong>Session {remSession.session_id}</strong> ({remSession.protocol.toUpperCase()} → {remSession.target_host}:{remSession.port})
                <div className="muted" style={{ fontSize: 12 }}>{remSession.note}</div>
                <div className="muted" style={{ fontSize: 12 }}>WebSocket Broker: <code>{remSession.ws_broker_url}</code></div>
              </div>
            )}
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>Patch Management (WSUS &amp; CVE Advisories)</h2>
              <button
                type="button"
                className="btn primary tiny"
                onClick={async () => {
                  try {
                    setPatches(await api.scanPatches(defaultSite));
                    setNotice("Fleet scanned for missing Windows KBs & CVEs.");
                  } catch (e) {
                    err(e);
                  }
                }}
              >
                Scan Fleet CVEs
              </button>
            </div>
            <table className="table">
              <thead>
                <tr>
                  <th>KB / CVE</th>
                  <th>Advisory</th>
                  <th>Severity</th>
                  <th>Affected</th>
                  <th>Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {patches.length === 0 ? (
                  <tr><td colSpan={6} className="muted">Click Scan Fleet CVEs to check missing patches.</td></tr>
                ) : (
                  patches.map((p) => (
                    <tr key={p.id}>
                      <td><strong>{p.kb_id}</strong><div className="muted" style={{ fontSize: 11 }}>{p.cve_id}</div></td>
                      <td>{p.title}</td>
                      <td><span className={`chip ${p.severity === "critical" ? "warn" : ""}`}>{p.severity}</span></td>
                      <td>{p.affected_count} PCs</td>
                      <td><span className={`chip ${p.status === "deployed" ? "ok" : ""}`}>{p.status}</span></td>
                      <td>
                        {p.status !== "deployed" && (
                          <button
                            type="button"
                            className="btn tiny"
                            onClick={async () => {
                              try {
                                await api.approvePushPatch(p.id);
                                setPatches(await api.patches());
                                setNotice(`Approved & pushed ${p.kb_id} to fleet.`);
                              } catch (e) {
                                err(e);
                              }
                            }}
                          >
                            Approve &amp; Push
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>Linux / macOS SSH Fleet</h2>
            </div>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  await api.createSshHost({
                    hostname: sshName,
                    ip_address: sshIp,
                    port: 22,
                    username: "root",
                    os_family: sshOs,
                    site: defaultSite,
                  });
                  setSshHosts(await api.sshHosts());
                  setNotice(`SSH host ${sshName} enrolled.`);
                } catch (e2) {
                  err(e2);
                }
              }}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}
            >
              <input value={sshName} onChange={(e) => setSshName(e.target.value)} placeholder="Hostname" required />
              <input value={sshIp} onChange={(e) => setSshIp(e.target.value)} placeholder="IP Address" required />
              <select value={sshOs} onChange={(e) => setSshOs(e.target.value as "linux" | "macos" | "freebsd")}>
                <option value="linux">Linux</option>
                <option value="macos">macOS</option>
                <option value="freebsd">FreeBSD / pfSense</option>
              </select>
              <button type="submit" className="btn primary">Add SSH Host</button>
            </form>
            <div className="stack" style={{ gap: 8 }}>
              {sshHosts.map((h) => (
                <div key={h.id} style={{ border: "1px solid var(--border)", borderRadius: 8, padding: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                    <div>
                      <strong>{h.hostname}</strong> ({h.ip_address}:{h.port}) · <span className="chip">{h.os_family}</span> · {h.package_count} packages
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      {(["uptime", "disk_usage", "list_packages", "memory"] as const).map((cmd) => (
                        <button
                          key={cmd}
                          type="button"
                          className="btn ghost tiny"
                          onClick={async () => {
                            try {
                              await api.execSshHost(h.id, cmd);
                              setSshHosts(await api.sshHosts());
                            } catch (e) {
                              err(e);
                            }
                          }}
                        >
                          {cmd}
                        </button>
                      ))}
                    </div>
                  </div>
                  {h.last_command_output && (
                    <pre style={{ margin: "8px 0 0", fontSize: 12, padding: 8, background: "var(--surface)", borderRadius: 6 }}>
                      {h.last_command_output}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {/* TAB 2: Dynamic VLAN/802.1X, NetFlow Top Talkers, EDR Auto-Isolation */}
      {tab === "network" && (
        <div className="stack">
          <section className="panel">
            <div className="panel-head">
              <h2>Dynamic Switch VLAN &amp; 802.1X / RADIUS Control</h2>
            </div>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (!vlanPortId) return;
                try {
                  const res = await api.changePortVlan(vlanPortId, {
                    vlan_id: vlanId,
                    dot1x_mode: dot1x,
                    reason: "Admin VLAN/802.1X update from Advanced Ops",
                  });
                  setNotice(res.status);
                  setPorts(await api.switchPorts());
                } catch (e2) {
                  err(e2);
                }
              }}
              style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
            >
              <select value={vlanPortId} onChange={(e) => setVlanPortId(e.target.value)}>
                <option value="">Select polled switch port...</option>
                {ports.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.device_name} · {p.port_name} (VLAN {p.vlan_id ?? "—"} · {p.connected_hostname ?? "empty"})
                  </option>
                ))}
              </select>
              <input type="number" min={1} max={4094} value={vlanId} onChange={(e) => setVlanId(Number(e.target.value))} style={{ width: 100 }} />
              <select value={dot1x} onChange={(e) => setDot1x(e.target.value as "auto" | "force-authorized" | "mab" | "disabled")}>
                <option value="auto">802.1X Auto (RADIUS)</option>
                <option value="mab">MAB (Printers/IoT)</option>
                <option value="force-authorized">Force Authorized</option>
                <option value="disabled">802.1X Disabled</option>
              </select>
              <button type="submit" className="btn primary" disabled={!vlanPortId}>Apply VLAN &amp; 802.1X</button>
            </form>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>NetFlow / sFlow Top Talkers (Bandwidth Analytics)</h2>
              <button
                type="button"
                className="btn primary tiny"
                onClick={async () => {
                  try {
                    setFlows(await api.sampleNetflow(defaultSite));
                    setNotice("Captured live NetFlow/sFlow Top Talkers sample.");
                  } catch (e) {
                    err(e);
                  }
                }}
              >
                Sample Top Talkers
              </button>
            </div>
            <table className="table">
              <thead>
                <tr>
                  <th>Source Host</th>
                  <th>Source → Destination</th>
                  <th>Application</th>
                  <th>Protocol</th>
                  <th>Bandwidth (Mbps)</th>
                  <th>Volume (MB)</th>
                </tr>
              </thead>
              <tbody>
                {flows.length === 0 ? (
                  <tr><td colSpan={6} className="muted">Click Sample Top Talkers to analyze bandwidth consumers.</td></tr>
                ) : (
                  flows.map((f) => (
                    <tr key={f.id}>
                      <td><strong>{f.src_hostname ?? f.src_ip}</strong></td>
                      <td>{f.src_ip} → {f.dst_ip}</td>
                      <td>{f.application}</td>
                      <td>{f.protocol}</td>
                      <td><strong>{f.bandwidth_mbps} Mbps</strong></td>
                      <td>{f.mb_transferred} MB</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>EDR Auto-Isolation (Microsoft Defender for Endpoint)</h2>
            </div>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  const inc = await api.createEdrIncident({
                    provider: "Microsoft Defender for Endpoint",
                    site: defaultSite,
                    hostname: edrHost,
                    threat_name: edrThreat,
                    severity: "critical",
                    auto_isolate: true,
                  });
                  setEdr(await api.edrIncidents());
                  setNotice(
                    inc.auto_isolated
                      ? `EDR alert logged & ${inc.hostname} AUTO-ISOLATED at gateway.`
                      : `EDR alert logged for ${inc.hostname}.`,
                  );
                } catch (e2) {
                  err(e2);
                }
              }}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}
            >
              <input value={edrHost} onChange={(e) => setEdrHost(e.target.value)} placeholder="Endpoint hostname" required />
              <input value={edrThreat} onChange={(e) => setEdrThreat(e.target.value)} placeholder="Threat name" style={{ flex: 1 }} required />
              <button type="submit" className="btn primary">Simulate / Ingest EDR Alert</button>
            </form>
            <div className="stack" style={{ gap: 8 }}>
              {edr.map((inc) => (
                <div key={inc.id} style={{ border: "1px solid var(--border)", borderRadius: 8, padding: 10, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div>
                    <strong>{inc.hostname}</strong> · {inc.threat_name}{" "}
                    <span className={`chip ${inc.status === "resolved" ? "ok" : "warn"}`}>{inc.status}</span>
                    {inc.auto_isolated && <span className="chip warn" style={{ marginLeft: 6 }}>Auto-Isolated</span>}
                  </div>
                  {inc.status !== "resolved" && (
                    <button
                      type="button"
                      className="btn ghost tiny"
                      onClick={async () => {
                        await api.releaseEdrIncident(inc.id);
                        setEdr(await api.edrIncidents());
                      }}
                    >
                      Release / Resolve
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {/* TAB 3: Onboarding/Offboarding Wizard, Entra ID / Intune, Warranty Lookup */}
      {tab === "identity" && (
        <div className="stack">
          <section className="panel">
            <div className="panel-head">
              <h2>Employee Onboarding / Offboarding Wizard</h2>
              <div style={{ display: "flex", gap: 6 }}>
                <button type="button" className={`btn tiny ${wfMode === "onboarding" ? "primary" : "ghost"}`} onClick={() => setWfMode("onboarding")}>Onboarding</button>
                <button type="button" className={`btn tiny ${wfMode === "offboarding" ? "primary" : "ghost"}`} onClick={() => setWfMode("offboarding")}>Offboarding</button>
              </div>
            </div>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  if (wfMode === "onboarding") {
                    await api.runOnboarding({
                      employee_name: wfName,
                      sam_account_name: wfSam,
                      department: wfDept,
                      groups: ["Domain Users", wfDept],
                      assign_asset_tag: wfAsset || undefined,
                      site: defaultSite,
                    });
                    setNotice(`Onboarding workflow completed for ${wfName}.`);
                  } else {
                    await api.runOffboarding({
                      employee_name: wfName,
                      sam_account_name: wfSam,
                      department: wfDept,
                      reclaim_asset_tag: wfAsset || undefined,
                      site: defaultSite,
                    });
                    setNotice(`Offboarding workflow completed for ${wfName}.`);
                  }
                  setWorkflows(await api.workflows());
                  setWfName("");
                  setWfSam("");
                } catch (e2) {
                  err(e2);
                }
              }}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}
            >
              <input required value={wfName} onChange={(e) => setWfName(e.target.value)} placeholder="Employee Full Name" />
              <input required value={wfSam} onChange={(e) => setWfSam(e.target.value)} placeholder="AD Username (sAMAccountName)" />
              <input value={wfDept} onChange={(e) => setWfDept(e.target.value)} placeholder="Department" style={{ width: 130 }} />
              <input value={wfAsset} onChange={(e) => setWfAsset(e.target.value)} placeholder="Asset Tag (optional)" style={{ width: 150 }} />
              <button type="submit" className="btn primary">
                Run 1-Click {wfMode === "onboarding" ? "Onboarding" : "Offboarding"}
              </button>
            </form>
            <div className="stack" style={{ gap: 8 }}>
              {workflows.map((w) => (
                <div key={w.id} style={{ border: "1px solid var(--border)", borderRadius: 8, padding: 10 }}>
                  <strong>[{w.workflow_type.toUpperCase()}] {w.employee_name} ({w.sam_account_name})</strong> · {w.department}
                  <pre style={{ margin: "6px 0 0", fontSize: 12, whiteSpace: "pre-wrap" }}>{w.steps_summary}</pre>
                </div>
              ))}
            </div>
          </section>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16 }}>
            <section className="panel">
              <div className="panel-head">
                <h2>Hybrid Cloud Sync (Entra ID &amp; Intune)</h2>
              </div>
              <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
                <input value={tenant} onChange={(e) => setTenant(e.target.value)} style={{ flex: 1 }} />
                <button
                  type="button"
                  className="btn primary"
                  onClick={async () => {
                    try {
                      await api.triggerCloudSync(tenant, defaultSite);
                      setCloudSyncs(await api.cloudSyncs());
                      setNotice("Entra ID & Intune hybrid sync completed.");
                    } catch (e) {
                      err(e);
                    }
                  }}
                >
                  Sync Now
                </button>
              </div>
              {cloudSyncs.slice(0, 4).map((c) => (
                <div key={c.id} className="muted" style={{ fontSize: 12, marginTop: 6 }}>
                  <strong>{c.tenant_name}</strong>: {c.synced_users} users · {c.compliant_devices} compliant / {c.noncompliant_devices} non-compliant
                </div>
              ))}
            </section>

            <section className="panel">
              <div className="panel-head">
                <h2>Automated Hardware Warranty Lookup (Dell / HP / Lenovo)</h2>
              </div>
              {assets.length === 0 ? (
                <p className="muted">Add an asset in Helpdesk &amp; Ops first to run vendor warranty lookups.</p>
              ) : (
                <div className="stack" style={{ gap: 6 }}>
                  {assets.slice(0, 8).map((a) => (
                    <div key={a.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, fontSize: 13 }}>
                      <div>
                        <strong>{a.asset_tag}</strong> ({a.hostname})
                        <div className="muted" style={{ fontSize: 11 }}>
                          Expires: {a.warranty_expires_at ? a.warranty_expires_at.slice(0, 10) : "Unknown"}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn tiny"
                        onClick={async () => {
                          try {
                            const w = await api.lookupWarranty(a.id);
                            setNotice(`${w.asset_tag} (${w.vendor}): ${w.coverage_tier} — ${w.days_remaining} days left.`);
                            setAssets(await api.assets());
                          } catch (e) {
                            err(e);
                          }
                        }}
                      >
                        Lookup Warranty
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </div>
      )}

      {/* TAB 4: Wi-Fi Heatmaps & AP Status */}
      {tab === "wifi" && (
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Wi-Fi Heatmaps &amp; Access Point Status</h2>
              <p className="muted">Connected clients, channel, signal strength (dBm), and RF interference % per hospital floor/zone.</p>
            </div>
            <button
              type="button"
              className="btn primary"
              onClick={async () => {
                try {
                  setAps(await api.pollWifiAps(defaultSite));
                  setNotice("Polled Wi-Fi Access Points & updated heatmap.");
                } catch (e) {
                  err(e);
                }
              }}
            >
              Poll Access Points
            </button>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
            {aps.map((ap) => {
              const border =
                ap.health === "critical"
                  ? "#ef4444"
                  : ap.health === "congested"
                    ? "#f59e0b"
                    : "#22c55e";
              return (
                <div
                  key={ap.id}
                  style={{
                    border: `2px solid ${border}`,
                    borderRadius: 10,
                    padding: 12,
                    background: "var(--surface)",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong>{ap.name}</strong>
                    <span className={`chip ${ap.health === "optimal" ? "ok" : "warn"}`}>{ap.health}</span>
                  </div>
                  <div className="muted" style={{ fontSize: 12 }}>{ap.floor} · {ap.zone} ({ap.ip_address})</div>
                  <div style={{ marginTop: 8, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4, fontSize: 12 }}>
                    <div>Clients: <strong>{ap.connected_clients}</strong></div>
                    <div>Channel: <strong>CH {ap.channel}</strong></div>
                    <div>Interference: <strong>{ap.interference_pct}%</strong></div>
                    <div>Signal: <strong>{ap.signal_dbm} dBm</strong></div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
