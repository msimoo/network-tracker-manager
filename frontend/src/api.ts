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
  | "message"
  | "map_printer"
  | "service_control"
  | "kill_process"
  | "software_install"
  | "software_uninstall"
  | "windows_update"
  | "bitlocker_status"
  | "network_repair"
  | "lock_screen"
  | "restart"
  | "shutdown"
  | "logoff"
  | "wol"
  | "rename"
  | "local_admin"
  | "usb_storage"
  | "toggle_rdp"
  | "quarantine"
  | "unquarantine";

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
};
