import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type BounceView,
  type DhcpLeaseView,
  type DnsRecordView,
  type LanScanResult,
  type NetworkDevice,
  type NetworkInterface,
  type ProbeView,
  type TopologyGraph,
} from "../api";
import { PageGuide } from "../components/PageGuide";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function InfrastructureView({
  sites,
  subject,
  canPoll,
  canRequestBounce,
  canApproveBounce,
  canManageInfra,
}: {
  sites: string[];
  subject: string;
  canPoll: boolean;
  canRequestBounce: boolean;
  canApproveBounce: boolean;
  canManageInfra: boolean;
}) {
  const defaultSite = sites[0] ?? "lab-a";
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  // LAN Scanner
  const [topology, setTopology] = useState<TopologyGraph | null>(null);
  const [cidr, setCidr] = useState("192.168.10.0/28");
  const [scanSite, setScanSite] = useState(defaultSite);
  const [scanResult, setScanResult] = useState<LanScanResult | null>(null);

  // Latency Probes
  const [probes, setProbes] = useState<ProbeView[]>([]);
  const [probeType, setProbeType] = useState<"ldap" | "smb">("ldap");
  const [probeTarget, setProbeTarget] = useState("127.0.0.1");

  // Port Bounce
  const [bounces, setBounces] = useState<BounceView[]>([]);
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState("");
  const [interfaces, setInterfaces] = useState<NetworkInterface[]>([]);
  const [bounceInterfaceId, setBounceInterfaceId] = useState("");
  const [bounceReason, setBounceReason] = useState("");

  // DNS & DHCP
  const [dnsRecords, setDnsRecords] = useState<DnsRecordView[]>([]);
  const [dnsForm, setDnsForm] = useState({
    zone: "example.test",
    name: "",
    record_type: "A" as "A" | "AAAA" | "CNAME" | "PTR" | "TXT",
    value: "",
    ttl: 3600,
  });

  const [leases, setLeases] = useState<DhcpLeaseView[]>([]);
  const [leaseForm, setLeaseForm] = useState({
    scope_name: "LAN-Workstations",
    ip_address: "",
    mac_address: "",
    hostname: "",
    reserved: true,
  });

  const loadAll = useCallback(async () => {
    const [p, b, d, dns, dhcp, topo] = await Promise.all([
      api.latencyProbes().catch(() => []),
      api.bounceRequests().catch(() => []),
      api.devices().catch(() => ({ items: [] })),
      api.dnsRecords().catch(() => []),
      api.dhcpLeases().catch(() => []),
      api.topology().catch(() => null),
    ]);
    setProbes(p);
    setBounces(b);
    setDevices(d.items);
    setSelectedDeviceId((cur) => cur || d.items[0]?.id || "");
    setDnsRecords(dns);
    setLeases(dhcp);
    setTopology(topo);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (!selectedDeviceId) {
      setInterfaces([]);
      return;
    }
    api
      .interfaces(selectedDeviceId)
      .then((res) => setInterfaces(res.items))
      .catch(() => setInterfaces([]));
  }, [selectedDeviceId]);

  async function runScan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const res = await api.scanLan(cidr, scanSite);
      setScanResult(res);
      setStatus(
        `Scanned ${res.scanned_hosts} hosts on ${res.cidr}: ${res.discovered.length} online, ${res.rogue_count} rogue.`,
      );
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function runProbe(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const res = await api.runLatencyProbe(probeType, probeTarget, defaultSite);
      setStatus(res.detail ?? (res.ok ? "Probe succeeded" : "Probe failed"));
      setProbes(await api.latencyProbes());
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function submitBounce(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bounceInterfaceId) return;
    setBusy(true);
    setStatus("");
    try {
      await api.requestPortBounce(bounceInterfaceId, bounceReason);
      setStatus("Port bounce requested (awaiting second-operator approval).");
      setBounceReason("");
      setBounces(await api.bounceRequests());
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function addDns(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      await api.createDnsRecord({ ...dnsForm, site: defaultSite });
      setDnsForm({ ...dnsForm, name: "", value: "" });
      setDnsRecords(await api.dnsRecords());
      setStatus("DNS record saved.");
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function addLease(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      await api.createDhcpLease({ ...leaseForm, site: defaultSite });
      setLeaseForm({ ...leaseForm, ip_address: "", mac_address: "", hostname: "" });
      setLeases(await api.dhcpLeases());
      setStatus("DHCP lease / reservation saved.");
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Infrastructure</h1>
          <p>
            LAN subnet discovery, SMB/LDAP latency probes, approved switch port bounces, and
            internal DNS/DHCP control.
          </p>
        </div>
      </div>

      <PageGuide
        title="Infrastructure"
        summary="Discover rogue devices on your LAN, test DC/file-server latency, approve switch port bounces, and manage DNS/DHCP."
        steps={[
          { label: "LAN Scanner", detail: "Enter a local /24 (or smaller) CIDR subnet and click Scan LAN to spot unmanaged/rogue devices." },
          { label: "SMB & LDAP Probes", detail: "Measure real handshake latency to Domain Controllers (636) or File Servers (445)." },
          { label: "Port Bounce", detail: "Request a shut/no-shut on access-classified ports only; a second operator must approve." },
          { label: "DNS & DHCP", detail: "Add internal DNS A/CNAME/PTR records and reserve static IP↔MAC DHCP leases." },
        ]}
      />

      {topology && topology.nodes.length > 0 && (
        <section className="panel" aria-labelledby="topo-title" style={{ marginBottom: 18 }}>
          <div className="panel-head">
            <h2 className="panel-title" id="topo-title">
              Live network topology map
            </h2>
            <span className="chip">{topology.nodes.length} nodes</span>
          </div>
          <div className="panel-body">
            {(["gateway", "switch", "dc", "server", "department"] as const).map((tier) => {
              const items = topology.nodes.filter((n) => n.kind === tier);
              if (items.length === 0) return null;
              return (
                <div key={tier} style={{ marginBottom: 12 }}>
                  <div className="node-kind" style={{ marginBottom: 6 }}>
                    {tier === "dc" ? "Domain Controllers" : `${tier}s`}
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {items.map((node) => (
                      <div
                        key={node.id}
                        className="control-btn"
                        style={{ minWidth: 165, cursor: "default" }}
                      >
                        <div style={{ display: "flex", gap: 6, alignItems: "center", width: "100%" }}>
                          <strong>{node.label}</strong>
                          <span className="spacer" />
                          <span
                            className={
                              node.status === "online"
                                ? "chip ok"
                                : node.status === "offline"
                                  ? "chip crit"
                                  : "chip warn"
                            }
                          >
                            {node.count > 1 ? `${node.count}` : node.status}
                          </span>
                        </div>
                        <small>{node.ip ?? node.detail ?? ""}</small>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      <div className="grid">
        {/* LAN Subnet Scanner */}
        <section className="panel" aria-labelledby="lan-scan-title">
          <div className="panel-head">
            <h2 className="panel-title" id="lan-scan-title">
              LAN subnet scanner & rogue discovery
            </h2>
            {scanResult && (
              <span className={scanResult.rogue_count > 0 ? "chip crit" : "chip ok"}>
                {scanResult.rogue_count} rogue
              </span>
            )}
          </div>
          <div className="panel-body">
            <form
              onSubmit={(event) => void runScan(event)}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}
            >
              <input
                aria-label="Subnet CIDR"
                placeholder="192.168.10.0/24"
                value={cidr}
                onChange={(event) => setCidr(event.target.value)}
                required
              />
              <input
                aria-label="Scan site"
                placeholder="lab-a"
                value={scanSite}
                onChange={(event) => setScanSite(event.target.value)}
                required
                style={{ width: 110 }}
              />
              <button type="submit" className="btn tiny" disabled={busy || !canPoll}>
                Scan LAN
              </button>
            </form>
            {scanResult && (
              <ul className="rows" style={{ maxHeight: 220, overflowY: "auto" }}>
                {scanResult.discovered.length === 0 ? (
                  <li className="empty">No active hosts responded on {scanResult.cidr}.</li>
                ) : (
                  scanResult.discovered.map((host) => (
                    <li key={host.ip_address}>
                      <span className="row-main">
                        <strong>{host.hostname ?? host.ip_address}</strong>
                        <small>
                          {host.ip_address} · ports {host.open_ports.join(", ")}
                        </small>
                      </span>
                      <span className="row-end">
                        <span
                          className={
                            host.classification === "managed"
                              ? "chip ok"
                              : host.classification === "ad_only"
                                ? "chip warn"
                                : "chip crit"
                          }
                        >
                          {host.classification}
                        </span>
                      </span>
                    </li>
                  ))
                )}
              </ul>
            )}
          </div>
        </section>

        {/* SMB & LDAP Latency Probes */}
        <section className="panel" aria-labelledby="probes-title">
          <div className="panel-head">
            <h2 className="panel-title" id="probes-title">
              SMB & LDAP latency probes
            </h2>
            <span className="chip">{probes.length}</span>
          </div>
          <div className="panel-body">
            <form
              onSubmit={(event) => void runProbe(event)}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}
            >
              <select
                aria-label="Probe protocol"
                value={probeType}
                onChange={(event) => setProbeType(event.target.value as "ldap" | "smb")}
              >
                <option value="ldap">LDAP (636)</option>
                <option value="smb">SMB (445)</option>
              </select>
              <input
                aria-label="Probe target"
                placeholder="dc01.example.test"
                value={probeTarget}
                onChange={(event) => setProbeTarget(event.target.value)}
                required
              />
              <button type="submit" className="btn tiny" disabled={busy || !canPoll}>
                Run probe
              </button>
            </form>
            <ul className="rows" style={{ maxHeight: 220, overflowY: "auto" }}>
              {probes.map((p) => (
                <li key={p.id}>
                  <span className="row-main">
                    <strong>
                      {p.probe_type.toUpperCase()} · {p.target}
                    </strong>
                    <small>{p.detail}</small>
                  </span>
                  <span className="row-end">
                    <span className={p.ok ? "chip ok" : "chip crit"}>
                      {p.ok && p.latency_ms !== null ? `${p.latency_ms} ms` : "failed"}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </div>

      {/* Approved Switch Port Bounce */}
      <section className="panel" aria-labelledby="bounce-title" style={{ marginTop: 18 }}>
        <div className="panel-head">
          <h2 className="panel-title" id="bounce-title">
            Approved switch port bounce (access ports only)
          </h2>
          <span className="chip">{bounces.length}</span>
        </div>
        <div className="panel-body">
          {canRequestBounce && devices.length > 0 && (
            <form
              onSubmit={(event) => void submitBounce(event)}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}
            >
              <select
                aria-label="Bounce switch"
                value={selectedDeviceId}
                onChange={(event) => setSelectedDeviceId(event.target.value)}
              >
                {devices.map((dev) => (
                  <option key={dev.id} value={dev.id}>
                    {dev.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Bounce interface"
                value={bounceInterfaceId}
                onChange={(event) => setBounceInterfaceId(event.target.value)}
                required
              >
                <option value="">Select access port…</option>
                {interfaces.map((iface) => (
                  <option key={iface.id} value={iface.id}>
                    {iface.name} ({iface.classification})
                  </option>
                ))}
              </select>
              <input
                aria-label="Bounce reason"
                placeholder="Reason (min 5 chars)"
                minLength={5}
                value={bounceReason}
                onChange={(event) => setBounceReason(event.target.value)}
                required
              />
              <button type="submit" className="btn tiny" disabled={busy || !bounceInterfaceId}>
                Request bounce
              </button>
            </form>
          )}
          <ul className="rows">
            {bounces.length === 0 ? (
              <li className="empty">No port bounce requests yet.</li>
            ) : (
              bounces.map((req) => (
                <li key={req.id}>
                  <span className="row-main">
                    <strong>{req.reason}</strong>
                    <small>
                      Requested by {req.requested_by}
                      {req.approved_by ? ` · reviewed by ${req.approved_by}` : ""}
                      {req.detail ? ` · ${req.detail}` : ""}
                    </small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <span
                      className={
                        req.state === "executed"
                          ? "chip ok"
                          : req.state === "rejected"
                            ? "chip crit"
                            : "chip warn"
                      }
                    >
                      {req.state}
                    </span>
                    {req.state === "pending" &&
                      canApproveBounce &&
                      req.requested_by !== subject && (
                        <>
                          <button
                            type="button"
                            className="btn tiny"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await api.approvePortBounce(req.id);
                                setBounces(await api.bounceRequests());
                                setStatus("Port bounce approved and executed.");
                              } catch (err) {
                                setStatus(describe(err));
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            className="btn ghost tiny"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await api.rejectPortBounce(req.id);
                                setBounces(await api.bounceRequests());
                              } catch (err) {
                                setStatus(describe(err));
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            Reject
                          </button>
                        </>
                      )}
                  </span>
                </li>
              ))
            )}
          </ul>
        </div>
      </section>

      {/* DNS & DHCP Managers */}
      <div className="grid" style={{ marginTop: 18 }}>
        <section className="panel" aria-labelledby="dns-title">
          <div className="panel-head">
            <h2 className="panel-title" id="dns-title">
              AD DNS records
            </h2>
            <span className="chip">{dnsRecords.length}</span>
          </div>
          <div className="panel-body">
            {canManageInfra && (
              <form
                onSubmit={(event) => void addDns(event)}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
              >
                <input
                  placeholder="zone (example.test)"
                  value={dnsForm.zone}
                  onChange={(e) => setDnsForm({ ...dnsForm, zone: e.target.value })}
                  required
                  style={{ width: 120 }}
                />
                <input
                  placeholder="host"
                  value={dnsForm.name}
                  onChange={(e) => setDnsForm({ ...dnsForm, name: e.target.value })}
                  required
                  style={{ width: 90 }}
                />
                <select
                  value={dnsForm.record_type}
                  onChange={(e) =>
                    setDnsForm({
                      ...dnsForm,
                      record_type: e.target.value as "A" | "AAAA" | "CNAME" | "PTR" | "TXT",
                    })
                  }
                >
                  <option value="A">A</option>
                  <option value="CNAME">CNAME</option>
                  <option value="PTR">PTR</option>
                  <option value="TXT">TXT</option>
                </select>
                <input
                  placeholder="192.168.10.5"
                  value={dnsForm.value}
                  onChange={(e) => setDnsForm({ ...dnsForm, value: e.target.value })}
                  required
                  style={{ width: 120 }}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Add
                </button>
              </form>
            )}
            <ul className="rows" style={{ maxHeight: 220, overflowY: "auto" }}>
              {dnsRecords.map((rec) => (
                <li key={rec.id}>
                  <span className="row-main">
                    <strong>
                      {rec.name}.{rec.zone}
                    </strong>
                    <small>
                      {rec.record_type} → {rec.value} (TTL {rec.ttl})
                    </small>
                  </span>
                  {canManageInfra && (
                    <span className="row-end">
                      <button
                        type="button"
                        className="btn ghost tiny"
                        onClick={async () => {
                          await api.deleteDnsRecord(rec.id);
                          setDnsRecords(await api.dnsRecords());
                        }}
                      >
                        Delete
                      </button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="panel" aria-labelledby="dhcp-title">
          <div className="panel-head">
            <h2 className="panel-title" id="dhcp-title">
              DHCP leases & reservations
            </h2>
            <span className="chip">{leases.length}</span>
          </div>
          <div className="panel-body">
            {canManageInfra && (
              <form
                onSubmit={(event) => void addLease(event)}
                style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}
              >
                <input
                  placeholder="192.168.10.40"
                  value={leaseForm.ip_address}
                  onChange={(e) => setLeaseForm({ ...leaseForm, ip_address: e.target.value })}
                  required
                  style={{ width: 115 }}
                />
                <input
                  placeholder="AA:BB:CC:DD:EE:40"
                  value={leaseForm.mac_address}
                  onChange={(e) => setLeaseForm({ ...leaseForm, mac_address: e.target.value })}
                  required
                  style={{ width: 135 }}
                />
                <input
                  placeholder="hostname"
                  value={leaseForm.hostname}
                  onChange={(e) => setLeaseForm({ ...leaseForm, hostname: e.target.value })}
                  style={{ width: 100 }}
                />
                <button type="submit" className="btn tiny" disabled={busy}>
                  Reserve
                </button>
              </form>
            )}
            <ul className="rows" style={{ maxHeight: 220, overflowY: "auto" }}>
              {leases.map((lease) => (
                <li key={lease.id}>
                  <span className="row-main">
                    <strong>
                      {lease.ip_address} {lease.hostname ? `· ${lease.hostname}` : ""}
                    </strong>
                    <small>
                      {lease.mac_address} · {lease.scope_name}
                    </small>
                  </span>
                  <span className="row-end" style={{ display: "flex", gap: 6 }}>
                    <span className={lease.reserved ? "chip ok" : "chip"}>{lease.state}</span>
                    {canManageInfra && (
                      <button
                        type="button"
                        className="btn ghost tiny"
                        onClick={async () => {
                          await api.deleteDhcpLease(lease.id);
                          setLeases(await api.dhcpLeases());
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

      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
