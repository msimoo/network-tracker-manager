import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { SamplePoint } from "./api";
import { TrafficChart } from "./components/TrafficChart";

const POINTS: SamplePoint[] = [
  { collected_at: "2026-11-30T00:00:00Z", in_mbps: 96.4, out_mbps: 40.2, quality: "baseline" },
  { collected_at: "2026-11-30T00:01:00Z", in_mbps: 104.8, out_mbps: 44.1, quality: "ok" },
  { collected_at: "2026-11-30T00:02:00Z", in_mbps: 118.2, out_mbps: 48.7, quality: "ok" },
  { collected_at: "2026-11-30T00:08:00Z", in_mbps: null, out_mbps: null, quality: "gap" },
  { collected_at: "2026-11-30T00:09:00Z", in_mbps: 140.0, out_mbps: 60.0, quality: "ok" },
];

describe("TrafficChart", () => {
  it("breaks the line at missing points instead of bridging the gap", () => {
    const { container } = render(<TrafficChart points={POINTS} label="Gi1/0/48" />);

    expect(container.querySelectorAll("polyline")).toHaveLength(2);
    expect(container.querySelectorAll("circle")).toHaveLength(2);
    expect(container.querySelectorAll("line[stroke-dasharray]")).toHaveLength(1);
  });

  it("labels the peak and rounds the axis", () => {
    const { container } = render(<TrafficChart points={POINTS} label="Gi1/0/48" />);

    expect(container.querySelector("svg")?.getAttribute("aria-label")).toContain(
      "peak 140.0 Mbps",
    );
    expect(container.textContent).toContain("Mbps");
  });

  it("explains an empty window instead of drawing an empty axis", () => {
    const { container } = render(<TrafficChart points={[]} label="Gi1/0/48" />);

    expect(container.textContent).toContain("No samples in the selected window.");
    expect(container.querySelector("svg")).toBeNull();
  });
});
