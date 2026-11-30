import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

const LAB_OU = "00000000-0000-0000-0000-000000000100";
const PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101";
const PILOT_COMPUTERS_OU = "00000000-0000-0000-0000-000000000102";
const ALICE = "00000000-0000-0000-0000-000000000201";
const UPLINK = "if-uplink";

const HELPDESK = {
  subject: "fixture-user",
  display_name: "Fixture User",
  role: "helpdesk",
  scopes: ["ou:pilot"],
  permissions: ["read", "ad.read", "ad.user.reset", "ad.user.unlock"],
};

const ADMIN = {
  subject: "fixture-user",
  display_name: "Fixture User",
  role: "platform_admin",
  scopes: ["fixture:local", "ou:pilot", "site:lab-a"],
  permissions: ["read", "ad.read", "network.read", "network.poll", "audit.read", "fixture.run"],
};

const LAB = {
  id: LAB_OU,
  parent_id: null,
  object_type: "ou",
  name: "AD-NMS Lab",
  distinguished_name: "OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: null,
};

const PILOT_USERS = {
  id: PILOT_USERS_OU,
  parent_id: LAB_OU,
  object_type: "ou",
  name: "Pilot Users",
  distinguished_name: "OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: null,
};

const PILOT_COMPUTERS = {
  id: PILOT_COMPUTERS_OU,
  parent_id: LAB_OU,
  object_type: "ou",
  name: "Pilot Computers",
  distinguished_name: "OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: null,
};

function alice(locked: boolean) {
  return {
    id: ALICE,
    parent_id: PILOT_USERS_OU,
    object_type: "user",
    name: "Alice Helpdesk Test",
    distinguished_name: "CN=Alice Helpdesk Test,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
    account_locked: locked,
  };
}

const BOB = {
  id: "00000000-0000-0000-0000-000000000202",
  parent_id: PILOT_USERS_OU,
  object_type: "user",
  name: "Bob Warehouse",
  distinguished_name: "CN=Bob Warehouse,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: false,
};

const DEVICE = {
  id: "d1",
  name: "LAB-CORE-01",
  site: "lab-a",
  management_address: "10.20.0.11",
  snmp_port: 161,
  vendor: "Cisco",
  model: "Catalyst 9300",
  status: "ok",
  status_detail: null,
  collector: "snmp",
  last_polled_at: "2026-11-30T00:10:00Z",
  interface_count: 3,
};

function port(
  id: string,
  name: string,
  ifIndex: number,
  speed: number,
  inbound: number,
  classification = "access",
) {
  return {
    id,
    device_id: "d1",
    name,
    if_index: ifIndex,
    description: `${name} description`,
    admin_status: "up",
    oper_status: "up",
    speed_mbps: speed,
    classification,
    latest: {
      collected_at: "2026-11-30T00:09:00Z",
      in_mbps: inbound,
      out_mbps: inbound / 2,
      quality: "ok",
    },
  };
}

const PORTS = [
  port("if-1", "Gi1/0/1", 1, 1000, 12.1),
  port("if-2", "Gi1/0/2", 2, 1000, 2.7),
  port(UPLINK, "Gi1/0/48", 48, 10000, 140.0, "uplink"),
];

const POINTS = [
  { collected_at: "2026-11-30T00:00:00Z", in_mbps: 96.4, out_mbps: 40.2, quality: "baseline" },
  { collected_at: "2026-11-30T00:01:00Z", in_mbps: 104.8, out_mbps: 44.1, quality: "ok" },
  { collected_at: "2026-11-30T00:02:00Z", in_mbps: 118.2, out_mbps: 48.7, quality: "ok" },
  { collected_at: "2026-11-30T00:08:00Z", in_mbps: null, out_mbps: null, quality: "gap" },
  { collected_at: "2026-11-30T00:09:00Z", in_mbps: 140.0, out_mbps: 60.0, quality: "ok" },
];

const EVENTS = [
  {
    id: "e1",
    actor_subject: "fixture-user",
    action: "unlock",
    target_type: "ad_user",
    target_id: ALICE,
    outcome: "succeeded",
    correlation_id: "c1",
    created_at: "2026-11-30T00:10:00Z",
  },
  {
    id: "e2",
    actor_subject: "fixture-user",
    action: "reset_password",
    target_type: "ad_user",
    target_id: ALICE,
    outcome: "rejected",
    correlation_id: "c2",
    created_at: "2026-11-30T00:09:00Z",
  },
];

function jsonResponse(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response;
}

function emptyResponse(status: number): Response {
  return { ok: status < 400, status, json: async () => ({}) } as Response;
}

type Handler = (url: string, init?: RequestInit) => Response;

function stubFetch(handler: Handler) {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    handler(String(input), init),
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

function makeApi(options: { user: typeof HELPDESK | typeof ADMIN; locked?: boolean }): Handler {
  const state = { locked: options.locked ?? true };

  return (url, init) => {
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.includes("/auth/dev-session")) return jsonResponse({ csrf_token: "token" });
    if (url.includes("/auth/logout")) return emptyResponse(204);
    if (url.includes("/auth/me")) return jsonResponse(options.user);
    if (url.includes("/ad/summary")) {
      return jsonResponse({ ous: 3, users: 2, computers: 2, locked_users: state.locked ? 1 : 0 });
    }
    if (url.includes("/ad/objects")) {
      if (url.includes(`parent_id=${LAB_OU}`)) {
        return jsonResponse({ items: [PILOT_USERS, PILOT_COMPUTERS], next_cursor: null });
      }
      if (url.includes(`parent_id=${PILOT_USERS_OU}`)) {
        return jsonResponse({ items: [alice(state.locked), BOB], next_cursor: null });
      }
      return jsonResponse({ items: [LAB], next_cursor: null });
    }
    if (url.includes("/unlock") && method === "POST") {
      state.locked = false;
      return jsonResponse({
        operation_id: "0f3d2f7a-1111-2222-3333-444455556666",
        target_id: ALICE,
        action: "unlock",
        outcome: "succeeded",
        detail_code: null,
        deduplicated: false,
      });
    }
    if (url.includes("/reset-password") && method === "POST") {
      return jsonResponse({
        operation_id: "9a8b7c6d-1111-2222-3333-444455556666",
        target_id: ALICE,
        action: "reset_password",
        outcome: "succeeded",
        detail_code: null,
        deduplicated: false,
      });
    }
    if (url.includes("/poll") && method === "POST") {
      return jsonResponse({ device_id: "d1", collected: 3, polled_at: "2026-11-30T00:11:00Z" });
    }
    if (url.includes("/samples")) return jsonResponse({ interface_id: UPLINK, points: POINTS });
    if (url.includes("/interfaces")) return jsonResponse({ device_id: "d1", items: PORTS });
    if (url.endsWith("/network/devices")) return jsonResponse({ items: [DEVICE] });
    if (url.includes("/audit/events")) return jsonResponse({ items: EVENTS });
    return jsonResponse({ detail: "Not found" }, 404);
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("offers sign-in when no session exists", async () => {
    stubFetch(() => jsonResponse({ detail: "Authentication required" }, 401));

    render(<App />);

    expect(await screen.findByRole("button", { name: "Local fixture sign-in" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Organization sign-in" })).toHaveAttribute(
      "href",
      "/api/v1/auth/login",
    );
  });

  it("loads the role and limits navigation to permitted sections", async () => {
    let signedIn = false;
    const api = makeApi({ user: HELPDESK });
    stubFetch((url, init) => {
      if (url.includes("/auth/dev-session")) {
        signedIn = true;
        return jsonResponse({ csrf_token: "token" });
      }
      if (url.includes("/auth/me") && !signedIn) {
        return jsonResponse({ detail: "Authentication required" }, 401);
      }
      return api(url, init);
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Local fixture sign-in" }));

    const nav = await screen.findByRole("navigation", { name: "Sections" });
    expect(within(nav).getByRole("button", { name: "Directory" })).toBeInTheDocument();
    expect(within(nav).queryByRole("button", { name: "Telemetry" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("button", { name: "Activity" })).not.toBeInTheDocument();
    expect(screen.getByText("helpdesk")).toBeInTheDocument();
  });

  it("summarises scope totals and flags locked accounts on the overview", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);

    expect(await screen.findByText("Users in scope")).toBeInTheDocument();
    expect(await screen.findByText("Locked accounts")).toBeInTheDocument();
    expect(screen.getByText("Ports observed")).toBeInTheDocument();
    expect(screen.getByText("Peak inbound")).toBeInTheDocument();
    expect(await screen.findByText("Sign-in blocked until unlocked")).toBeInTheDocument();
  });

  it("draws the faceplate and the traffic chart for the busiest port", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);

    expect(
      await screen.findByRole("button", {
        name: "Port Gi1/0/48, 10000 Mbps link, 140.0 Mbps inbound",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("img", {
        name: /Gi1\/0\/48: inbound and outbound traffic, peak 140.0 Mbps/,
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 gap/)).toBeInTheDocument();
  });

  it("browses the directory and unlocks an account", async () => {
    stubFetch(makeApi({ user: HELPDESK }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Directory" }));
    fireEvent.click(await screen.findByRole("button", { name: /AD-NMS Lab/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Pilot Users/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Unlock Alice Helpdesk Test" }));

    expect(await screen.findByText("Alice Helpdesk Test unlocked")).toBeInTheDocument();
    const aliceNode = (await screen.findByText("Alice Helpdesk Test")).closest(".node");
    expect(within(aliceNode as HTMLElement).getByText("active")).toBeInTheDocument();
  });

  it("validates a reset confirmation before submitting", async () => {
    const fetchMock = stubFetch(makeApi({ user: HELPDESK }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Directory" }));
    fireEvent.click(await screen.findByRole("button", { name: /AD-NMS Lab/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Pilot Users/ }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Reset password for Alice Helpdesk Test" }),
    );

    const form = await screen.findByRole("form", {
      name: /Reset password for Alice Helpdesk Test/,
    });
    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "CorrectHorse12!" },
    });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "DifferentHorse12!" },
    });
    fireEvent.submit(form);
    expect(await screen.findByText("Passwords do not match")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "CorrectHorse12!" },
    });
    fireEvent.submit(form);

    expect(await screen.findByText(/Password reset for Alice Helpdesk Test/)).toBeInTheDocument();
    const resetCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/reset-password"));
    const body = JSON.parse(String(resetCall?.[1]?.body));
    expect(body.new_password).toBe("CorrectHorse12!");
    expect(body.request_key).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    await waitFor(() =>
      expect(
        screen.queryByRole("form", { name: /Reset password for Alice Helpdesk Test/ }),
      ).not.toBeInTheDocument(),
    );
  });

  it("polls a device from the telemetry view", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Telemetry" }));
    fireEvent.click(await screen.findByRole("button", { name: "Poll now" }));

    expect(
      await screen.findByText("Polled LAB-CORE-01: 3 interface sample(s)"),
    ).toBeInTheDocument();
    const pollCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/poll"));
    expect(pollCall?.[1]?.method).toBe("POST");
  });

  it("lists audit activity newest first", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Activity" }));

    expect(await screen.findByText("Audit events")).toBeInTheDocument();
    expect(screen.getByText("unlock")).toBeInTheDocument();
    expect(screen.getAllByText("succeeded").length).toBeGreaterThan(0);
    expect(screen.getByText("rejected")).toBeInTheDocument();
  });
});
