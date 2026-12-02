import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type NetworkDevice,
  type NetworkInterface,
  type SamplePoint,
  type SnmpCredential,
} from "../api";
import { PageGuide } from "../components/PageGuide";
import { TrafficChart } from "../components/TrafficChart";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function mbps(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : value.toFixed(1);
}

function qualityChip(quality: string | undefined) {
  if (quality === "ok") return "chip ok";
  if (quality === "baseline") return "chip";
  return "chip warn";
}

export function NetworkView({
  canPoll,
  canConfigure,
}: {
  canPoll: boolean;
  canConfigure: boolean;
}) {
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [interfaces, setInterfaces] = useState<NetworkInterface[]>([]);
  const [interfaceId, setInterfaceId] = useState("");
  const [points, setPoints] = useState<SamplePoint[]>([]);
  const [windowMinutes, setWindowMinutes] = useState(1440);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [enrolling, setEnrolling] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [form, setForm] = useState({
    name: "",
    site: "",
    address: "",
    port: "161",
    credential: "",
  });
  const [credentials, setCredentials] = useState<SnmpCredential[]>([]);
  const [credentialReady, setCredentialReady] = useState(false);
  const [managingCredentials, setManagingCredentials] = useState(false);
  const [credentialForm, setCredentialForm] = useState({
    name: "",
    username: "",
    auth_protocol: "sha",
    priv_protocol: "aes128",
    auth_key: "",
    priv_key: "",
  });

  const loadDevices = useCallback(async () => {
    const body = await api.devices();
    setDevices(body.items);
    return body.items;
  }, []);

  const loadInterfaces = useCallback(async (targetDevice: string) => {
    const body = await api.interfaces(targetDevice);
    setInterfaces(body.items);
    return body.items;
  }, []);

  const loadSamples = useCallback(async (targetInterface: string, minutes: number) => {
    const body = await api.samples(targetInterface, minutes);
    setPoints(body.points);
  }, []);

  const loadCredentials = useCallback(async () => {
    const body = await api.credentials();
    setCredentials(body.items);
    setCredentialReady(body.configured);
  }, []);

  useEffect(() => {
    void loadCredentials().catch(() => undefined);
  }, [loadCredentials]);

  useEffect(() => {
    void loadDevices()
      .then((items) => {
        if (items[0]) {
          setDeviceId(items[0].id);
        }
      })
      .catch((error) => setStatus(describe(error)));
  }, [loadDevices]);

  useEffect(() => {
    if (!deviceId) {
      return;
    }
    void loadInterfaces(deviceId)
      .then((items) => setInterfaceId(items[0]?.id ?? ""))
      .catch((error) => setStatus(describe(error)));
  }, [deviceId, loadInterfaces]);

  useEffect(() => {
    if (!interfaceId) {
      setPoints([]);
      return;
    }
    void loadSamples(interfaceId, windowMinutes).catch((error) => setStatus(describe(error)));
  }, [interfaceId, windowMinutes, loadSamples]);

  async function pollNow() {
    if (!deviceId) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      const result = await api.poll(deviceId);
      const name = devices.find((device) => device.id === deviceId)?.name ?? "device";
      setStatus(`Polled ${name}: ${result.collected} interface sample(s)`);
      await loadDevices();
      await loadInterfaces(deviceId);
      if (interfaceId) {
        await loadSamples(interfaceId, windowMinutes);
      }
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function enrollDevice(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const created = await api.createDevice({
        name: form.name.trim(),
        site: form.site.trim(),
        management_address: form.address.trim(),
        snmp_port: Number(form.port) || 161,
        credential_id: form.credential || undefined,
      });
      setStatus(`Enrolled ${created.name} in ${created.site}. Poll it to collect interfaces.`);
      setEnrolling(false);
      setForm({ name: "", site: "", address: "", port: "161", credential: "" });
      await loadDevices();
      setDeviceId(created.id);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function removeDevice() {
    if (!deviceId) {
      return;
    }
    setBusy(true);
    try {
      await api.deleteDevice(deviceId);
      setStatus("Device removed with its stored samples.");
      setConfirmRemove(false);
      setDeviceId("");
      setInterfaces([]);
      await loadDevices();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function classify(interfaceId: string, classification: string) {
    setBusy(true);
    try {
      await api.setClassification(interfaceId, classification);
      setStatus(`Port classification set to ${classification}.`);
      await loadInterfaces(deviceId);
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function setDeviceCredential(credentialId: string) {
    if (!deviceId) {
      return;
    }
    setBusy(true);
    setStatus("");
    try {
      await api.updateDevice(deviceId, { credential_id: credentialId || null });
      const label = credentials.find((item) => item.id === credentialId)?.name;
      setStatus(
        credentialId
          ? `Device now polls with the ${label ?? "selected"} profile.`
          : "Device now polls with the server-wide credentials.",
      );
      await loadDevices();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function createCredential(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const created = await api.createCredential({
        name: credentialForm.name.trim(),
        username: credentialForm.username.trim(),
        auth_protocol: credentialForm.auth_protocol,
        priv_protocol: credentialForm.priv_protocol,
        auth_key: credentialForm.auth_key,
        priv_key: credentialForm.priv_key,
      });
      setStatus(`Credential profile ${created.name} saved. Keys are stored encrypted.`);
      setCredentialForm({
        name: "",
        username: "",
        auth_protocol: "sha",
        priv_protocol: "aes128",
        auth_key: "",
        priv_key: "",
      });
      await loadCredentials();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  async function deleteCredential(credentialId: string) {
    setBusy(true);
    setStatus("");
    try {
      await api.deleteCredential(credentialId);
      setStatus("Credential profile deleted.");
      await loadCredentials();
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const device = devices.find((item) => item.id === deviceId) ?? null;
  const selected = interfaces.find((item) => item.id === interfaceId) ?? null;

  return (
    <>
      <div className="view-head">
        <div>
          <h1>Telemetry</h1>
          <p>64-bit interface counters polled over SNMPv3. Gaps stay gaps.</p>
        </div>
        <div className="view-actions">
          {canConfigure && (
            <>
              <button
                type="button"
                className="btn ghost"
                onClick={() => setManagingCredentials((current) => !current)}
              >
                {managingCredentials ? "Close credentials" : "Credentials"}
              </button>
              <button
                type="button"
                className="btn ghost"
                onClick={() => setEnrolling((current) => !current)}
              >
                {enrolling ? "Close" : "Add device"}
              </button>
            </>
          )}
          {canPoll && (
            <button
              type="button"
              className="btn"
              disabled={busy || !deviceId}
              onClick={() => void pollNow()}
            >
              Poll now
            </button>
          )}
        </div>
      </div>

      <PageGuide
        title="Telemetry"
        summary="Monitor switch ports, 64-bit bandwidth charts, SNMPv3 credentials, and port classifications."
        steps={[
          { label: "Enroll switches & credentials", detail: "Create encrypted SNMPv3 authPriv profiles under Credentials, then Add device." },
          { label: "Classify every port", detail: "Mark ports as access, uplink, server, or hypervisor — only access ports are ever eligible for bouncing." },
          { label: "Inspect traffic", detail: "Click any port to view its live Mbps throughput chart and export samples to CSV." },
        ]}
      />

      {managingCredentials && canConfigure && (
        <section className="panel" aria-labelledby="credentials-title" style={{ marginBottom: 18 }}>
          <div className="panel-head">
            <h2 className="panel-title" id="credentials-title">
              SNMP credentials
            </h2>
            <span className="chip">{credentials.length} profiles</span>
            <span className="spacer" />
            <span className={credentialReady ? "chip ok" : "chip crit"}>
              {credentialReady ? "encryption key loaded" : "no ADNMS_SECRET_KEY"}
            </span>
          </div>
          <form
            className="form-panel"
            aria-label="Create an SNMP credential"
            onSubmit={(event) => void createCredential(event)}
            style={{ margin: 16 }}
          >
            <h3>New profile</h3>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <label className="field">
                Name
                <input
                  required
                  placeholder="core-switches"
                  value={credentialForm.name}
                  onChange={(event) =>
                    setCredentialForm({ ...credentialForm, name: event.target.value })
                  }
                />
              </label>
              <label className="field">
                SNMPv3 user
                <input
                  required
                  placeholder="adnms-probe"
                  value={credentialForm.username}
                  onChange={(event) =>
                    setCredentialForm({ ...credentialForm, username: event.target.value })
                  }
                />
              </label>
              <label className="field">
                Auth protocol
                <select
                  value={credentialForm.auth_protocol}
                  onChange={(event) =>
                    setCredentialForm({ ...credentialForm, auth_protocol: event.target.value })
                  }
                >
                  {["sha", "sha224", "sha256", "sha384", "sha512", "md5"].map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Privacy protocol
                <select
                  value={credentialForm.priv_protocol}
                  onChange={(event) =>
                    setCredentialForm({ ...credentialForm, priv_protocol: event.target.value })
                  }
                >
                  {["aes128", "aes192", "aes256", "3des", "des"].map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Auth key
                <input
                  required
                  type="password"
                  minLength={8}
                  autoComplete="new-password"
                  value={credentialForm.auth_key}
                  onChange={(event) =>
                    setCredentialForm({ ...credentialForm, auth_key: event.target.value })
                  }
                />
              </label>
              <label className="field">
                Privacy key
                <input
                  required
                  type="password"
                  minLength={8}
                  autoComplete="new-password"
                  value={credentialForm.priv_key}
                  onChange={(event) =>
                    setCredentialForm({ ...credentialForm, priv_key: event.target.value })
                  }
                />
              </label>
            </div>
            <p className="form-note">
              Keys are encrypted with ADNMS_SECRET_KEY and are never returned by the API.
            </p>
            <div className="form-actions">
              <button type="submit" className="btn" disabled={busy}>
                Save profile
              </button>
            </div>
          </form>
          <ul className="rows">
            {credentials.map((credential) => (
              <li key={credential.id}>
                <span className="row-main">
                  <strong>{credential.name}</strong>
                  <small>
                    {credential.username} · {credential.auth_protocol}/{credential.priv_protocol} ·{" "}
                    {credential.device_count} device(s)
                  </small>
                </span>
                <span className="row-end">
                  <button
                    type="button"
                    className="btn ghost tiny"
                    aria-label={`Delete ${credential.name}`}
                    disabled={busy}
                    onClick={() => void deleteCredential(credential.id)}
                  >
                    Delete
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {devices.length === 0 ? (
        <section className="panel">
          <p className="empty">No switches are enrolled for your sites.</p>
        </section>
      ) : (
        <div className="stack">
          <section className="panel" aria-labelledby="devices-title">
            <div className="panel-head">
              <h2 className="panel-title" id="devices-title">
                Enrolled devices
              </h2>
              <span className="spacer" />
              <label className="field" style={{ margin: 0 }}>
                <select
                  value={deviceId}
                  onChange={(event) => setDeviceId(event.target.value)}
                  aria-label="Network device"
                >
                  {devices.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} · {item.site}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {device && (
              <div
                className="panel-body"
                style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "center" }}
              >
                <span
                  className={
                    device.status === "ok"
                      ? "chip ok"
                      : device.status === "error"
                        ? "chip crit"
                        : "chip"
                  }
                >
                  {device.status}
                </span>
                <span className="node-kind">
                  {device.model ?? "unknown model"} · {device.management_address}:
                  {device.snmp_port ?? 161}
                </span>
                <span className="node-kind">{device.interface_count} ports</span>
                <span className="node-kind">
                  {device.last_polled_at
                    ? `last poll ${new Date(device.last_polled_at).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}`
                    : "not polled yet"}
                </span>
                {device.status_detail && <span className="chip crit">{device.status_detail}</span>}
                {canConfigure ? (
                  <label className="field" style={{ margin: 0 }}>
                    <span className="node-kind">Credential</span>
                    <select
                      aria-label="Device credential"
                      value={device.credential_id ?? ""}
                      disabled={busy}
                      onChange={(event) => void setDeviceCredential(event.target.value)}
                    >
                      <option value="">Server default</option>
                      {credentials.map((credential) => (
                        <option key={credential.id} value={credential.id}>
                          {credential.name}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : (
                  <span className="node-kind">
                    {device.credential_name ?? "server default credentials"}
                  </span>
                )}
                {canConfigure && (
                  <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
                    {confirmRemove ? (
                      <>
                        <button type="button" className="btn ghost tiny" disabled={busy} onClick={() => void removeDevice()}>
                          Confirm remove
                        </button>
                        <button type="button" className="btn ghost tiny" onClick={() => setConfirmRemove(false)}>
                          Keep
                        </button>
                      </>
                    ) : (
                      <button type="button" className="btn ghost tiny" onClick={() => setConfirmRemove(true)}>
                        Remove device
                      </button>
                    )}
                  </span>
                )}
              </div>
            )}
            {enrolling && (
              <form className="form-panel" aria-label="Enroll a network device" onSubmit={(event) => void enrollDevice(event)} style={{ margin: 16 }} >
                <h3>Enroll a switch</h3>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  <label className="field">
                    Name
                    <input
                      required
                      value={form.name}
                      onChange={(event) => setForm({ ...form, name: event.target.value })}
                    />
                  </label>
                  <label className="field">
                    Site
                    <input
                      required
                      placeholder="lab-a"
                      value={form.site}
                      onChange={(event) => setForm({ ...form, site: event.target.value })}
                    />
                  </label>
                  <label className="field">
                    Management address
                    <input
                      required
                      placeholder="10.20.0.11"
                      value={form.address}
                      onChange={(event) => setForm({ ...form, address: event.target.value })}
                    />
                  </label>
                  <label className="field">
                    SNMP port
                    <input
                      type="number"
                      min={1}
                      max={65535}
                      value={form.port}
                      onChange={(event) => setForm({ ...form, port: event.target.value })}
                    />
                  </label>
                  <label className="field">
                    Credential
                    <select
                      value={form.credential}
                      onChange={(event) => setForm({ ...form, credential: event.target.value })}
                    >
                      <option value="">Server default</option>
                      {credentials.map((credential) => (
                        <option key={credential.id} value={credential.id}>
                          {credential.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <p className="form-note">
                  Collection uses the selected SNMPv3 profile, or the server-wide credentials when
                  none is chosen.
                </p>
                <div className="form-actions">
                  <button type="submit" className="btn" disabled={busy}>
                    Enroll
                  </button>
                  <button type="button" className="btn ghost" onClick={() => setEnrolling(false)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}
          </section>

          {selected && (
            <section className="panel" aria-labelledby="series-title">
              <div className="panel-head">
                <h2 className="panel-title" id="series-title">
                  Traffic — {selected.name}
                </h2>
                <span className="spacer" />
                <label className="field" style={{ margin: 0 }}>
                  <select
                    aria-label="Traffic window"
                    value={windowMinutes}
                    onChange={(event) => setWindowMinutes(Number(event.target.value))}
                  >
                    <option value={60}>last hour</option>
                    <option value={360}>last 6 hours</option>
                    <option value={1440}>last 24 hours</option>
                  </select>
                </label>
              </div>
              <TrafficChart
                points={points}
                label={selected.name}
                emptyHint="No samples in this window. Poll the device to start a series."
              />
            </section>
          )}

          <section className="panel" aria-labelledby="ports-title">
            <div className="panel-head">
              <h2 className="panel-title" id="ports-title">
                Ports
              </h2>
              <span className="chip">{interfaces.length} observed</span>
            </div>
            <div className="table-wrap scroll">
              <table className="grid-table">
                <thead>
                  <tr>
                    <th scope="col">Port</th>
                    <th scope="col">Description</th>
                    <th scope="col">Class</th>
                    <th scope="col" className="num right">
                      Speed
                    </th>
                    <th scope="col" className="num right">
                      In Mbps
                    </th>
                    <th scope="col" className="num right">
                      Out Mbps
                    </th>
                    <th scope="col">Quality</th>
                  </tr>
                </thead>
                <tbody>
                  {interfaces.map((item) => (
                    <tr key={item.id} className={item.id === interfaceId ? "is-selected" : undefined}>
                      <td>
                        <button
                          type="button"
                          className="linkish"
                          aria-pressed={item.id === interfaceId}
                          onClick={() => setInterfaceId(item.id)}
                        >
                          {item.name}
                        </button>
                      </td>
                      <td>{item.description ?? "—"}</td>
                      <td className="num">
                        {canConfigure ? (
                          <select
                            aria-label={`Classification for ${item.name}`}
                            value={item.classification}
                            disabled={busy}
                            onChange={(event) => void classify(item.id, event.target.value)}
                          >
                            {["access", "uplink", "trunk", "server", "hypervisor", "unknown"].map(
                              (option) => (
                                <option key={option} value={option}>
                                  {option}
                                </option>
                              ),
                            )}
                          </select>
                        ) : (
                          item.classification
                        )}
                      </td>
                      <td className="num right">{item.speed_mbps ? `${item.speed_mbps}` : "—"}</td>
                      <td className="num right">{mbps(item.latest?.in_mbps)}</td>
                      <td className="num right">{mbps(item.latest?.out_mbps)}</td>
                      <td>
                        <span className={qualityChip(item.latest?.quality)}>
                          {item.latest?.quality ?? "no data"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </>
  );
}
