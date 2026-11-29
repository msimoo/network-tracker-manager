# AD-NMS Implementation Plan and Roadmap

**Goal** — Build an internal application for scoped Active Directory helpdesk work, Windows endpoint inventory and administration, and network performance diagnostics.

**Architecture** — A same-origin web UI calls a FastAPI application. PostgreSQL owns jobs, inventory, audit, and metrics. Celery workers handle scheduled collection and approved long-running operations. Managed workstations use their existing Windows services. Dedicated VLAN nodes provide local probe and Wake-on-LAN coverage where routing requires it.

**Proposed stack** — Python, FastAPI, React with TypeScript and Vite, SQLAlchemy and Alembic, PostgreSQL, Redis, Celery, ldap3, pywinrm with Kerberos, and PySNMP. Run the application and workers on Linux. Select and lock compatible versions after the lab smoke tests.

**Source** — [network.md](../../../network.md). The workspace contains the requirements draft. The paths, schedules, thresholds, and operating policies below are implementation proposals.

## Global constraints

- Scope the first release to one AD domain, named pilot OUs, explicitly registered client endpoints and switches, and two representative VLANs. Confirm operating scale in Week 1.
- Use verified LDAPS on TCP 636, WinRM HTTPS on TCP 5986 with Kerberos, and SNMPv3 authPriv by default. Implement SNMPv2c as an explicit device-level, read-only, IP-restricted exception with an owner and expiry. Keep automatic protocol fallback disabled.
- Use delegated permissions and distinct identities for directory reads, helpdesk writes, endpoint reads, endpoint changes, network collection, probes, and switch changes. Scope WinRM to managed client OUs and exclude domain controllers. Enforce access in the application and on the destination systems. Domain Admin credentials are prohibited for app identities.
- Accept typed, allowlisted operations against inventory IDs. Resolve targets on the server, enforce inventory ownership and network egress restrictions, and validate parameters before execution. Keep arbitrary shell, switch commands, and user-defined probe targets outside product scope.
- Record intent durably before any administrative write. If the audit database is unavailable, deny the write. Use dry runs, immutable target snapshots, a configurable batch cap, and bounded concurrency for any bulk mutation. Re-check scope, exclusions, and approval at execution.
- Keep workstations agentless. VLAN nodes are managed infrastructure with site-scoped credentials and outbound HTTPS to the application. Their availability and VLAN vantage point appear in the UI.

## 1. Scope and delivery roadmap

| Window | Deliverable | Exit gate |
|---|---|---|
| Week 1 | Lab, repo, CI, identity and transport proof | Approved lab inventory and ownership. Linux worker completes authenticated LDAPS, Kerberos WinRM, and read-only SNMPv3 against lab targets. Negative certificate and scope checks pass. |
| Weeks 2–4 | MVP with scoped AD tree, reset/unlock, reachability, software inventory, RBAC, internal audit | Helpdesk and endpoint staff complete the scripted lab flows. Out-of-scope writes fail at both app and service-account boundaries. Password redaction and duplicate submission checks pass. |
| Weeks 5–7 | Network telemetry, VLAN probes, stale-account review, computer OU move and rename | Counter-rate fixtures match known results. Two VLANs report independent probe results. Rename survives a reboot and verifies domain trust. Stale exclusions and approval checks pass. |
| Weeks 8–9 | Central print mapping, Wake-on-LAN, restricted switch bounce, external audit, vault and MFA | Desktop and network owners sign off on lab workflows. A short-lived approval authorizes a single eligible access port. Recovery and audit forwarding drills pass. |
| Weeks 10–11 | Two weeks of staging UAT and release readiness | Owners sign off, backup restore and rollback are rehearsed, open defects meet release rules, and each enabled privileged feature has lab evidence and a runbook. |
| Post-release | Expand one OU, site, or device family at a time | Measure queue delay, polling completeness, false positives, and support workload before expanding again. |

The 11-week estimate assumes parallel backend/worker and UI work, plus named AD, desktop, network, and security owners with timely access to lab infrastructure. It is a planning estimate. A late TLS or Kerberos dependency moves the affected milestone. Unsupported switch vendors and unverified write workflows stay behind feature flags.

## 2. First-week kickoff

| Day | Owner | Action and evidence |
|---|---|---|
| 1 | Project lead with infrastructure owners | Record pilot domain, base DNs, protected objects, workstation OS builds, switch models and firmware, VLAN ranges, owners, and maintenance windows in `docs/lab-inventory.md`. Create the repo and record branch protection and review ownership. Use lab identifiers in version control. |
| 2 | AD and desktop owners | Stage a writable test DC, two domain-joined client VMs, pilot OUs, test accounts, DNS and time sync, and trusted LDAPS and WinRM certificates. Set up separate read and write identities. Record positive in-scope and negative out-of-scope delegation tests. |
| 3 | Network and platform owners | Stage a lab switch or two isolated access ports, two VLAN probe locations, a dedicated SMB share, an LDAP probe account, an IdP test app, a vault namespace, and a Syslog receiver. Document allowed flows and test outbound reachability from each execution location. |
| 4 | Backend and frontend engineers | Scaffold API, worker, UI, and PostgreSQL/Redis development services. Exercise an API-to-worker-to-PostgreSQL fixture job. Test real LDAPS bind and read, WinRM registry read under Kerberos, and two consecutive SNMPv3 reads from the Linux worker. Capture redacted evidence. |
| 5 | Project lead and owners | Review lab evidence and set pilot load, support roster, retention, backup targets, and permitted writes. Assign each failed check to an owner with a date. Begin MVP work against fixtures while blocked integrations remain disabled. |

Record each transport result with the test time, source host, destination alias, protocol, credential role, expected outcome, actual outcome, and evidence link. Keep secrets and production host details in the approved operational systems.

## 3. Deployment and data design

| Flow | Source → destination | Control |
|---|---|---|
| Operator | Browser → reverse proxy → API | HTTPS, OIDC via the organization IdP, secure same-origin session, CSRF defense for writes, action-specific authorization, MFA for operators before staging privileged features |
| Directory | API/worker → approved DC FQDNs | LDAPS 636, private CA trust and hostname verification, explicit writable DC for changes, scoped bind identities |
| Endpoints | Dedicated worker → registered client FQDNs | WinRM 5986 Kerberos, validate TLS and SPNs. Configure scope through GPO and prove DC access denied. Check DNS, clocks and ticket renewal. |
| Network | Poll worker → management IPs | UDP 161, read-only SNMPv3 authPriv, explicit allowlists. Approved switch actions use a separate identity and management path. |
| Site probes | VLAN node → API, test share, approved DC | Outbound HTTPS with site-bound authentication. SMB TCP 445 to dedicated test share. LDAPS 636 to approved DC. WoL local to enrolled subnet. |
| Persistence and integrations | App/worker → PostgreSQL, Redis, IdP, vault, Syslog | Private routes, scoped credentials, transport security, backed-up PostgreSQL, external audit access managed independently. |

Proposed repository map, created incrementally:

| Paths | Responsibility |
|---|---|
| `compose.yaml`, `.env.example`, `README.md`, `.github/workflows/ci.yml` | Local PostgreSQL/Redis, fixture mode, onboarding, and CI. Use the equivalent CI entry point if hosting elsewhere. |
| `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/config.py`, `backend/migrations/` | Dependency lock, app initialization, validated settings, schema migration |
| `backend/app/auth.py`, `backend/app/audit.py`, `backend/app/jobs.py`, `backend/app/worker.py` | IdP sessions and scope, durable audit, operation state, Celery tasks and scheduling |
| `backend/app/ad.py`, `backend/app/endpoints.py`, `backend/app/network.py`, `backend/app/probes.py` | Routes and domain rules for the four modules |
| `backend/app/ad_ldap.py`, `backend/app/winrm_client.py`, `backend/app/snmp_client.py`, `backend/app/site_jobs.py` | Transport clients and site-node job coordination |
| `frontend/src/features/`, `frontend/src/api.ts` | AD tree, endpoint inventory, diagnostics, jobs/approvals and state-aware UI |
| `site-node/probe_runner.py`, `site-node/README.md` | Scheduled SMB/LDAPS probes, signed or mutually authenticated result upload, and site-scoped WoL execution |
| `backend/tests/`, `frontend/src/`, `docs/runbooks/` | Backend test folders, co-located UI tests, operator and recovery procedures |

### Data contracts and execution rules

- Store AD object GUID, object type, current DN, observed version/context and last sync timestamp. Use GUID as the stable ID after rename or move. Use lazy, paginated tree reads and minimal attributes. Scope search results in the query and validate scope again per operation.
- Store registered endpoint and switch targets, site and management scope, last observation, and lifecycle status. Each installed app snapshot carries source host, timestamp, registry view and normalized name/version/publisher. Retain the last usable snapshot if a scan fails and show its age and error status.
- Store observations and interface samples with UTC timestamps. Key network observations by device, interface mapping, and collection timestamp or slot. Store unsigned octet counts in a type that can hold the full 64-bit range, such as `numeric(20,0)`. Use time-range partitions and retention jobs for telemetry.
- Store job, per-target result, approval, audit event, and audit delivery records as separate database concerns. Immutable job input includes actor, action, target ID, normalized parameters, scope, and plan version. Store a redacted representation for auditing. Include the same operation ID in the UI, worker log, and audit stream.
- Track operation states `awaiting_approval`, `queued`, `running`, `succeeded`, `failed`, `needs_review`, `cancelled`, and `expired`. A dry run returns a plan with accepted and excluded targets and reasons. Approval binds to the plan ID, a canonical digest, and expiry. An atomic claim permits one worker to start an eligible execution. A stale running write enters reconciliation.
- Commit the approved job and its dispatch record together. A dispatcher retries delivery to Redis. Read tasks can retry transient failures with jitter and timeouts. For uncertain writes, check actual target state and require operator review when outcome remains ambiguous. Re-delivery never implies repeating an external write. [Celery task acknowledgement and idempotency](https://docs.celeryq.dev/en/latest/userguide/tasks.html)
- Use a distinct immutable audit-event table and a mutable delivery table. The runtime role can append audit events and cannot update or delete them. Forward over authenticated transport with event IDs for receiver-side deduplication. Monitor backlog and forwarding failures. Use receiver-side restricted retention or immutable storage where audit policy requires it.
- Start with roles Viewer, Helpdesk, Endpoint Operator, Network Operator, Network Approver, and Platform Admin. Bind every grant to a permitted OU, site, or device scope. Keep operation request and approval identities distinct. Platform Admin manages configuration through separately assigned permissions.

### Initial API

Routes use `/api/v1`. Expose safe error codes, an operation ID, and filtered details. Scope job and audit reads to authorized users.

| Route | Contract |
|---|---|
| `GET /health/live`, `GET /health/ready` | Process liveness and required dependency readiness. Integration health and staleness are tracked separately. |
| `GET /api/v1/ad/objects?parent_id=&cursor=` | Paginated child record summaries with stable IDs and scope-filtered fields |
| `POST /api/v1/ad/users/{id}/reset-password`, `POST /api/v1/ad/users/{id}/unlock` | Scoped single-target helpdesk operations. Reset handles the password only in the request path and returns a sanitized result. Capture audit intent first, and use a unique request key for repeat submission protection. |
| `GET /api/v1/endpoints/{id}/inventory`, `POST /api/v1/endpoints/{id}/inventory-jobs` | Snapshot, freshness, reachability result and asynchronous refresh with an operation ID |
| `GET /api/v1/network/devices/{id}/interfaces`, `GET /api/v1/network/interfaces/{id}/samples` | Inventory, recent observations and bounded time-series queries with quality flags |
| `GET /api/v1/diagnostics/probes`, `GET /api/v1/ad/stale-candidates` | Site-specific probe history and reviewable inactivity candidates, including data confidence |
| `POST /api/v1/plans`, `POST /api/v1/plans/{id}/submit`, `POST /api/v1/plans/{id}/approve`, `GET /api/v1/jobs/{id}` | Typed plan, explicit submission and approval where required, and per-target job state. Submission alone queues only actions whose policy permits self-confirmation. |

## 4. Implementation backlog

### Task 1 — Bootstrap and prove the lab (Week 1)

- [ ] Create the application skeleton, fixture config, CI, and initial migration. Give migrating and runtime roles separate database credentials.
- [ ] Wire one Celery fixture task through Redis and record a result in PostgreSQL. Verify behavior when the queue is down and after it recovers.
- [ ] Verify LDAP and WinRM certificate rejection for wrong names and untrusted issuers. Prove Kerberos can be acquired and renewed from the planned Linux execution environment. Confirm SNMP read access and deny through the collector identity's configured write policy.
- [ ] Record exact target versions, evidence, owners, and unresolved issues in the lab inventory. Block real integrations where the connectivity or scope gate fails.

### Task 2 — Identity, policy and audit (Weeks 1–2)

- [ ] Implement IdP-backed sessions, server-side role/scope mapping, session expiry, CSRF checks, and write authorization shared by UI and API paths.
- [ ] Add append-only actor/action/target/time/outcome events with correlation IDs. Redact payloads across reverse proxy, API validation errors, tracing, audit, and worker logs. Give the runtime role no update/delete permission on the audit table.
- [ ] Test an unauthenticated caller, a Viewer calling a write endpoint, a Helpdesk caller outside their OU, an expired session, and a failed audit-intent insert. Confirm upstream protocol calls are absent on every denied write.

### Task 3 — AD browser and helpdesk operations (Weeks 2–3)

- [ ] Implement paginated OU, user and computer browsing and escaped filter values. Map selected object GUID to its current DN and validate scope immediately before changing it.
- [ ] Implement one-user password reset on a writable DC using ldap3’s Microsoft password operation over verified LDAPS. Handle password-policy rejection as a sanitized result. Perform unlock by clearing the lockout attribute on an eligible user. Verify the exact delegated rights in the lab. [AD password operation specification](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-adts/6e803168-f140-4d23-b2d3-c3a8ab5917d2)
- [ ] Keep reset credentials transient. Exclude the password from persistence, replay records, job payloads, logs, and error reports. Bind reuse of an operation ID to the same actor/action/target and return the prior sanitized state. Treat a timeout after send as uncertain and require an explicit new reset decision.
- [ ] Stage mobile-sized and keyboard-driven tree browsing, reset confirmation, a locked and already-unlocked account, Unicode input, password-policy failure, and protected and out-of-scope denial. Validate password handoff with helpdesk.

### Task 4 — Windows reachability and software inventory (Weeks 3–4)

- [ ] Create a read-only inventory task that queries the native and 32-bit uninstall registry views with a fixed script and returns typed records. Define the MVP inventory as machine-wide registered software. Use bounded concurrency by site.
- [ ] Show separate ICMP, WinRM and inventory statuses with observation timestamps. Present unanswered ICMP as unreachable by that probe. Preserve and label cached inventory on collection failure.
- [ ] Verify 32-/64-bit views, missing fields, duplicate records, WinRM access denied, ICMP blocked with WinRM working, certificate mismatch, and a DC rejection. Compare sample output with the test workstation inventory.

### Task 5 — SNMP collection and charts (Weeks 5–6)

- [ ] Schedule bounded polls with jitter per registered switch and collect 64-bit input/output octets, interface state, link speed, agent uptime and counter discontinuity when available. Revalidate interface mappings after restart or inventory drift.
- [ ] Derive Mbps as `8 × (new_octets − old_octets) ÷ elapsed_seconds ÷ 1,000,000`. Use actual elapsed time. On restart, mapping change, discontinuity, out-of-order data, decreasing counter, or exceeded gap threshold, show unknown or establish a fresh baseline. For legacy devices with incomplete counter support, expose status and supported metrics. [IF-MIB counter semantics](https://www.rfc-editor.org/rfc/rfc2863.html)
- [ ] Use a fixture from 100,000,000 to 175,000,000 octets over 60 seconds and expect 10 Mbps. Repeat with a discontinuity or duplicate timestamp and expect no derived point. Check that samples arriving twice persist once, and compare staging charts with controlled traffic.

### Task 6 — Distributed SMB and LDAP probes (Weeks 5–7)

- [ ] Register two VLAN nodes with site-bound credentials and explicit target lists. Add timeout, schedule jitter, and per-probe outcome reporting including site, phase, elapsed time and cleanup outcome.
- [ ] Time create/write, read verification and deletion separately on a dedicated test share. Use unique names and a fixed small payload. Add scoped cleanup for expired files bearing the probe prefix and surface cleanup failures.
- [ ] Time verified LDAPS connection and bind separately using a low-privilege probe identity. Back off on credential errors and coordinate polling frequency and logging with the AD owner.
- [ ] Test a share outage, cleanup failure, bind rejection, missing relay heartbeat, and different observations from two sites. Mark missing site data as stale and avoid attributing a failure to a cause without corroboration.

### Task 7 — Stale assets, OU moves and renames (Weeks 6–7)

- [ ] List candidate users and computers using a policy-defined inactivity cutoff plus the domain’s timestamp update margin. Separate missing timestamp cases into manual review. Exclude emergency, service, privileged and explicitly protected accounts using stable IDs or protected groups and recheck on submit and execute. [Replicated lastLogonTimestamp behavior](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-adls/ba6d87f9-7023-4ccd-9d0e-dd7b53865db5)
- [ ] Implement approved disabling behind a feature flag. Bind an approved batch to its dry run and cap size and concurrency. Re-read user state and policy before each write. Provide a scoped re-enable procedure and record partial results individually.
- [ ] Implement a move by stable GUID within authorized source and destination OUs. Validate the destination, delegated move rights, expected current DN, and naming conflicts. Verify post-move GUID and parent and provide a reviewed reverse move.
- [ ] Prove the supported WinRM rename workflow on client VMs with delegated domain rights and a maintenance window. Reserve the candidate name, confirm naming policy, verify current identity, and track restart and post-check separately. Validate DNS, AD object GUID and secure channel after restart before marking success. Document rollback and recovery for a lost connection.
- [ ] Test policy changes between approval and execution, missing or approximate inactivity timestamps, concurrent conflicting writes, name collisions, restart delays and mixed batch results. Gate deployment on real AD and endpoint evidence. [WinRM security](https://learn.microsoft.com/en-us/powershell/scripting/learn/remoting/winrmsecurity) · [PowerShell remoting second hop](https://learn.microsoft.com/en-us/powershell/scripting/learn/remoting/ps-remoting-second-hop)

### Task 8 — Central print mapping and WoL (Week 8)

- [ ] Restrict printer choices to approved queues on a centralized print server. Use a named constrained WinRM operation if it can provision the connection in the required user/computer context. If user persistence requires centrally deployed Group Policy Preferences, record that choice and test targeting and removal. Keep print-driver policy under desktop-owner control. [Group Policy printer preferences](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/group-policy/group-policy-preferences)
- [ ] Prove a standard user can see and print to the queue after re-login. Validate removal, inaccessible share behavior, repeated assignment and unauthorized queue denial.
- [ ] Use site nodes to send WoL only to registered MAC/subnet pairs. Deduplicate requests and cap send attempts. Record packet sent separately from the later observation that the workstation became reachable.
- [ ] Test two VLANs, a sleeping supported client, an unavailable site node, an unsupported wake configuration, and denial of an unregistered MAC.

### Task 9 — Restricted switch port recovery (Weeks 8–9)

- [ ] Start with one approved managed switch profile and an isolated lab access port. Keep polling read-only. Build a separate privileged operation around a vendor-supported mechanism approved by the network owner.
- [ ] Permit manual enrollment of eligible access ports. Reject uplinks, trunks, LAG members, management, server and hypervisor ports, incomplete metadata, drift and unknown classification. Revalidate interface identity, classification and state at execution.
- [ ] Require a different authorized Network Approver, a maintenance window, and a short expiry tied to the exact target and plan. Execute one physical access port per approval. Require a tested recovery path through out-of-band or equivalent independent management before enabling the feature.
- [ ] Verify port returns to its intended admin state and report observed operational state separately. Simulate operator cancellation, approval replay, drift, and loss of connectivity between changing and restoring admin state. Record unresolved state and page the network owner.

### Task 10 — Security hardening, staging and release (Weeks 8–11)

- [ ] Configure MFA through the IdP, vault-backed credential references with rotation, and independent external Syslog forwarding. Test secret rollover and revocation.
- [ ] Add job/queue latency monitoring, probe freshness, audit-forwarding backlog, backup validation and alerts. Record owners, escalation paths, rotation, failed-write reconciliation and feature kill switches in runbooks.
- [ ] Freeze the staging candidate at the start of Week 10. Run two weeks of UAT with helpdesk, desktop, network, security and platform owners. Deploy to a limited production pilot after sign-off. Scale scope only after the pilot review.

## 5. Verification and release gates

Fast feedback after scaffolding, run from the repository root:

```powershell
docker compose config --quiet
docker compose up -d postgres redis
uv sync --project backend --locked
uv run --project backend pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

Author the named services and scripts in Task 1. Expect exit code 0 for each command. Verify migrations on an empty database and on a restored staging snapshot before release. Fixtures cover policy, parsers, state transitions and transport errors. A separate lab suite uses scoped accounts and opt-in tagged tests for writes. Keep production endpoints out of automated tests.

| Gate | Evidence and initial pass criteria |
|---|---|
| Pilot workload | Seed or enroll 500 AD objects, 50 endpoints, 10 switches and 480 interfaces across two VLANs as an initial sizing target. Measure scoped browse p95 below 500 ms from the app network, and at least 99% of scheduled switch polls persisted over 24 hours under steady lab conditions. Agree on revised thresholds when Week 1 inventory is known. |
| Telemetry | Start with a 60-second poll and 30 days of raw data. At 480 interfaces, design for about 691,200 interface samples per day before rollups. Benchmark retention and indexed queries using realistic volumes. Confirm gaps render as gaps and retention drops the intended partition boundaries. |
| Write safety | Unauthorized requests and external permissions deny out-of-scope targets. Protected objects and ports remain excluded. Concurrent claims and approval replays produce at most one application dispatch for a write. Worker restart after dispatch results in reconciliation. |
| Audit | Every attempted privileged action correlates to durable intent and a final or review state. Receiver outage accumulates a backlog, recovery forwards it, and audit storage rejects runtime update/delete. Synthetic canary secrets are absent across logs and storage. |
| Recovery | Demonstrate PostgreSQL restore to a separate environment and verify job and audit data. Proposed pilot targets are 24-hour RPO and 4-hour RTO, subject to owner approval. Disable write admission, pause write queues, and reconcile in-flight jobs before resuming. |
| UAT | Owners complete their signed scripts. Require zero open critical/high security defects, zero unmitigated risk to directory or network availability, and recorded owner approval for remaining issues. Review each enabled write action against its runbook. |

### Rollout and rollback

1. Deploy internal read-only views to the approved pilot scope. Verify certificates, freshness, route access and audit delivery.
2. Enable single-target helpdesk actions for named users. Expand in order to staged endpoint/AD changes and then explicitly approved network actions when their individual gates pass.
3. On abnormal behavior, disable the affected operation flag and pause worker admission for that action. Preserve job state and audit evidence. Review any external operation already in progress with the service owner. Revert app code using a release compatible with the deployed schema, or restore only with an approved data-loss decision. Verify service, then reopen the pilot scope.
4. Hand over the deployment inventory, permissions matrix, retention schedule, per-operation procedures, backup/restore evidence, UAT sign-off and on-call ownership.

## 6. Decisions to close with the lab owners

| Decision | Provisional direction | Owner and due |
|---|---|---|
| Identity, certificate and vault services | Use existing organization services. Prove Linux trust, SSO and secret lease behavior in staging. | Platform/security, Week 1 |
| WinRM execution model | Prove Linux pywinrm Kerberos/HTTPS for registry reads. Prefer narrowly constrained roles for write operations and validate client-side endpoint selection. Kerberos proves the initial hop. Validate any second hop separately. | AD/desktop, Week 1 for reads, Week 7 for writes |
| Stale thresholds and exclusions | Separate user and computer thresholds and validate timestamp lag, protected group scope and ownership before activating disable. Begin with read-only candidates. | AD owner, Week 6 |
| Print deployment | Use the central print server and select the workflow that passes a real standard-user login and print test. | Desktop owner, Week 8 |
| Write transport and recovery | Choose the supported mechanism per vendor/firmware. Require isolated-port evidence and independent recovery before enabling each profile. | Network owner, Week 9 |
| Retention and capacity | Begin with the pilot sizing above. Record required audit retention and access controls and adjust sizing from measured results. | Security/platform, Week 1 assumptions and Week 10 sign-off |

