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
  permissions: [
    "read",
    "ad.read",
    "network.read",
    "network.poll",
    "audit.read",
    "ad.user.unlock",
    "ad.user.reset",
    "ad.user.enable",
    "ad.user.move",
    "ad.user.disable",
    "ad.user.disable.approve",
    "endpoint.read",
    "network.configure",
    "platform.configure",
    "alert.read",
    "alert.manage",
    "alert.configure",
    "fixture.run",
  ],
};

const ENDPOINT_OPERATOR = {
  ...ADMIN,
  role: "endpoint_operator",
  subject: "fixture-endpoint",
  display_name: "E. Operator",
  permissions: ["read", "endpoint.read", "endpoint.change"],
};

const APPROVER = {
  ...ADMIN,
  subject: "fixture-approver",
  display_name: "A. Approver",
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
    enabled: true,
    last_logon_at: "2026-07-22T00:00:00Z",
  };
}

const CAROL_DISABLED = {
  id: "00000000-0000-0000-0000-000000000206",
  parent_id: PILOT_USERS_OU,
  object_type: "user",
  name: "Carol Disabled",
  distinguished_name: "CN=Carol Disabled,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: false,
  enabled: false,
  last_logon_at: "2026-03-01T00:00:00Z",
};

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

const ENDPOINT = {
  id: "ep-1",
  hostname: "LAB-CLIENT-01",
  site: "lab-a",
  os_name: "Windows 11 Pro",
  os_version: "10.0.22631",
  status: "ok",
  last_error: null,
  last_seen_at: "2026-11-30T00:10:00Z",
  snapshot_at: "2026-11-30T00:10:00Z",
  snapshot_status: "succeeded",
  item_count: 2,
};

const INVENTORY = {
  endpoint_id: "ep-1",
  collected_at: "2026-11-30T00:10:00Z",
  status: "succeeded",
  detail: null,
  os_name: "Windows 11 Pro",
  os_version: "10.0.22631",
  item_count: 2,
  items: [
    { name: "7-Zip", version: "23.01", publisher: "Igor Pavlov", registry_view: "64" },
    { name: "Microsoft Edge", version: "120.0", publisher: "Microsoft", registry_view: "64" },
  ],
};

const ALERT = {
  id: "alert-1",
  rule_key: "port_down",
  severity: "critical",
  state: "open",
  subject_type: "interface",
  subject_id: UPLINK,
  subject_label: "LAB-CORE-01 Gi1/0/48",
  site: "lab-a",
  summary: "Gi1/0/48 on LAB-CORE-01 has no link",
  detail: null,
  value: null,
  threshold: null,
  occurrences: 3,
  first_seen: "2026-11-30T00:00:00Z",
  last_seen: "2026-11-30T00:14:00Z",
  acknowledged_by: null,
  acknowledged_at: null,
  resolved_by: null,
  resolved_at: null,
  resolution: null,
};

const ALERTS = {
  counts: { open: 1, acknowledged: 0, critical: 1, warning: 0 },
  items: [ALERT],
};

const ALERT_RULES = {
  items: [
    {
      key: "port_down",
      label: "Port down",
      description: "A port that is administratively up has no link.",
      severity: "warning",
      threshold: null,
      unit: null,
      enabled: true,
    },
    {
      key: "port_utilisation",
      label: "Port utilisation",
      description: "Inbound throughput as a percentage of link speed.",
      severity: "warning",
      threshold: 85,
      unit: "percent",
      enabled: true,
    },
  ],
};

const CREDENTIALS = {
  configured: true,
  items: [
    {
      id: "cred-1",
      name: "lab-profile",
      username: "adnms-probe",
      auth_protocol: "sha",
      priv_protocol: "aes128",
      device_count: 1,
    },
  ],
};

const DRIFT = {
  endpoint_id: "ep-1",
  current_at: "2026-11-30T00:10:00Z",
  baseline_at: "2026-11-23T00:10:00Z",
  added: [{ name: "New Tool", version: "2.0", publisher: "Vendor", registry_view: "64" }],
  removed: [{ name: "Old Tool", version: "1.0", publisher: "Vendor", registry_view: "64" }],
  upgraded: [{ name: "7-Zip", from_version: "22.00", to_version: "23.01" }],
  unchanged: 1,
};

const STATUS = {
  integrations: [
    { key: "ad", label: "Active Directory", mode: "fixture", ready: true, detail: "In-memory fixture tree; no domain controller is contacted" },
    { key: "snmp", label: "SNMP telemetry", mode: "disabled", ready: false, detail: "1 device(s) enrolled, collection disabled" },
    { key: "winrm", label: "Endpoint inventory", mode: "disabled", ready: false, detail: "1 endpoint(s) enrolled, collection disabled" },
    { key: "oidc", label: "Sign-in", mode: "disabled", ready: false, detail: "Fixture sessions only; no identity provider configured" },
    { key: "retention", label: "Telemetry retention", mode: "live", ready: true, detail: "90-day window, purged nightly" },
  ],
  counts: { devices: 1, interfaces: 3, samples: 34, endpoints: 1, pending_plans: 1, audit_events: 2 },
  roadmap: [
    { title: "Reviewed bulk disable", status: "done", detail: "Frozen target list and a second approver." },
    { title: "LDAPS cutover", status: "ready", detail: "Adapter and preflight are ready; needs the lab DC." },
    { title: "Monthly partitioning for interface_samples", status: "planned", detail: "Retention works; partitioning is next." },
  ],
  generated_at: "2026-11-30T00:15:00Z",
};

const CANDIDATES = {
  cutoff_days: 90,
  margin_days: 14,
  can_disable: true,
  items: [
    {
      id: ALICE,
      name: "Alice Helpdesk Test",
      distinguished_name: "CN=Alice Helpdesk Test,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
      last_logon_at: "2026-07-22T00:00:00Z",
      days_inactive: 131,
      status: "candidate",
      reason: null,
    },
    {
      id: "00000000-0000-0000-0000-000000000204",
      name: "svc-backup",
      distinguished_name: "CN=svc-backup,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
      last_logon_at: "2025-10-26T00:00:00Z",
      days_inactive: 400,
      status: "excluded",
      reason: "service_account",
    },
  ],
};

const PLAN = {
  id: "plan-1",
  action: "ad.disable",
  state: "awaiting_approval",
  requested_by: "fixture-user",
  approved_by: null,
  digest: "a".repeat(64),
  parameters: { cutoff_days: 90, margin_days: 14 },
  accepted: [
    {
      id: ALICE,
      name: "Alice Helpdesk Test",
      distinguished_name: "CN=Alice Helpdesk Test,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
      last_logon_at: "2026-07-22T00:00:00Z",
      days_inactive: 131,
    },
  ],
  excluded: [],
  results: [],
  result_summary: null,
  created_at: "2026-11-30T00:00:00Z",
  approved_at: null,
  expires_at: "2026-12-01T00:00:00Z",
};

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

type SessionUser = {
  subject: string;
  display_name: string;
  role: string;
  scopes: string[];
  permissions: string[];
};

function makeApi(options: {
  user: SessionUser;
  locked?: boolean;
  inventoryMissing?: boolean;
}): Handler {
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
        return jsonResponse({ items: [alice(state.locked), BOB, CAROL_DISABLED], next_cursor: null });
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
    if (url.endsWith("/network/devices") && method === "GET") {
      return jsonResponse({ items: [DEVICE] });
    }
    if (url.includes("/audit/events")) return jsonResponse({ items: EVENTS });
    if (url.endsWith("/alerts/summary")) return jsonResponse({ counts: ALERTS.counts });
    if (url.includes("/alerts/rules/") && method === "PATCH") {
      const patch = JSON.parse(String(init?.body ?? "{}"));
      const rule = ALERT_RULES.items.find((item) => url.includes(item.key)) ?? ALERT_RULES.items[0];
      return jsonResponse({ ...rule, ...patch });
    }
    if (url.endsWith("/alerts/rules")) return jsonResponse(ALERT_RULES);
    if (url.includes("/alerts/") && url.includes("/acknowledge")) {
      return jsonResponse({
        ...ALERT,
        state: "acknowledged",
        acknowledged_by: options.user.subject,
      });
    }
    if (url.includes("/alerts/") && url.includes("/resolve")) {
      return jsonResponse({ ...ALERT, state: "resolved", resolution: "manual" });
    }
    if (url.includes("/alerts/sweep")) return jsonResponse({ counts: ALERTS.counts });
    if (url.includes("/alerts?")) return jsonResponse(ALERTS);
    if (url.endsWith("/network/credentials") && method === "GET") {
      return jsonResponse(CREDENTIALS);
    }
    if (url.endsWith("/network/credentials") && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      return jsonResponse(
        {
          id: "cred-2",
          name: body.name,
          username: body.username,
          auth_protocol: body.auth_protocol,
          priv_protocol: body.priv_protocol,
          device_count: 0,
        },
        201,
      );
    }
    if (url.includes("/network/credentials/") && method === "DELETE") {
      return emptyResponse(204);
    }
    if (url.includes("/drift")) return jsonResponse(DRIFT);
    if (url.includes("/ad/stale-candidates")) return jsonResponse(CANDIDATES);
    if (url.endsWith("/api/v1/status")) return jsonResponse(STATUS);
    if (url.includes("/enable") && method === "POST") {
      return jsonResponse({
        operation_id: "en-1",
        target_id: "00000000-0000-0000-0000-000000000206",
        action: "enable",
        outcome: "succeeded",
        detail_code: null,
        deduplicated: false,
      });
    }
    if (url.includes("/move") && method === "POST") {
      return jsonResponse({
        operation_id: "mv-1",
        target_id: ALICE,
        action: "move",
        outcome: "succeeded",
        detail_code: null,
        new_distinguished_name:
          "CN=Alice Helpdesk Test,OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test",
        deduplicated: false,
      });
    }
    if (url.includes("/network/devices") && method === "POST") {
      return jsonResponse(
        { ...DEVICE, id: "d2", name: "LAB-EDGE-02", management_address: "10.20.0.12" },
        201,
      );
    }
    if (url.includes("/network/devices/") && method === "DELETE") {
      return { ok: true, status: 204, json: async () => ({}) } as Response;
    }
    if (url.includes("/network/interfaces/") && method === "PATCH") {
      return jsonResponse({ ...PORTS[0], classification: "uplink" });
    }
    if (url.endsWith("/api/v1/endpoints") && method === "POST") {
      return jsonResponse(
        { ...ENDPOINT, id: "ep-2", hostname: "LAB-CLIENT-02", item_count: 0 },
        201,
      );
    }
    if (url.includes("/operations/") && method === "POST") {
      return jsonResponse({ operation: "purge-samples", detail: "removed 0 sample(s)", value: 0 });
    }
    if (url.includes("/plans/") && url.includes("/cancel") && method === "POST") {
      return jsonResponse({ ...PLAN, state: "cancelled" });
    }
    if (url.includes("/inventory-jobs") && method === "POST") {
      return jsonResponse({ operation_id: "op-1", endpoint_id: "ep-1", status: "queued" }, 202);
    }
    if (url.includes("/inventory")) {
      return options.inventoryMissing
        ? jsonResponse({ detail: "No inventory snapshot yet" }, 404)
        : jsonResponse(INVENTORY);
    }
    if (url.endsWith("/api/v1/endpoints")) {
      return jsonResponse({ collector_ready: true, items: [ENDPOINT] });
    }
    if (url.includes("/plans") && method === "POST" && url.endsWith("/plans")) {
      return jsonResponse({ ...PLAN, state: "draft", requested_by: options.user.subject }, 201);
    }
    if (url.includes("/submit") && method === "POST") {
      return jsonResponse({ ...PLAN, requested_by: options.user.subject });
    }
    if (url.includes("/approve") && method === "POST") {
      return jsonResponse({
        ...PLAN,
        state: "succeeded",
        approved_by: options.user.subject,
        results: [
          {
            target_id: ALICE,
            target_name: "Alice Helpdesk Test",
            outcome: "disabled",
            detail_code: null,
            created_at: "2026-11-30T00:12:00Z",
          },
        ],
        result_summary: { disabled: 1, skipped: 0, failed: 0 },
      });
    }
    if (url.includes("/plans")) return jsonResponse([PLAN]);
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

  it("lists inactivity candidates and drafts a plan", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));

    expect(await screen.findByText("svc-backup")).toBeInTheDocument();
    expect(screen.getByText("service account")).toBeInTheDocument();
    expect(screen.getByRole("combobox")).toHaveValue("90");
    fireEvent.click(screen.getByLabelText("Select Alice Helpdesk Test"));
    expect(screen.getByLabelText("Select Alice Helpdesk Test")).toBeChecked();
    expect(screen.getByLabelText("Select svc-backup")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Create plan" }));

    expect(await screen.findByText(/Plan drafted for 1 account/)).toBeInTheDocument();
    const createCall = fetchMock.mock.calls.find(
      ([url, init]) => String(url).endsWith("/plans") && init?.method === "POST",
    );
    expect(JSON.parse(String(createCall?.[1]?.body)).target_ids).toEqual([ALICE]);
    expect(await screen.findByText("1 accepted · 0 excluded · requested by fixture-user")).toBeInTheDocument();
  });

  it("marks your own plan as needing a different operator", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));

    const approve = await screen.findByRole("button", { name: "Approve plan plan-1" });
    expect(approve).toBeDisabled();
    expect(approve).toHaveTextContent("Own plan");
  });

  it("approves a pending plan as a second operator", async () => {
    const fetchMock = stubFetch(makeApi({ user: APPROVER }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    fireEvent.click(await screen.findByRole("button", { name: "Approve plan plan-1" }));

    expect(await screen.findByText("Plan succeeded.")).toBeInTheDocument();
    const approveCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/approve"));
    expect(JSON.parse(String(approveCall?.[1]?.body)).digest).toBe(PLAN.digest);
  });

  it("lists endpoints and shows their stored software", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Endpoints" }));

    expect(await screen.findByRole("button", { name: "LAB-CLIENT-01" })).toBeInTheDocument();
    // 7-Zip appears in the software list and again in the drift panel.
    expect(await screen.findByText("Microsoft Edge")).toBeInTheDocument();
    expect(screen.getAllByText("7-Zip").length).toBeGreaterThan(0);
    expect(screen.getByText("2 apps")).toBeInTheDocument();
  });

  it("explains when an endpoint has no snapshot yet", async () => {
    stubFetch(makeApi({ user: ADMIN, inventoryMissing: true }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Endpoints" }));

    expect(await screen.findByText(/No inventory snapshot yet/)).toBeInTheDocument();
  });

  it("queues a collection from the endpoint view", async () => {
    const fetchMock = stubFetch(makeApi({ user: ENDPOINT_OPERATOR }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Endpoints" }));
    fireEvent.click(await screen.findByRole("button", { name: "Collect now" }));

    expect(
      await screen.findByText(/Collection queued/),
    ).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/inventory-jobs"));
    expect(call?.[1]?.method).toBe("POST");
  });

  it("enables a disabled account from the tree", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Directory" }));
    fireEvent.click(await screen.findByRole("button", { name: /AD-NMS Lab/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Pilot Users/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Enable Carol Disabled" }));

    expect(await screen.findByText("Carol Disabled enabled")).toBeInTheDocument();
  });

  it("moves an account to another OU", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Directory" }));
    fireEvent.click(await screen.findByRole("button", { name: /AD-NMS Lab/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Pilot Users/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Move Alice Helpdesk Test" }));

    const form = await screen.findByRole("form", { name: "Move Alice Helpdesk Test" });
    fireEvent.change(screen.getByLabelText("Destination OU"), {
      target: { value: PILOT_COMPUTERS_OU },
    });
    fireEvent.submit(form);

    expect(
      await screen.findByText("Moved Alice Helpdesk Test to Pilot Computers"),
    ).toBeInTheDocument();
    const moveCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/move"));
    const body = JSON.parse(String(moveCall?.[1]?.body));
    expect(body.destination_id).toBe(PILOT_COMPUTERS_OU);
    expect(body.expected_dn).toContain("OU=Pilot Users");
  });

  it("reports readiness, the roadmap, and which controls this session holds", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Status" }));

    expect(await screen.findByText("Active Directory")).toBeInTheDocument();
    expect(
      screen.getByText("In-memory fixture tree; no domain controller is contacted"),
    ).toBeInTheDocument();
    expect(screen.getByText("LDAPS cutover")).toBeInTheDocument();
    expect(screen.getByText("Pending approvals")).toBeInTheDocument();

    const collectRow = screen.getByText("Collect endpoint inventory").closest("li") as HTMLElement;
    expect(within(collectRow).getByText("locked")).toBeInTheDocument();
    const auditRow = screen.getByText("Read the audit trail").closest("li") as HTMLElement;
    expect(within(auditRow).getByText("allowed")).toBeInTheDocument();
  });

  it("enrolls a switch from the telemetry view", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Telemetry" }));
    fireEvent.click(await screen.findByRole("button", { name: "Add device" }));

    const form = await screen.findByRole("form", { name: "Enroll a network device" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "LAB-EDGE-02" } });
    fireEvent.change(within(form).getByLabelText("Site"), { target: { value: "lab-a" } });
    fireEvent.change(within(form).getByLabelText("Management address"), {
      target: { value: "10.20.0.12" },
    });
    fireEvent.submit(form);

    expect(await screen.findByText(/Enrolled LAB-EDGE-02/)).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(
      ([url, init]) => String(url).endsWith("/network/devices") && init?.method === "POST",
    );
    expect(JSON.parse(String(call?.[1]?.body)).snmp_port).toBe(161);
  });

  it("changes a port classification", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Telemetry" }));

    const select = await screen.findByLabelText("Classification for Gi1/0/1");
    fireEvent.change(select, { target: { value: "uplink" } });

    expect(await screen.findByText("Port classification set to uplink.")).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(String(call?.[1]?.body)).classification).toBe("uplink");
  });

  it("enrolls an endpoint", async () => {
    const fetchMock = stubFetch(makeApi({ user: ENDPOINT_OPERATOR }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Endpoints" }));
    fireEvent.click(await screen.findByRole("button", { name: "Add endpoint" }));

    const form = await screen.findByRole("form", { name: "Enroll an endpoint" });
    fireEvent.change(within(form).getByLabelText("Hostname"), {
      target: { value: "LAB-CLIENT-02" },
    });
    fireEvent.change(within(form).getByLabelText("Site"), { target: { value: "lab-a" } });
    fireEvent.submit(form);

    // The list refresh re-renders after the message appears, so re-query on
    // every poll instead of holding a node that React may detach.
    await waitFor(() => expect(screen.getByText(/Enrolled LAB-CLIENT-02/)).toBeInTheDocument());
    const call = fetchMock.mock.calls.find(
      ([url, init]) => String(url).endsWith("/api/v1/endpoints") && init?.method === "POST",
    );
    expect(JSON.parse(String(call?.[1]?.body)).site).toBe("lab-a");
  });

  it("runs retention on demand from the status view", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Status" }));
    fireEvent.click(await screen.findByRole("button", { name: "Run purge-samples" }));

    expect(await screen.findByText("purge-samples: removed 0 sample(s)")).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/operations/"));
    expect(String(call?.[0])).toContain("purge-samples");
  });

  it("cancels a drafted plan", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    fireEvent.click(await screen.findByLabelText("Select Alice Helpdesk Test"));
    fireEvent.click(await screen.findByRole("button", { name: "Create plan" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel plan" }));

    expect(await screen.findByText("Plan cancelled. No account was changed.")).toBeInTheDocument();
  });

  it("badges the rail with the number of active alerts", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);

    expect(await screen.findByLabelText("1 active alerts")).toBeInTheDocument();
  });

  it("shows the alert queue and acknowledges an episode", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^Alerts/ }));

    expect(
      await screen.findByText("Gi1/0/48 on LAB-CORE-01 has no link"),
    ).toBeInTheDocument();
    expect(screen.getByText("critical")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Acknowledge LAB-CORE-01 Gi1/0/48" }));

    expect(
      await screen.findByText("Acknowledged LAB-CORE-01 Gi1/0/48."),
    ).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/acknowledge"));
    expect(call?.[1]?.method).toBe("POST");
  });

  it("resolves an alert from the queue", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^Alerts/ }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Resolve LAB-CORE-01 Gi1/0/48" }),
    );

    expect(await screen.findByText("Resolved LAB-CORE-01 Gi1/0/48.")).toBeInTheDocument();
  });

  it("turns an alert rule off", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^Alerts/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Turn off Port down" }));

    expect(await screen.findByText("Port down disabled.")).toBeInTheDocument();
  });

  it("creates an encrypted SNMP credential profile", async () => {
    const fetchMock = stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Telemetry" }));
    fireEvent.click(await screen.findByRole("button", { name: "Credentials" }));

    const form = await screen.findByRole("form", { name: "Create an SNMP credential" });
    fireEvent.change(within(form).getByLabelText("Name"), {
      target: { value: "core-profile" },
    });
    fireEvent.change(within(form).getByLabelText("SNMPv3 user"), {
      target: { value: "probe2" },
    });
    fireEvent.change(within(form).getByLabelText("Auth key"), {
      target: { value: "auth-key-123" },
    });
    fireEvent.change(within(form).getByLabelText("Privacy key"), {
      target: { value: "priv-key-123" },
    });
    fireEvent.submit(form);

    expect(
      await screen.findByText(/Credential profile core-profile saved/),
    ).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(
      ([url, init]) => String(url).endsWith("/network/credentials") && init?.method === "POST",
    );
    const body = JSON.parse(String(call?.[1]?.body));
    expect(body.auth_key).toBe("auth-key-123");
    expect(body.username).toBe("probe2");
  });

  it("shows what changed between inventory snapshots", async () => {
    stubFetch(makeApi({ user: ADMIN }));

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Endpoints" }));

    expect(await screen.findByLabelText("Added software")).toBeInTheDocument();
    expect(screen.getByText("New Tool")).toBeInTheDocument();
    expect(screen.getByText("Old Tool")).toBeInTheDocument();
    expect(screen.getByText("22.00 → 23.01")).toBeInTheDocument();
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

  it("lets a DC admin search the directory and run remote PC controls", async () => {
    const dcAdmin = {
      ...ADMIN,
      role: "dc_admin",
      permissions: [
        ...ADMIN.permissions,
        "ad.user.create",
        "ad.group.manage",
        "ad.computer.manage",
        "endpoint.change",
        "endpoint.control",
        "endpoint.power",
        "endpoint.bulk",
      ],
    };
    const base = makeApi({ user: dcAdmin });
    const fetchMock = stubFetch((url, init) => {
      if (url.includes("/ad/search")) {
        return jsonResponse({ items: [BOB], next_cursor: null });
      }
      if (url.endsWith("/endpoints/sync-ad") && init?.method === "POST") {
        return jsonResponse({ site: "lab-a", created: 1, existing: 1, total_computers: 2 });
      }
      if (url.endsWith("/endpoints/ep-1/actions") && init?.method === "POST") {
        return jsonResponse({
          id: "act-1",
          endpoint_id: "ep-1",
          batch_id: null,
          actor_subject: "fixture-user",
          action: "probe",
          parameters: {},
          outcome: "succeeded",
          detail_code: null,
          output: "online · user=CORP\\alice · cpu=12%",
          created_at: "2026-11-30T00:15:00Z",
        });
      }
      if (url.endsWith("/endpoints/ep-1/actions")) {
        return jsonResponse([]);
      }
      return base(url, init);
    });

    render(<App />);

    // Directory search
    fireEvent.click(await screen.findByRole("button", { name: "Directory" }));
    fireEvent.change(await screen.findByLabelText("Search directory"), {
      target: { value: "Bob" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("Bob Warehouse")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New user" })).toBeInTheDocument();

    // Endpoints AD sync + remote probe
    fireEvent.click(screen.getByRole("button", { name: "Endpoints" }));
    fireEvent.click(await screen.findByRole("button", { name: "Sync from AD" }));
    expect(await screen.findByText(/AD sync for lab-a: 1 added/)).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Probe now" }));
    expect(await screen.findByText(/probe: online/)).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(
        ([url, init]) => String(url).endsWith("/endpoints/ep-1/actions") && init?.method === "POST",
      ),
    ).toBe(true);
  });
});
