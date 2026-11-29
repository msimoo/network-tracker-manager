import { useCallback, useEffect, useState } from "react";

import { ApiError, api, type NetworkDevice, type NetworkInterface, type SamplePoint } from "./api";
import { TrafficChart } from "./TrafficChart";

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

function mbps(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : value.toFixed(1);
}

export function NetworkPanel({ canPoll }: { canPoll: boolean }) {
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [interfaces, setInterfaces] = useState<NetworkInterface[]>([]);
  const [interfaceId, setInterfaceId] = useState("");
  const [points, setPoints] = useState<SamplePoint[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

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

  const loadSamples = useCallback(async (targetInterface: string) => {
    const body = await api.samples(targetInterface);
    setPoints(body.points);
  }, []);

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
    void loadSamples(interfaceId).catch((error) => setStatus(describe(error)));
  }, [interfaceId, loadSamples]);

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
        await loadSamples(interfaceId);
      }
    } catch (error) {
      setStatus(describe(error));
    } finally {
      setBusy(false);
    }
  }

  const device = devices.find((item) => item.id === deviceId) ?? null;
  const selected = interfaces.find((item) => item.id === interfaceId) ?? null;

  return (
    <section aria-labelledby="network-heading" className="panel">
      <h2 id="network-heading">Network telemetry</h2>
      {devices.length === 0 ? (
        <p className="empty">No switches are enrolled for your sites.</p>
      ) : (
        <>
          <div className="controls">
            <label>
              Network device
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
            {canPoll && (
              <button type="button" className="secondary" disabled={busy} onClick={() => void pollNow()}>
                Poll now
              </button>
            )}
          </div>

          {device && (
            <p className="device-meta">
              {device.model ?? "Unknown model"} · {device.management_address}:
              {device.snmp_port ?? 161} · {device.interface_count} interfaces
              {device.last_polled_at
                ? ` · last poll ${new Date(device.last_polled_at).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}`
                : " · not polled yet"}
              {device.status_detail ? ` · collection error: ${device.status_detail}` : ""}
            </p>
          )}

          <table className="interfaces">
            <thead>
              <tr>
                <th scope="col">Port</th>
                <th scope="col">Description</th>
                <th scope="col">Class</th>
                <th scope="col">Speed</th>
                <th scope="col">In Mbps</th>
                <th scope="col">Out Mbps</th>
                <th scope="col">Quality</th>
              </tr>
            </thead>
            <tbody>
              {interfaces.map((item) => (
                <tr key={item.id} className={item.id === interfaceId ? "selected" : undefined}>
                  <td>
                    <button
                      type="button"
                      className="link"
                      aria-pressed={item.id === interfaceId}
                      onClick={() => setInterfaceId(item.id)}
                    >
                      {item.name}
                    </button>
                  </td>
                  <td>{item.description ?? "—"}</td>
                  <td>{item.classification}</td>
                  <td>{item.speed_mbps ? `${item.speed_mbps} Mbps` : "—"}</td>
                  <td>{mbps(item.latest?.in_mbps)}</td>
                  <td>{mbps(item.latest?.out_mbps)}</td>
                  <td>
                    <span className={item.latest?.quality === "ok" ? "badge" : "badge muted"}>
                      {item.latest?.quality ?? "no data"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {selected && (
            <>
              <h3>
                Traffic — {selected.name}
                <span className="hint"> last 60 minutes</span>
              </h3>
              <TrafficChart points={points} label={selected.name} />
            </>
          )}
        </>
      )}
      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
    </section>
  );
}
