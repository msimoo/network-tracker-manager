import type { SamplePoint } from "../api";

const WIDTH = 720;
const HEIGHT = 220;
const PAD_X = 52;
const PAD_Y = 24;

type SeriesKey = "in_mbps" | "out_mbps";

type Run = { index: number; value: number }[];

function buildRuns(points: SamplePoint[], key: SeriesKey): Run[] {
  const runs: Run[] = [];
  let current: Run = [];
  points.forEach((point, index) => {
    const value = point[key];
    if (value === null || value === undefined) {
      if (current.length > 0) {
        runs.push(current);
        current = [];
      }
      return;
    }
    current.push({ index, value });
  });
  if (current.length > 0) {
    runs.push(current);
  }
  return runs;
}

function niceStep(value: number) {
  if (value <= 0) {
    return 1;
  }
  const magnitude = 10 ** Math.floor(Math.log10(value));
  const fraction = value / magnitude;
  const steps = [1, 2, 2.5, 5, 10];
  const step = steps.find((candidate) => fraction <= candidate) ?? 10;
  return step * magnitude;
}

function clock(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function TrafficChart({
  points,
  label,
  emptyHint,
}: {
  points: SamplePoint[];
  label: string;
  emptyHint?: string;
}) {
  if (points.length === 0) {
    return <p className="empty">{emptyHint ?? "No samples in the selected window."}</p>;
  }

  const peak = points.reduce(
    (highest, point) => Math.max(highest, point.in_mbps ?? 0, point.out_mbps ?? 0),
    0,
  );
  // Four even bands, each a round number, so the axis reads 0/5/10/15/20
  // instead of 0/3.75/7.5/11.25/15.
  const band = niceStep(Math.max(peak, 1) / 4);
  const scaleMax = band * 4;
  const plotWidth = WIDTH - PAD_X * 2;
  const plotHeight = HEIGHT - PAD_Y * 2;

  const x = (index: number) =>
    PAD_X + (points.length <= 1 ? 0 : (index / (points.length - 1)) * plotWidth);
  const y = (value: number) => PAD_Y + (1 - value / scaleMax) * plotHeight;

  const series: { key: SeriesKey; color: string; name: string }[] = [
    { key: "in_mbps", color: "#e5a83c", name: "Inbound" },
    { key: "out_mbps", color: "#6fc7ae", name: "Outbound" },
  ];

  const interruptions = points.filter(
    (point) => point.quality !== "ok" && point.quality !== "baseline",
  );
  const summary = ["baseline", "gap", "counter_reset", "out_of_order"].map((quality) => ({
    quality,
    count: points.filter((point) => point.quality === quality).length,
  }));

  return (
    <figure className="chart">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`${label}: inbound and outbound traffic, peak ${peak.toFixed(1)} Mbps`}
      >
        {[0, 0.25, 0.5, 0.75, 1].map((fraction) => {
          const value = scaleMax * fraction;
          return (
            <g key={fraction}>
              <line
                x1={PAD_X}
                x2={WIDTH - PAD_X}
                y1={y(value)}
                y2={y(value)}
                stroke="#1a262c"
                strokeWidth={1}
              />
              <text x={PAD_X - 10} y={y(value) + 4} textAnchor="end" fill="#7d9199" fontSize={11}>
                {value >= 1000
                ? `${(value / 1000).toFixed(value % 1000 === 0 ? 0 : 1)}k`
                : Number.isInteger(value)
                  ? value.toFixed(0)
                  : value.toFixed(1)}
              </text>
            </g>
          );
        })}

        {interruptions.map((point) => {
          const index = points.indexOf(point);
          return (
            <line
              key={`interrupt-${point.collected_at}`}
              x1={x(index)}
              x2={x(index)}
              y1={PAD_Y}
              y2={HEIGHT - PAD_Y}
              stroke="#e06a5e"
              strokeWidth={1}
              strokeDasharray="3 4"
              opacity={0.6}
            />
          );
        })}

        {series.map((item) =>
          buildRuns(points, item.key).map((run, runIndex) => {
            if (run.length === 1) {
              return (
                <circle
                  key={`${item.key}-${runIndex}`}
                  cx={x(run[0].index)}
                  cy={y(run[0].value)}
                  r={2}
                  fill={item.color}
                />
              );
            }
            return (
              <polyline
                key={`${item.key}-${runIndex}`}
                points={run.map((entry) => `${x(entry.index)},${y(entry.value)}`).join(" ")}
                fill="none"
                stroke={item.color}
                strokeWidth={1.8}
                strokeLinejoin="round"
              />
            );
          }),
        )}

        <text x={PAD_X} y={HEIGHT - 6} fill="#7d9199" fontSize={11}>
          {clock(points[0].collected_at)}
        </text>
        <text x={WIDTH - PAD_X} y={HEIGHT - 6} textAnchor="end" fill="#7d9199" fontSize={11}>
          {clock(points[points.length - 1].collected_at)}
        </text>
        <text x={PAD_X} y={14} fill="#7d9199" fontSize={11}>
          Mbps
        </text>
      </svg>

      <figcaption>
        <span className="legend">
          {series.map((item) => (
            <span key={item.key}>
              <i style={{ background: item.color }} aria-hidden="true" /> {item.name}
            </span>
          ))}
        </span>
        <span className="quality-summary">
          {points.length} points
          {summary
            .filter((entry) => entry.count > 0)
            .map((entry) => ` · ${entry.count} ${entry.quality.replaceAll("_", " ")}`)
            .join("")}
        </span>
      </figcaption>
    </figure>
  );
}
