import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type NetworkDevice,
  type NetworkInterface,
  type SamplePoint,
} from "../api";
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

export function NetworkView({ canPoll }: { canPoll: boolean }) {
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [interfaces, setInterfaces] = useState<NetworkInterface[]>([]);
  const [interfaceId, setInterfaceId] = useState("");
  const [points, setPoints] = useState<SamplePoint[]>([]);
  const [windowMinutes, setWindowMinutes] = useState(1440);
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

  const loadSamples = useCallback(async (targetInterface: string, minutes: number) => {
    const body = await api.samples(targetInterface, minutes);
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
              </div>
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
                      <td className="num">{item.classification}</td>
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
