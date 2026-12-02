export type CurrentUser = {
  subject: string;
  display_name: string;
  role: string;
  scopes: string[];
  permissions: string[];
};

export type DirectoryObject = {
  id: string;
  parent_id: string | null;
  object_type: "ou" | "user" | "computer" | "group";
  name: string;
  distinguished_name: string;
  account_locked: boolean | null;
  enabled?: boolean | null;
  last_logon_at?: string | null;
  sam_account_name?: string | null;
  dns_host_name?: string | null;
  protected?: boolean | null;
  title?: string | null;
  department?: string | null;
  telephone_number?: string | null;
  allowed_workstations?: string | null;
  account_expires_at?: string | null;
  must_change_password?: boolean | null;
};

export type LapsResponse = {
  computer_id: string;
  computer_name: string;
  account_name: string;
  password: string;
  expires_at: string | null;
};

export type BulkImportResponse = {
  dry_run: boolean;
  total: number;
  succeeded: number;
  rejected: number;
  rows: {
    row: number;
    sam_account_name: string;
    display_name: string;
    status: string;
    detail: string | null;
  }[];
};

export type DirectoryPage = {
  items: DirectoryObject[];
  next_cursor: string | null;
};

export type DirectorySummary = {
  ous: number;
  users: number;
  computers: number;
  locked_users: number;
};

export type StaleCandidate = {
  id: string;
  name: string;
  distinguished_name: string;
  last_logon_at: string | null;
  days_inactive: number | null;
  status: "candidate" | "manual_review" | "excluded";
  reason: string | null;
};

export type StaleCandidates = {
  cutoff_days: number;
  margin_days: number;
  can_disable: boolean;
  items: StaleCandidate[];
};

export type PlanTarget = {
  id: string;
  name: string;
  distinguished_name: string;
  last_logon_at: string | null;
  days_inactive: number | null;
};

export type PlanResult = {
  target_id: string;
  target_name: string;
  outcome: string;
  detail_code: string | null;
  created_at: string;
};

export type Plan = {
  id: string;
  action: string;
  state: string;
  requested_by: string;
  approved_by: string | null;
  digest: string;
  parameters: Record<string, number>;
  accepted: PlanTarget[];
  excluded: { id: string; name: string; reason: string }[];
  results: PlanResult[];
  result_summary: Record<string, number> | null;
  created_at: string;
  approved_at: string | null;
  expires_at: string | null;
};

export type EndpointSummary = {
  id: string;
  hostname: string;
  site: string;
  ip_address?: string | null;
  mac_address?: string | null;
  ad_object_id?: string | null;
  os_name: string | null;
  os_version: string | null;
  status: string;
  online?: boolean | null;
  last_probe_at?: string | null;
  logged_in_user?: string | null;
  uptime_seconds?: number | null;
  quarantined?: boolean;
  pending_reboot?: boolean | null;
  last_error: string | null;
  last_seen_at: string | null;
  snapshot_at: string | null;
  snapshot_status: string | null;
  item_count: number;
};

export type EndpointActionName =
  | "probe"
  | "gpupdate"
  | "klist_purge"
  | "message"
  | "map_printer"
  | "service_control"
  | "kill_process"
  | "software_install"
  | "software_uninstall"
  | "windows_update"
  | "bitlocker_status"
  | "defender_status"
  | "defender_scan"
  | "scheduled_task_control"
  | "disable_startup_item"
  | "disk_cleanup"
  | "power_plan"
  | "network_repair"
  | "lock_screen"
  | "restart"
  | "shutdown"
  | "logoff"
  | "wol"
  | "rename"
  | "local_admin"
  | "usb_storage"
  | "usb_whitelist_apply"
  | "toggle_rdp"
  | "quarantine"
  | "unquarantine"
  | "push_file";

export type ScheduledTaskView = { name: string; path: string; state: string };
export type StartupItemView = { name: string; command: string; location: string };
export type HardwareView = {
  manufacturer: string | null;
  model: string | null;
  serial_number: string | null;
  bios_version: string | null;
  ram_gb: number | null;
  disks: { friendly_name?: string; media_type?: string; health_status?: string; size_gb?: number }[];
};
export type GpoLinkView = {
  id: string;
  gpo_id: string;
  ou_id: string;
  ou_name: string;
  enabled: boolean;
  enforced: boolean;
  link_order: number;
};
export type GpoPolicyView = {
  id: string;
  name: string;
  description: string | null;
  status: string;
  created_by: string;
  created_at: string;
  links: GpoLinkView[];
};
export type DcHealthReport = {
  mode: string;
  dc_host: string;
  ldaps_ok: boolean;
  ldaps_latency_ms: number | null;
  replication_status: string;
  sysvol_status: string;
  dns_status: string;
  ntp_drift_ms: number;
  fsmo_roles: Record<string, string>;
  checked_at: string;
};
export type RunbookView = {
  id: string;
  name: string;
  description: string;
  script_body: string;
  requires_power: boolean;
  created_by: string;
  created_at: string;
};
export type JitGrantView = {
  id: string;
  endpoint_id: string;
  site: string;
  account: string;
  reason: string;
  granted_by: string;
  state: string;
  expires_at: string;
  revoked_at: string | null;
};
export type BlacklistView = {
  id: string;
  pattern: string;
  reason: string;
  severity: string;
  created_by: string;
};
export type BlacklistViolation = {
  endpoint_id: string;
  hostname: string;
  site: string;
  software_name: string;
  version: string | null;
  matched_pattern: string;
  severity: string;
  reason: string;
};
export type UsbWhitelistView = {
  id: string;
  device_id: string;
  label: string;
  created_by: string;
};
export type ThreatSignal = {
  code: string;
  severity: "info" | "warning" | "critical";
  title: string;
  detail: string;
  count: number;
};

export type TopologyNode = {
  id: string;
  label: string;
  kind: "gateway" | "switch" | "dc" | "server" | "department";
  ip: string | null;
  status: "online" | "offline" | "warning";
  count: number;
  detail: string | null;
};

export type TopologyGraph = {
  nodes: TopologyNode[];
  edges: { source: string; target: string }[];
};

export type NotificationChannelView = {
  id: string;
  name: string;
  channel_type: "telegram" | "teams" | "webhook" | "email";
  target_masked: string;
  min_severity: string;
  enabled: boolean;
  created_by: string;
};

export type TicketView = {
  id: string;
  title: string;
  description: string | null;
  department: string;
  priority: string;
  status: string;
  requester_name: string;
  assigned_to: string | null;
  endpoint_id: string | null;
  site: string;
  created_by: string;
  created_at: string;
};

export type AssetView = {
  id: string;
  asset_tag: string;
  device_type: string;
  hostname: string;
  serial_number: string | null;
  room_location: string | null;
  department: string;
  assigned_user: string | null;
  warranty_expires_at: string | null;
  site: string;
  notes: string | null;
};

export type FirewallBlockView = {
  id: string;
  ip_address: string;
  mac_address: string | null;
  reason: string;
  gateway_host: string;
  site: string;
  active: boolean;
  blocked_by: string;
  created_at: string;
};

export type SwitchBackupView = {
  id: string;
  device_id: string;
  device_name: string;
  site: string;
  sha256: string;
  captured_by: string;
  captured_at: string;
};

export type CertView = {
  id: string;
  host: string;
  port: number;
  site: string;
  subject: string | null;
  issuer: string | null;
  expires_at: string | null;
  days_remaining: number | null;
  status: string;
  last_error: string | null;
  checked_at: string | null;
};

export type ProcessView = {
  pid: number;
  name: string;
  memory_mb: number;
  cpu_sec: number | null;
};

export type EventLogView = {
  time_created: string;
  event_id: number;
  level: string;
  provider: string;
  message: string;
};

export type LocalAdminView = {
  name: string;
  object_class: string;
  principal_source: string;
};

export type MaintenanceWindowView = {
  id: string;
  name: string;
  site: string;
  endpoint_ids: string[];
  action: string;
  warning_message: string | null;
  scheduled_for: string;
  state: string;
  created_by: string;
  result_summary: Record<string, unknown> | null;
};

export type LanScanResult = {
  cidr: string;
  site: string;
  scanned_hosts: number;
  rogue_count: number;
  discovered: {
    ip_address: string;
    hostname: string | null;
    open_ports: number[];
    classification: "managed" | "ad_only" | "rogue";
    endpoint_id: string | null;
  }[];
};

export type BounceView = {
  id: string;
  device_id: string;
  interface_id: string;
  site: string;
  reason: string;
  state: string;
  requested_by: string;
  approved_by: string | null;
  detail: string | null;
  created_at: string;
};

export type ProbeView = {
  id: string;
  probe_type: string;
  target: string;
  site: string;
  latency_ms: number | null;
  ok: boolean;
  detail: string | null;
  probed_at: string;
};

export type DnsRecordView = {
  id: string;
  zone: string;
  name: string;
  record_type: string;
  value: string;
  ttl: number;
  site: string;
  updated_by: string;
};

export type DhcpLeaseView = {
  id: string;
  scope_name: string;
  site: string;
  ip_address: string;
  mac_address: string;
  hostname: string | null;
  reserved: boolean;
  state: string;
};

export type EndpointActionView = {
  id: string;
  endpoint_id: string;
  batch_id: string | null;
  actor_subject: string;
  action: string;
  parameters: Record<string, unknown>;
  outcome: string;
  detail_code: string | null;
  output: string | null;
  created_at: string;
};

export type BulkActionResponse = {
  batch_id: string;
  action: string;
  succeeded: number;
  failed: number;
  results: {
    endpoint_id: string;
    hostname: string;
    outcome: string;
    output: string | null;
    action_id: string | null;
  }[];
};

export type AdSyncResult = {
  site: string;
  created: number;
  existing: number;
  total_computers: number;
};

export type SessionView = {
  username: string;
  session_id: number;
  state: string;
};

export type ServiceView = {
  name: string;
  display_name: string;
  status: string;
};

export type InventoryItem = {
  name: string;
  version: string | null;
  publisher: string | null;
  registry_view: string;
};

export type Inventory = {
  endpoint_id: string;
  collected_at: string;
  status: string;
  detail: string | null;
  os_name: string | null;
  os_version: string | null;
  item_count: number;
  items: InventoryItem[];
};

export type IntegrationStatus = {
  key: string;
  label: string;
  mode: "live" | "fixture" | "disabled";
  ready: boolean;
  detail: string;
};

export type RoadmapItem = {
  title: string;
  status: "done" | "ready" | "blocked" | "planned";
  detail: string;
};

export type SystemStatus = {
  integrations: IntegrationStatus[];
  counts: {
    devices: number;
    interfaces: number;
    samples: number;
    endpoints: number;
    pending_plans: number;
    audit_events: number;
  };
  roadmap: RoadmapItem[];
  generated_at: string;
};

export type AlertCounts = {
  open: number;
  acknowledged: number;
  critical: number;
  warning: number;
};

export type AlertItem = {
  id: string;
  rule_key: string;
  severity: "critical" | "warning" | "info";
  state: "open" | "acknowledged" | "resolved";
  subject_type: string;
  subject_id: string;
  subject_label: string;
  site: string | null;
  summary: string;
  detail: string | null;
  value: number | null;
  threshold: number | null;
  occurrences: number;
  first_seen: string;
  last_seen: string;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  resolution: string | null;
};

export type AlertPage = {
  counts: AlertCounts;
  items: AlertItem[];
};

export type AlertRule = {
  key: string;
  label: string;
  description: string;
  severity: "critical" | "warning" | "info";
  threshold: number | null;
  unit: string | null;
  enabled: boolean;
};

export type SnmpCredential = {
  id: string;
  name: string;
  username: string;
  auth_protocol: string;
  priv_protocol: string;
  device_count: number;
};

export type SoftwareChange = {
  name: string;
  from_version: string | null;
  to_version: string | null;
};

export type InventoryDrift = {
  endpoint_id: string;
  current_at: string;
  baseline_at: string | null;
  added: InventoryItem[];
  removed: InventoryItem[];
  upgraded: SoftwareChange[];
  unchanged: number;
};

export type AuditEvent = {
  id: string;
  actor_subject: string;
  action: string;
  target_type: string;
  target_id: string;
  outcome: string;
  correlation_id: string;
  created_at: string;
};

export type OperationResult = {
  operation_id: string;
  target_id: string;
  action: "reset_password" | "unlock";
  outcome: "succeeded" | "failed" | "rejected";
  detail_code: string | null;
  deduplicated: boolean;
};

export type SamplePoint = {
  collected_at: string;
  in_mbps: number | null;
  out_mbps: number | null;
  quality: string;
};

export type NetworkDevice = {
  id: string;
  name: string;
  site: string;
  management_address: string;
  snmp_port: number;
  credential_id?: string | null;
  credential_name?: string | null;
  vendor: string | null;
  model: string | null;
  status: string;
  status_detail?: string | null;
  collector?: string;
  last_polled_at: string | null;
  interface_count: number;
};

export type NetworkInterface = {
  id: string;
  device_id: string;
  name: string;
  if_index: number;
  description: string | null;
  admin_status: string;
  oper_status: string;
  speed_mbps: number | null;
  classification: string;
  latest: SamplePoint | null;
};

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function csrfToken(): string {
  const prefix = "adnms_csrf=";
  const cookie = document.cookie.split("; ").find((value) => value.startsWith(prefix));
  return cookie ? decodeURIComponent(cookie.slice(prefix.length)) : "";
}

function newRequestKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID().replaceAll("-", "");
  }
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (method !== "GET" && method !== "HEAD") {
    headers.set("X-CSRF-Token", csrfToken());
  }
  const response = await fetch(path, { credentials: "same-origin", ...init, headers });
  if (!response.ok) {
    let detail = "Request failed";
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // Keep the generic message when the body is not JSON.
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  me: () => request<CurrentUser>("/api/v1/auth/me"),

  signInLocally: (
    role: "helpdesk" | "platform_admin" | "endpoint_operator" | "dc_admin",
    identity?: { subject: string; display_name: string },
  ) =>
    request<{ csrf_token: string }>("/api/v1/auth/dev-session", {
      method: "POST",
      body: JSON.stringify({
        role,
        ...identity,
        scopes:
          role === "platform_admin" || role === "dc_admin"
            ? ["fixture:local", "ou:pilot", "site:lab-a", "site:lab-b"]
            : role === "endpoint_operator"
              ? ["site:lab-a", "site:lab-b"]
              : ["ou:pilot"],
      }),
    }),

  signOut: () => request<void>("/api/v1/auth/logout", { method: "POST" }),

  adLogin: (username: string, password: string) =>
    request<{ csrf_token: string; subject: string; display_name: string; role: string }>(
      "/api/v1/auth/ad-login",
      {
        method: "POST",
        body: JSON.stringify({ username, password }),
      },
    ),

  locateUser: (q: string) =>
    request<EndpointSummary[]>(`/api/v1/endpoints/locate-user?q=${encodeURIComponent(q)}`),

  listChildren: (parentId: string | null, cursor?: string | null) => {
    const params = new URLSearchParams();
    if (parentId) {
      params.set("parent_id", parentId);
    }
    if (cursor) {
      params.set("cursor", cursor);
    }
    const query = params.toString();
    return request<DirectoryPage>(`/api/v1/ad/objects${query ? `?${query}` : ""}`);
  },

  resetPassword: (targetId: string, newPassword: string) =>
    request<OperationResult>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/reset-password`, {
      method: "POST",
      body: JSON.stringify({ request_key: newRequestKey(), new_password: newPassword }),
    }),

  enableUser: (targetId: string) =>
    request<OperationResult>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/enable`, {
      method: "POST",
      body: JSON.stringify({ request_key: newRequestKey() }),
    }),

  moveUser: (targetId: string, destinationId: string, expectedDn: string) =>
    request<{
      operation_id: string;
      target_id: string;
      outcome: string;
      detail_code: string | null;
      new_distinguished_name: string;
      deduplicated: boolean;
    }>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/move`, {
      method: "POST",
      body: JSON.stringify({
        destination_id: destinationId,
        expected_dn: expectedDn,
        request_key: newRequestKey(),
      }),
    }),

  unlock: (targetId: string) =>
    request<OperationResult>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/unlock`, {
      method: "POST",
      body: JSON.stringify({ request_key: newRequestKey() }),
    }),

  runFixtureJob: () =>
    request<{ job_id: string }>("/api/v1/fixtures/jobs", {
      method: "POST",
      body: JSON.stringify({ payload: "browser-demo" }),
    }),

  devices: () => request<{ items: NetworkDevice[] }>("/api/v1/network/devices"),

  createDevice: (payload: {
    name: string;
    site: string;
    management_address: string;
    snmp_port: number;
    credential_id?: string | null;
  }) =>
    request<NetworkDevice>("/api/v1/network/devices", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteDevice: (deviceId: string) =>
    request<void>(`/api/v1/network/devices/${encodeURIComponent(deviceId)}`, {
      method: "DELETE",
    }),

  updateDevice: (
    deviceId: string,
    payload: {
      name?: string;
      site?: string;
      management_address?: string;
      snmp_port?: number;
      credential_id?: string | null;
    },
  ) =>
    request<NetworkDevice>(`/api/v1/network/devices/${encodeURIComponent(deviceId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  credentials: () =>
    request<{ configured: boolean; items: SnmpCredential[] }>("/api/v1/network/credentials"),

  createCredential: (payload: {
    name: string;
    username: string;
    auth_protocol: string;
    priv_protocol: string;
    auth_key: string;
    priv_key: string;
  }) =>
    request<SnmpCredential>("/api/v1/network/credentials", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteCredential: (credentialId: string) =>
    request<void>(`/api/v1/network/credentials/${encodeURIComponent(credentialId)}`, {
      method: "DELETE",
    }),

  alerts: (state: "active" | "open" | "acknowledged" | "resolved" | "all" = "active") =>
    request<AlertPage>(`/api/v1/alerts?state=${state}`),

  alertSummary: () => request<{ counts: AlertCounts }>("/api/v1/alerts/summary"),

  acknowledgeAlert: (alertId: string) =>
    request<AlertItem>(`/api/v1/alerts/${encodeURIComponent(alertId)}/acknowledge`, {
      method: "POST",
    }),

  resolveAlert: (alertId: string) =>
    request<AlertItem>(`/api/v1/alerts/${encodeURIComponent(alertId)}/resolve`, {
      method: "POST",
    }),

  alertRules: () => request<{ items: AlertRule[] }>("/api/v1/alerts/rules"),

  updateAlertRule: (
    key: string,
    payload: { enabled?: boolean; severity?: string; threshold?: number },
  ) =>
    request<AlertRule>(`/api/v1/alerts/rules/${encodeURIComponent(key)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  sweepAlerts: () =>
    request<{ counts: AlertCounts }>("/api/v1/alerts/sweep", { method: "POST" }),

  drift: (endpointId: string) =>
    request<InventoryDrift>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/drift`),

  setClassification: (interfaceId: string, classification: string) =>
    request<NetworkInterface>(`/api/v1/network/interfaces/${encodeURIComponent(interfaceId)}`, {
      method: "PATCH",
      body: JSON.stringify({ classification }),
    }),

  createEndpoint: (hostname: string, site: string) =>
    request<EndpointSummary>("/api/v1/endpoints", {
      method: "POST",
      body: JSON.stringify({ hostname, site }),
    }),

  deleteEndpoint: (endpointId: string) =>
    request<void>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}`, { method: "DELETE" }),

  cancelPlan: (planId: string) =>
    request<Plan>(`/api/v1/plans/${encodeURIComponent(planId)}/cancel`, { method: "POST" }),

  runOperation: (name: "purge-samples" | "maintain-partitions" | "forward-audit") =>
    request<{ operation: string; detail: string; value: number | null }>(
      `/api/v1/operations/${name}`,
      { method: "POST" },
    ),

  interfaces: (deviceId: string) =>
    request<{ device_id: string; items: NetworkInterface[] }>(
      `/api/v1/network/devices/${encodeURIComponent(deviceId)}/interfaces`,
    ),

  samples: (interfaceId: string, minutes = 60) =>
    request<{ interface_id: string; points: SamplePoint[] }>(
      `/api/v1/network/interfaces/${encodeURIComponent(interfaceId)}/samples?minutes=${minutes}`,
    ),

  poll: (deviceId: string) =>
    request<{ device_id: string; collected: number; polled_at: string }>(
      `/api/v1/network/devices/${encodeURIComponent(deviceId)}/poll`,
      { method: "POST" },
    ),

  summary: () => request<DirectorySummary>("/api/v1/ad/summary"),

  events: (limit = 20) => request<{ items: AuditEvent[] }>(`/api/v1/audit/events?limit=${limit}`),

  staleCandidates: (days: number) =>
    request<StaleCandidates>(`/api/v1/ad/stale-candidates?days=${days}`),

  createPlan: (targetIds: string[], cutoffDays: number) =>
    request<Plan>("/api/v1/plans", {
      method: "POST",
      body: JSON.stringify({
        action: "ad.disable",
        target_ids: targetIds,
        cutoff_days: cutoffDays,
      }),
    }),

  plans: (state?: string) =>
    request<Plan[]>(`/api/v1/plans${state ? `?state=${state}` : ""}`),

  submitPlan: (planId: string) =>
    request<Plan>(`/api/v1/plans/${encodeURIComponent(planId)}/submit`, { method: "POST" }),

  status: () => request<SystemStatus>("/api/v1/status"),

  endpoints: () =>
    request<{ collector_ready: boolean; wol_ready?: boolean; items: EndpointSummary[] }>(
      "/api/v1/endpoints",
    ),

  searchDirectory: (q: string, objectType?: "user" | "computer" | "group") => {
    const params = new URLSearchParams({ q });
    if (objectType) {
      params.set("object_type", objectType);
    }
    return request<DirectoryPage>(`/api/v1/ad/search?${params.toString()}`);
  },

  createUser: (payload: {
    parent_ou_id: string;
    given_name: string;
    surname: string;
    sam_account_name: string;
    display_name?: string;
    password: string;
    enabled?: boolean;
    must_change_password?: boolean;
  }) =>
    request<DirectoryObject>("/api/v1/ad/users", {
      method: "POST",
      body: JSON.stringify({ ...payload, request_key: newRequestKey() }),
    }),

  disableUser: (targetId: string) =>
    request<OperationResult>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/disable`, {
      method: "POST",
      body: JSON.stringify({ request_key: newRequestKey() }),
    }),

  groups: () => request<DirectoryPage>("/api/v1/ad/groups"),

  userGroups: (targetId: string) =>
    request<DirectoryPage>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/groups`),

  addGroupMember: (groupId: string, memberId: string) =>
    request<{ operation_id: string; outcome: string; detail_code: string | null }>(
      `/api/v1/ad/groups/${encodeURIComponent(groupId)}/members`,
      {
        method: "POST",
        body: JSON.stringify({ member_id: memberId, request_key: newRequestKey() }),
      },
    ),

  removeGroupMember: (groupId: string, memberId: string) =>
    request<{ operation_id: string; outcome: string; detail_code: string | null }>(
      `/api/v1/ad/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(memberId)}?request_key=${encodeURIComponent(newRequestKey())}`,
      { method: "DELETE" },
    ),

  enableComputer: (targetId: string) =>
    request<OperationResult>(`/api/v1/ad/computers/${encodeURIComponent(targetId)}/enable`, {
      method: "POST",
      body: JSON.stringify({ request_key: newRequestKey() }),
    }),

  disableComputer: (targetId: string) =>
    request<OperationResult>(`/api/v1/ad/computers/${encodeURIComponent(targetId)}/disable`, {
      method: "POST",
      body: JSON.stringify({ request_key: newRequestKey() }),
    }),

  moveComputer: (targetId: string, destinationId: string, expectedDn: string) =>
    request<{ operation_id: string; new_distinguished_name: string }>(
      `/api/v1/ad/computers/${encodeURIComponent(targetId)}/move`,
      {
        method: "POST",
        body: JSON.stringify({
          destination_id: destinationId,
          expected_dn: expectedDn,
          request_key: newRequestKey(),
        }),
      },
    ),

  syncEndpointsFromAd: (site: string) =>
    request<AdSyncResult>("/api/v1/endpoints/sync-ad", {
      method: "POST",
      body: JSON.stringify({ site }),
    }),

  updateEndpoint: (
    endpointId: string,
    payload: { site?: string; ip_address?: string | null; mac_address?: string | null },
  ) =>
    request<EndpointSummary>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  runEndpointAction: (
    endpointId: string,
    action: EndpointActionName,
    parameters: Record<string, unknown> = {},
  ) =>
    request<EndpointActionView>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/actions`, {
      method: "POST",
      body: JSON.stringify({ action, parameters }),
    }),

  endpointActions: (endpointId: string) =>
    request<EndpointActionView[]>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/actions`),

  endpointSessions: (endpointId: string) =>
    request<SessionView[]>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/sessions`),

  endpointServices: (endpointId: string) =>
    request<ServiceView[]>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/services`),

  runBulkEndpointAction: (
    endpointIds: string[],
    action: EndpointActionName,
    parameters: Record<string, unknown> = {},
  ) =>
    request<BulkActionResponse>("/api/v1/endpoints/bulk-actions", {
      method: "POST",
      body: JSON.stringify({ endpoint_ids: endpointIds, action, parameters }),
    }),

  inventory: (endpointId: string) =>
    request<Inventory>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/inventory`),

  collectInventory: (endpointId: string) =>
    request<{ operation_id: string; endpoint_id: string; status: string }>(
      `/api/v1/endpoints/${encodeURIComponent(endpointId)}/inventory-jobs`,
      { method: "POST" },
    ),

  approvePlan: (planId: string, digest: string) =>
    request<Plan>(`/api/v1/plans/${encodeURIComponent(planId)}/approve`, {
      method: "POST",
      body: JSON.stringify({ digest }),
    }),

  // Section 1: AD & Identity extras
  forcePasswordChange: (targetId: string) =>
    request<OperationResult>(
      `/api/v1/ad/users/${encodeURIComponent(targetId)}/force-password-change`,
      { method: "POST", body: JSON.stringify({ request_key: newRequestKey() }) },
    ),

  setUserExpiration: (targetId: string, expiresAt: string | null) =>
    request<DirectoryObject>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/expiration`, {
      method: "PATCH",
      body: JSON.stringify({ expires_at: expiresAt }),
    }),

  updateUserProfile: (
    targetId: string,
    payload: {
      title?: string | null;
      department?: string | null;
      telephone_number?: string | null;
      allowed_workstations?: string | null;
    },
  ) =>
    request<DirectoryObject>(`/api/v1/ad/users/${encodeURIComponent(targetId)}/profile`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  bulkImportUsers: (parentOuId: string, csvText: string, dryRun: boolean) =>
    request<BulkImportResponse>("/api/v1/ad/users/bulk-import", {
      method: "POST",
      body: JSON.stringify({ parent_ou_id: parentOuId, csv_text: csvText, dry_run: dryRun }),
    }),

  createOu: (parentOuId: string, name: string) =>
    request<DirectoryObject>("/api/v1/ad/ous", {
      method: "POST",
      body: JSON.stringify({ parent_ou_id: parentOuId, name }),
    }),

  createGroup: (parentOuId: string, name: string) =>
    request<DirectoryObject>("/api/v1/ad/groups", {
      method: "POST",
      body: JSON.stringify({ parent_ou_id: parentOuId, name }),
    }),

  groupMembers: (groupId: string) =>
    request<DirectoryPage>(`/api/v1/ad/groups/${encodeURIComponent(groupId)}/members`),

  retrieveLaps: (computerId: string, reason: string) =>
    request<LapsResponse>(`/api/v1/ad/computers/${encodeURIComponent(computerId)}/laps`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  // Section 2: Workstation triage & maintenance windows
  endpointProcesses: (endpointId: string) =>
    request<ProcessView[]>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/processes`),

  endpointEventLogs: (
    endpointId: string,
    log: "System" | "Application" | "Security" = "System",
    limit = 25,
  ) =>
    request<EventLogView[]>(
      `/api/v1/endpoints/${encodeURIComponent(endpointId)}/event-logs?log=${log}&limit=${limit}`,
    ),

  endpointLocalAdmins: (endpointId: string) =>
    request<LocalAdminView[]>(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/local-admins`),

  maintenanceWindows: () => request<MaintenanceWindowView[]>("/api/v1/endpoints/schedules"),

  createMaintenanceWindow: (payload: {
    name: string;
    site: string;
    endpoint_ids: string[];
    action: EndpointActionName;
    warning_message?: string | null;
    scheduled_for: string;
  }) =>
    request<MaintenanceWindowView>("/api/v1/endpoints/schedules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  cancelMaintenanceWindow: (id: string) =>
    request<MaintenanceWindowView>(`/api/v1/endpoints/schedules/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
    }),

  runMaintenanceWindowNow: (id: string) =>
    request<MaintenanceWindowView>(
      `/api/v1/endpoints/schedules/${encodeURIComponent(id)}/run-now`,
      { method: "POST" },
    ),

  // Section 3: LAN scan, probes, port bounce, DNS, DHCP
  scanLan: (cidr: string, site: string) =>
    request<LanScanResult>("/api/v1/network/scan", {
      method: "POST",
      body: JSON.stringify({ cidr, site }),
    }),

  bounceRequests: () => request<BounceView[]>("/api/v1/network/bounce-requests"),

  requestPortBounce: (interfaceId: string, reason: string) =>
    request<BounceView>(
      `/api/v1/network/interfaces/${encodeURIComponent(interfaceId)}/bounce-requests`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),

  approvePortBounce: (requestId: string) =>
    request<BounceView>(`/api/v1/network/bounce-requests/${encodeURIComponent(requestId)}/approve`, {
      method: "POST",
    }),

  rejectPortBounce: (requestId: string) =>
    request<BounceView>(`/api/v1/network/bounce-requests/${encodeURIComponent(requestId)}/reject`, {
      method: "POST",
    }),

  latencyProbes: () => request<ProbeView[]>("/api/v1/network/probes"),

  runLatencyProbe: (probeType: "ldap" | "smb", target: string, site: string) =>
    request<ProbeView>("/api/v1/network/probes/run", {
      method: "POST",
      body: JSON.stringify({ probe_type: probeType, target, site }),
    }),

  dnsRecords: () => request<DnsRecordView[]>("/api/v1/network/dns-records"),

  createDnsRecord: (payload: {
    zone: string;
    name: string;
    record_type: "A" | "AAAA" | "CNAME" | "PTR" | "TXT";
    value: string;
    ttl: number;
    site: string;
  }) =>
    request<DnsRecordView>("/api/v1/network/dns-records", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteDnsRecord: (id: string) =>
    request<void>(`/api/v1/network/dns-records/${encodeURIComponent(id)}`, { method: "DELETE" }),

  dhcpLeases: () => request<DhcpLeaseView[]>("/api/v1/network/dhcp-leases"),

  createDhcpLease: (payload: {
    scope_name: string;
    site: string;
    ip_address: string;
    mac_address: string;
    hostname?: string | null;
    reserved: boolean;
  }) =>
    request<DhcpLeaseView>("/api/v1/network/dhcp-leases", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateDhcpLease: (id: string, payload: { reserved?: boolean; hostname?: string | null }) =>
    request<DhcpLeaseView>(`/api/v1/network/dhcp-leases/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteDhcpLease: (id: string) =>
    request<void>(`/api/v1/network/dhcp-leases/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Next-tier: Deep workstation readers, GPO, DC Health, Security & Compliance
  endpointScheduledTasks: (id: string) =>
    request<ScheduledTaskView[]>(`/api/v1/endpoints/${encodeURIComponent(id)}/scheduled-tasks`),
  endpointStartupItems: (id: string) =>
    request<StartupItemView[]>(`/api/v1/endpoints/${encodeURIComponent(id)}/startup-items`),
  endpointHardware: (id: string) =>
    request<HardwareView>(`/api/v1/endpoints/${encodeURIComponent(id)}/hardware`),

  dcHealth: () => request<DcHealthReport>("/api/v1/ad/dc-health"),
  gpos: () => request<GpoPolicyView[]>("/api/v1/ad/gpos"),
  createGpo: (name: string, description?: string) =>
    request<GpoPolicyView>("/api/v1/ad/gpos", {
      method: "POST",
      body: JSON.stringify({ name, description: description || null }),
    }),
  deleteGpo: (id: string) =>
    request<void>(`/api/v1/ad/gpos/${encodeURIComponent(id)}`, { method: "DELETE" }),
  linkGpo: (gpoId: string, ouId: string, enforced = false) =>
    request<GpoLinkView>(`/api/v1/ad/gpos/${encodeURIComponent(gpoId)}/links`, {
      method: "POST",
      body: JSON.stringify({ ou_id: ouId, enabled: true, enforced }),
    }),
  updateGpoLink: (linkId: string, payload: { enabled?: boolean; enforced?: boolean }) =>
    request<GpoLinkView>(`/api/v1/ad/gpos/links/${encodeURIComponent(linkId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteGpoLink: (linkId: string) =>
    request<void>(`/api/v1/ad/gpos/links/${encodeURIComponent(linkId)}`, { method: "DELETE" }),

  runbooks: () => request<RunbookView[]>("/api/v1/security/runbooks"),
  createRunbook: (payload: {
    name: string;
    description: string;
    script_body: string;
    requires_power: boolean;
  }) =>
    request<RunbookView>("/api/v1/security/runbooks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteRunbook: (id: string) =>
    request<void>(`/api/v1/security/runbooks/${encodeURIComponent(id)}`, { method: "DELETE" }),
  executeRunbook: (id: string, endpointIds: string[]) =>
    request<{ succeeded: number; failed: number }>(
      `/api/v1/security/runbooks/${encodeURIComponent(id)}/execute`,
      { method: "POST", body: JSON.stringify({ endpoint_ids: endpointIds }) },
    ),

  jitGrants: () => request<JitGrantView[]>("/api/v1/security/jit-grants"),
  createJitGrant: (payload: {
    endpoint_id: string;
    account: string;
    reason: string;
    duration_minutes: number;
  }) =>
    request<JitGrantView>("/api/v1/security/jit-grants", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  revokeJitGrant: (id: string) =>
    request<JitGrantView>(`/api/v1/security/jit-grants/${encodeURIComponent(id)}/revoke`, {
      method: "POST",
    }),
  sweepJitGrants: () =>
    request<{ revoked: number; failed: number }>("/api/v1/security/jit-grants/sweep-expired", {
      method: "POST",
    }),

  blacklist: () => request<BlacklistView[]>("/api/v1/security/blacklist"),
  createBlacklistRule: (pattern: string, reason: string, severity: "warning" | "critical") =>
    request<BlacklistView>("/api/v1/security/blacklist", {
      method: "POST",
      body: JSON.stringify({ pattern, reason, severity }),
    }),
  deleteBlacklistRule: (id: string) =>
    request<void>(`/api/v1/security/blacklist/${encodeURIComponent(id)}`, { method: "DELETE" }),
  scanBlacklist: () =>
    request<BlacklistViolation[]>("/api/v1/security/blacklist/scan", { method: "POST" }),

  usbWhitelist: () => request<UsbWhitelistView[]>("/api/v1/security/usb-whitelist"),
  addUsbWhitelist: (deviceId: string, label: string) =>
    request<UsbWhitelistView>("/api/v1/security/usb-whitelist", {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId, label }),
    }),
  deleteUsbWhitelist: (id: string) =>
    request<void>(`/api/v1/security/usb-whitelist/${encodeURIComponent(id)}`, { method: "DELETE" }),

  threatSignals: () => request<ThreatSignal[]>("/api/v1/security/threat-signals"),

  topology: () => request<TopologyGraph>("/api/v1/network/topology"),

  sweepFleetHealth: () =>
    request<{ probed: number; online: number; offline: number }>("/api/v1/endpoints/sweep-health", {
      method: "POST",
    }),

  alertChannels: () => request<NotificationChannelView[]>("/api/v1/alerts/channels"),
  createAlertChannel: (payload: {
    name: string;
    channel_type: "telegram" | "teams" | "webhook" | "email";
    target: string;
    min_severity: "info" | "warning" | "critical";
  }) =>
    request<NotificationChannelView>("/api/v1/alerts/channels", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteAlertChannel: (id: string) =>
    request<void>(`/api/v1/alerts/channels/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testAlertChannel: (id: string) =>
    request<{ channel_id: string; delivered: boolean; detail: string }>(
      `/api/v1/alerts/channels/${encodeURIComponent(id)}/test`,
      { method: "POST" },
    ),

  // Enterprise Ops: Tickets, Assets, Firewall, Switch Backups, Certs, Print Queue
  tickets: () => request<TicketView[]>("/api/v1/ops/tickets"),
  createTicket: (payload: {
    title: string;
    description?: string;
    department: string;
    priority: "low" | "normal" | "high" | "critical";
    requester_name: string;
    endpoint_id?: string | null;
    site: string;
  }) => request<TicketView>("/api/v1/ops/tickets", { method: "POST", body: JSON.stringify(payload) }),
  updateTicket: (
    id: string,
    payload: { status?: "open" | "in_progress" | "resolved" | "closed"; assigned_to?: string },
  ) =>
    request<TicketView>(`/api/v1/ops/tickets/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  assets: () => request<AssetView[]>("/api/v1/ops/assets"),
  createAsset: (payload: {
    asset_tag: string;
    device_type: "pc" | "server" | "switch" | "printer" | "ap";
    hostname: string;
    serial_number?: string | null;
    room_location?: string | null;
    department: string;
    assigned_user?: string | null;
    warranty_expires_at?: string | null;
    site: string;
  }) => request<AssetView>("/api/v1/ops/assets", { method: "POST", body: JSON.stringify(payload) }),
  deleteAsset: (id: string) =>
    request<void>(`/api/v1/ops/assets/${encodeURIComponent(id)}`, { method: "DELETE" }),

  firewallBlocks: () => request<FirewallBlockView[]>("/api/v1/ops/firewall-blocks"),
  createFirewallBlock: (payload: {
    ip_address: string;
    mac_address?: string | null;
    reason: string;
    gateway_host: string;
    site: string;
  }) =>
    request<FirewallBlockView>("/api/v1/ops/firewall-blocks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  unblockFirewall: (id: string) =>
    request<FirewallBlockView>(`/api/v1/ops/firewall-blocks/${encodeURIComponent(id)}/unblock`, {
      method: "POST",
    }),

  switchBackups: () => request<SwitchBackupView[]>("/api/v1/ops/switch-backups"),
  createSwitchBackup: (deviceId: string, configText: string) =>
    request<SwitchBackupView>("/api/v1/ops/switch-backups", {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId, config_text: configText }),
    }),
  diffSwitchBackups: (deviceId: string) =>
    request<{ changed: boolean; diff: string }>(
      `/api/v1/ops/switch-backups/${encodeURIComponent(deviceId)}/diff`,
    ),

  purgePrintQueue: (endpointId: string) =>
    request<{ detail: string }>(
      `/api/v1/ops/print-queue/${encodeURIComponent(endpointId)}/purge`,
      { method: "POST" },
    ),

  certs: () => request<CertView[]>("/api/v1/ops/certs"),
  addCert: (host: string, port: number, site: string) =>
    request<CertView>("/api/v1/ops/certs", {
      method: "POST",
      body: JSON.stringify({ host, port, site }),
    }),
  checkCert: (id: string) =>
    request<CertView>(`/api/v1/ops/certs/${encodeURIComponent(id)}/check`, { method: "POST" }),
  deleteCert: (id: string) =>
    request<void>(`/api/v1/ops/certs/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Hospital Ops: Switch Port-MAC, Auto NAS Backups, Shift Digest, QR Lookup, Staff Portal
  pollSwitchPorts: (deviceId: string) =>
    request<PortPollResponse>(
      `/api/v1/hospital/switches/${encodeURIComponent(deviceId)}/poll-ports`,
      { method: "POST" },
    ),
  switchPorts: (deviceId?: string, q?: string) => {
    const params = new URLSearchParams();
    if (deviceId) params.set("device_id", deviceId);
    if (q) params.set("q", q);
    const qs = params.toString();
    return request<SwitchPortView[]>(`/api/v1/hospital/switches/ports${qs ? `?${qs}` : ""}`);
  },
  locateSwitchPort: (q: string) =>
    request<SwitchPortView[]>(`/api/v1/hospital/switches/locate?q=${encodeURIComponent(q)}`),

  backupSchedules: () => request<BackupScheduleView[]>("/api/v1/hospital/backups/schedules"),
  createBackupSchedule: (payload: {
    name: string;
    site: string;
    target_path: string;
    schedule_cron: string;
    include_db: boolean;
    include_switch_configs: boolean;
    send_digest: boolean;
  }) =>
    request<BackupScheduleView>("/api/v1/hospital/backups/schedules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteBackupSchedule: (id: string) =>
    request<void>(`/api/v1/hospital/backups/schedules/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  runBackupSchedule: (id: string) =>
    request<BackupRunView>(`/api/v1/hospital/backups/schedules/${encodeURIComponent(id)}/run`, {
      method: "POST",
    }),
  backupRuns: () => request<BackupRunView[]>("/api/v1/hospital/backups/runs"),
  shiftHandoverDigest: (site?: string) =>
    request<ShiftHandoverDigest>(
      `/api/v1/hospital/digest/handover${site ? `?site=${encodeURIComponent(site)}` : ""}`,
    ),

  lookupAssetByTag: (tag: string) =>
    request<AssetLookupResult>(`/api/v1/hospital/assets/lookup?tag=${encodeURIComponent(tag)}`),

  portalStatus: () => request<PortalStatusResponse>("/api/v1/portal/status"),
  portalSubmitTicket: (payload: {
    title: string;
    description?: string;
    department: string;
    priority: "low" | "normal" | "high" | "critical";
    requester_name: string;
    room_location?: string;
    contact_ext?: string;
  }) =>
    request<PortalTicketReceipt>("/api/v1/portal/tickets", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  portalTrackTicket: (code: string) =>
    request<PortalTicketReceipt>(`/api/v1/portal/tickets/${encodeURIComponent(code)}`),

  // Advanced Ops (all 11 features)
  createRemoteSession: (payload: {
    target_host: string;
    protocol: "rdp" | "vnc" | "ssh";
    port: number;
    username?: string;
    gateway_url?: string;
    site: string;
  }) =>
    request<RemoteSessionView>("/api/v1/advanced/remote-session", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  patches: () => request<PatchView[]>("/api/v1/advanced/patches"),
  scanPatches: (site: string) =>
    request<PatchView[]>(`/api/v1/advanced/patches/scan?site=${encodeURIComponent(site)}`, {
      method: "POST",
    }),
  approvePushPatch: (id: string) =>
    request<PatchView>(`/api/v1/advanced/patches/${encodeURIComponent(id)}/approve-push`, {
      method: "POST",
    }),

  sshHosts: () => request<SshHostView[]>("/api/v1/advanced/ssh/hosts"),
  createSshHost: (payload: {
    hostname: string;
    ip_address: string;
    port: number;
    username: string;
    os_family: "linux" | "macos" | "freebsd";
    site: string;
  }) =>
    request<SshHostView>("/api/v1/advanced/ssh/hosts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  execSshHost: (
    id: string,
    command: "uptime" | "disk_usage" | "list_packages" | "memory" | "network_ifaces",
  ) =>
    request<SshHostView>(`/api/v1/advanced/ssh/hosts/${encodeURIComponent(id)}/exec`, {
      method: "POST",
      body: JSON.stringify({ command }),
    }),
  deleteSshHost: (id: string) =>
    request<void>(`/api/v1/advanced/ssh/hosts/${encodeURIComponent(id)}`, { method: "DELETE" }),

  changePortVlan: (
    portId: string,
    payload: {
      vlan_id: number;
      dot1x_mode: "auto" | "force-authorized" | "mab" | "disabled";
      reason: string;
    },
  ) =>
    request<{ status: string; previous_vlan: number | null; new_vlan: number }>(
      `/api/v1/advanced/switches/ports/${encodeURIComponent(portId)}/vlan`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  topTalkers: () => request<NetflowView[]>("/api/v1/advanced/netflow/top-talkers"),
  sampleNetflow: (site: string) =>
    request<NetflowView[]>(`/api/v1/advanced/netflow/sample?site=${encodeURIComponent(site)}`, {
      method: "POST",
    }),

  edrIncidents: () => request<EdrIncidentView[]>("/api/v1/advanced/edr/incidents"),
  createEdrIncident: (payload: {
    provider: string;
    site: string;
    hostname: string;
    threat_name: string;
    severity: "low" | "medium" | "high" | "critical";
    auto_isolate: boolean;
  }) =>
    request<EdrIncidentView>("/api/v1/advanced/edr/incidents", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  releaseEdrIncident: (id: string) =>
    request<EdrIncidentView>(`/api/v1/advanced/edr/incidents/${encodeURIComponent(id)}/release`, {
      method: "POST",
    }),

  workflows: () => request<WorkflowRunView[]>("/api/v1/advanced/workflows"),
  runOnboarding: (payload: {
    employee_name: string;
    sam_account_name: string;
    department: string;
    email?: string;
    groups: string[];
    assign_asset_tag?: string;
    site: string;
  }) =>
    request<WorkflowRunView>("/api/v1/advanced/workflows/onboarding", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runOffboarding: (payload: {
    employee_name: string;
    sam_account_name: string;
    department: string;
    reclaim_asset_tag?: string;
    site: string;
  }) =>
    request<WorkflowRunView>("/api/v1/advanced/workflows/offboarding", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  cloudSyncs: () => request<CloudSyncView[]>("/api/v1/advanced/cloud/sync"),
  triggerCloudSync: (tenant_name: string, site: string) =>
    request<CloudSyncView>("/api/v1/advanced/cloud/sync", {
      method: "POST",
      body: JSON.stringify({ tenant_name, site }),
    }),

  lookupWarranty: (assetId: string) =>
    request<WarrantyLookupResponse>(
      `/api/v1/advanced/warranty/lookup/${encodeURIComponent(assetId)}`,
      { method: "POST" },
    ),

  wifiAps: () => request<WifiApView[]>("/api/v1/advanced/wifi/aps"),
  pollWifiAps: (site: string) =>
    request<WifiApView[]>(`/api/v1/advanced/wifi/aps/poll?site=${encodeURIComponent(site)}`, {
      method: "POST",
    }),
  createWifiAp: (payload: {
    name: string;
    ip_address: string;
    zone: string;
    floor: string;
    site: string;
    connected_clients: number;
    channel: number;
    interference_pct: number;
    signal_dbm: number;
  }) =>
    request<WifiApView>("/api/v1/advanced/wifi/aps", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  nocSummary: (site?: string) =>
    request<NocSummary>(
      `/api/v1/advanced/noc/summary${site ? `?site=${encodeURIComponent(site)}` : ""}`,
    ),
};

export type RemoteSessionView = {
  session_id: string;
  protocol: string;
  target_host: string;
  port: number;
  ws_broker_url: string;
  embed_url: string;
  expires_at: string;
  note: string;
};

export type PatchView = {
  id: string;
  kb_id: string;
  cve_id: string | null;
  title: string;
  severity: string;
  status: string;
  target_site: string;
  affected_count: number;
  approved_by: string | null;
  deployed_at: string | null;
  created_at: string;
};

export type SshHostView = {
  id: string;
  hostname: string;
  ip_address: string;
  port: number;
  username: string;
  os_family: string;
  site: string;
  status: string;
  package_count: number;
  last_command_output: string | null;
  last_seen_at: string;
};

export type NetflowView = {
  id: string;
  site: string;
  src_ip: string;
  dst_ip: string;
  src_hostname: string | null;
  application: string;
  protocol: string;
  mb_transferred: number;
  bandwidth_mbps: number;
  captured_at: string;
};

export type EdrIncidentView = {
  id: string;
  provider: string;
  site: string;
  endpoint_id: string | null;
  hostname: string;
  threat_name: string;
  severity: string;
  auto_isolated: boolean;
  status: string;
  detected_at: string;
};

export type WorkflowRunView = {
  id: string;
  workflow_type: string;
  employee_name: string;
  sam_account_name: string;
  department: string;
  site: string;
  steps_summary: string;
  status: string;
  executed_by: string;
  executed_at: string;
};

export type CloudSyncView = {
  id: string;
  tenant_name: string;
  site: string;
  synced_users: number;
  compliant_devices: number;
  noncompliant_devices: number;
  status: string;
  summary: string;
  synced_at: string;
};

export type WarrantyLookupResponse = {
  asset_id: string;
  asset_tag: string;
  vendor: string;
  serial_number: string;
  coverage_tier: string;
  warranty_expires_at: string;
  days_remaining: number;
};

export type WifiApView = {
  id: string;
  name: string;
  ip_address: string;
  zone: string;
  floor: string;
  site: string;
  status: string;
  connected_clients: number;
  channel: number;
  interference_pct: number;
  signal_dbm: number;
  health: "optimal" | "congested" | "critical";
};

export type NocSummary = {
  generated_at: string;
  site: string;
  endpoints_online: number;
  endpoints_total: number;
  devices_total: number;
  ssh_hosts_total: number;
  open_tickets: number;
  critical_tickets: number;
  open_edr_incidents: number;
  pending_critical_patches: number;
  wifi_aps_total: number;
  wifi_total_clients: number;
  top_talkers: NetflowView[];
  wifi_aps: WifiApView[];
  recent_tickets: { title: string; department: string; priority: string; status: string }[];
};

export type SwitchPortView = {
  id: string;
  device_id: string;
  device_name: string;
  site: string;
  port_name: string;
  admin_status: string;
  oper_status: string;
  vlan_id: number | null;
  speed_mbps: number | null;
  in_kbps: number | null;
  out_kbps: number | null;
  connected_mac: string | null;
  connected_ip: string | null;
  connected_hostname: string | null;
  polled_at: string;
};

export type PortPollResponse = {
  device_id: string;
  device_name: string;
  ports_polled: number;
  active_ports: number;
  matched_endpoints: number;
  polled_at: string;
};

export type BackupScheduleView = {
  id: string;
  name: string;
  site: string;
  target_path: string;
  schedule_cron: string;
  include_db: boolean;
  include_switch_configs: boolean;
  send_digest: boolean;
  enabled: boolean;
  last_run_at: string | null;
  last_status: string | null;
  last_message: string | null;
  created_by: string;
  created_at: string;
};

export type BackupRunView = {
  id: string;
  schedule_id: string;
  schedule_name: string;
  site: string;
  target_path: string;
  status: string;
  bytes_written: number;
  summary: string;
  started_at: string;
  finished_at: string;
};

export type ShiftHandoverDigest = {
  generated_at: string;
  site: string;
  endpoints_total: number;
  endpoints_online: number;
  endpoints_offline: number;
  devices_total: number;
  open_tickets: number;
  critical_tickets: number;
  expiring_certs: number;
  expiring_warranties: number;
  latest_backup_status: string;
  markdown_summary: string;
};

export type AssetLookupResult = {
  asset_tag: string;
  device_type: string;
  hostname: string;
  department: string;
  room_location: string | null;
  serial_number: string | null;
  assigned_user: string | null;
  warranty_expires_at: string | null;
  endpoint_id: string | null;
  endpoint_ip: string | null;
  endpoint_status: string | null;
  endpoint_os: string | null;
  switch_name: string | null;
  switch_port: string | null;
  vlan_id: number | null;
  open_ticket_count: number;
};

export type PortalStatusResponse = {
  hospital_name: string;
  updated_at: string;
  services: { name: string; status: "operational" | "degraded"; detail: string }[];
};

export type PortalTicketReceipt = {
  tracking_code: string;
  title: string;
  department: string;
  priority: string;
  status: string;
  requester_name: string;
  assigned_to: string | null;
  created_at: string;
  resolved_at: string | null;
};
