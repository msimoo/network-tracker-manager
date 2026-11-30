import type { NetworkInterface } from "../api";

export type PortUtilization = "none" | "idle" | "light" | "busy" | "heavy" | "hot";

export function utilizationOf(port: NetworkInterface): PortUtilization {
  const rate = port.latest?.in_mbps;
  if (rate === null || rate === undefined || !port.speed_mbps) {
    return "none";
  }
  const ratio = rate / port.speed_mbps;
  if (ratio < 0.01) return "idle";
  if (ratio < 0.25) return "light";
  if (ratio < 0.55) return "busy";
  if (ratio < 0.8) return "heavy";
  return "hot";
}

function describe(port: NetworkInterface) {
  const inbound = port.latest?.in_mbps;
  const speed = port.speed_mbps ? `${port.speed_mbps} Mbps link` : "link speed unknown";
  const rate = inbound === null || inbound === undefined ? "no sample yet" : `${inbound.toFixed(1)} Mbps inbound`;
  return `Port ${port.name}, ${speed}, ${rate}`;
}

export function Faceplate({
  ports,
  selectedId,
  onSelect,
}: {
  ports: NetworkInterface[];
  selectedId: string;
  onSelect: (id: string) => void;
}) {
  if (ports.length === 0) {
    return <p className="empty">No ports have been observed on this device yet.</p>;
  }

  return (
    <>
      <div className="faceplate" role="group" aria-label="Port faceplate">
        {ports.map((port) => {
          const util = utilizationOf(port);
          const classes = ["port"];
          if (port.classification === "uplink") classes.push("is-uplink");
          if (port.oper_status !== "up") classes.push("is-down");
          return (
            <button
              key={port.id}
              type="button"
              className={classes.join(" ")}
              data-util={util}
              aria-pressed={port.id === selectedId}
              aria-label={describe(port)}
              title={`${port.name} · ${port.latest?.in_mbps?.toFixed(1) ?? "—"} Mbps in`}
              onClick={() => onSelect(port.id)}
            >
              <b>{port.if_index}</b>
            </button>
          );
        })}
      </div>
      <div className="port-legend">
        <span>
          <i style={{ background: "rgba(111,199,174,.35)" }} aria-hidden="true" /> under 25%
        </span>
        <span>
          <i style={{ background: "rgba(229,168,60,.35)" }} aria-hidden="true" /> 25–55%
        </span>
        <span>
          <i style={{ background: "rgba(229,168,60,.7)" }} aria-hidden="true" /> 55–80%
        </span>
        <span>
          <i style={{ background: "rgba(224,106,94,.65)" }} aria-hidden="true" /> over 80%
        </span>
        <span>
          <i style={{ borderStyle: "dashed" }} aria-hidden="true" /> link down
        </span>
        <span>Amber bar marks an uplink</span>
      </div>
    </>
  );
}
