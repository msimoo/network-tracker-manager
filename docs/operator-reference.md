# AD-NMS operator reference

Internal Active Directory, endpoint, and network operations platform.

## Local development

1. Copy `.env.example` to `.env` and replace local-only passwords.
2. Start PostgreSQL and Redis with `docker compose up -d postgres redis`.
3. Apply the schema with `uv run --project backend alembic -c backend/alembic.ini upgrade head`.
4. Start the API with `uv run --project backend uvicorn app.main:app --app-dir backend --reload --port 8010`.
5. Start a worker with `uv run --project backend celery -A app.worker.celery_app worker --loglevel=INFO`.
6. Install and start the UI with `npm --prefix frontend install` and `npm --prefix frontend run dev`.

### Running without Docker

Docker is optional. With a local PostgreSQL server, create the database and the two application roles once:

```bash
psql -h 127.0.0.1 -U postgres -d postgres \
  -c "CREATE ROLE ad_nms_migration LOGIN PASSWORD 'local-migration-only'" \
  -c "CREATE ROLE ad_nms_runtime LOGIN PASSWORD 'local-runtime-only'" \
  -c "CREATE DATABASE ad_nms"
psql -h 127.0.0.1 -U postgres -d ad_nms -f ops/postgres/grants.sql
```

Point `ADNMS_DATABASE_URL` and `ADNMS_MIGRATION_DATABASE_URL` at `127.0.0.1:5432`, then run the Alembic command above. Redis is only needed for a real Celery worker: with `ADNMS_CELERY_TASK_ALWAYS_EAGER=true` the API runs tasks in-process and `/health/ready` skips the Redis check.

Fixture jobs are available only while `ADNMS_FIXTURE_MODE=true`. Keep WinRM disabled until it passes the lab checks.

Local fixture mode exposes `POST /api/v1/auth/dev-session` for browser testing. Keep fixture mode disabled outside a developer workstation. Production login requires all OIDC settings shown in `.env.example`, a random state secret of at least 32 characters, and organization group-to-role and group-to-scope mappings. Authorization uses PKCE (S256) with a nonce; set `ADNMS_OIDC_REQUIRE_MFA=true` to refuse any session whose `amr`/`acr` claims do not assert a second factor.

The Vite development server proxies `/api` to `http://127.0.0.1:8010`. Open `http://127.0.0.1:5173`, choose **Local fixture sign-in**, and browse the fixture directory or run the protected fixture job from the dashboard.

## Active Directory module

Fixture mode serves one lab tree: `AD-NMS Lab` → `Pilot Users`, `Pilot Computers`, `Legacy Users`. `Pilot Users` holds a locked and an unlocked test account; `Legacy Users` is outside the `ou:pilot` scope so denial paths can be exercised from the UI.

| Route | Notes |
|---|---|
| `GET /api/v1/ad/objects` | Cursor-paginated children of an OU, filtered to the caller's scopes |
| `GET /api/v1/ad/search?q=` | Search users, computers, and groups inside assigned scopes |
| `POST /api/v1/ad/users` | Requires `ad.user.create` (`dc_admin`); creates a user in a scoped OU with policy validation |
| `POST /api/v1/ad/users/{id}/unlock` | Requires `ad.user.unlock`, CSRF, and a target inside scope |
| `POST /api/v1/ad/users/{id}/reset-password` | Requires `ad.user.reset`; the password is used once and never stored |
| `POST /api/v1/ad/users/{id}/disable` | Requires `ad.user.disable`; refuses protected/service accounts |
| `POST /api/v1/ad/users/{id}/enable` | Requires `ad.user.enable`; scoped recovery path |
| `POST /api/v1/ad/users/{id}/move` | Requires `ad.user.move`; concurrency-checked via `expected_dn` |
| `GET /api/v1/ad/groups`, `GET /api/v1/ad/users/{id}/groups` | Lists in-scope groups and account group memberships |
| `POST/DELETE /api/v1/ad/groups/{id}/members` | Requires `ad.group.manage`; refuses protected groups (`Domain Admins`, etc.) |
| `GET /api/v1/ad/computers`, `POST /api/v1/ad/computers/{id}/{enable,disable,move}` | Requires `ad.computer.manage`; full computer account lifecycle |

Directory write routes use a `request_key` for idempotency where supported. Live directory writes require a configured LDAPS adapter and `ADNMS_AD_WRITE_ENABLED`. Complete the transport and delegation checks in [lab checklist](lab-inventory.md) before enabling live writes.

### Stale account review

`GET /api/v1/ad/stale-candidates?days=90` classifies every in-scope user:

| Status | Meaning |
|---|---|
| `candidate` | Observed inactivity clears the cutoff **plus** `ADNMS_STALE_TIMESTAMP_MARGIN_DAYS` (default 14), covering `lastLogonTimestamp` replication lag |
| `manual_review` | No usable logon timestamp; never treated as inactive automatically |
| `excluded` | Recently active, already disabled, a service account, or listed in `ADNMS_AD_PROTECTED_ACCOUNTS` — always with a reason |

Disabling is a two-person operation behind `ADNMS_AD_BULK_DISABLE_ENABLED`:

| Route | Notes |
|---|---|
| `POST /api/v1/plans` | Dry run plus draft: keeps accepted targets and excluded targets with reasons, capped by `ADNMS_PLAN_MAX_TARGETS`, and returns a canonical digest |
| `POST /api/v1/plans/{id}/submit` | Requester only; sets `ADNMS_PLAN_TTL_HOURS` expiry and moves the plan to `awaiting_approval` |
| `POST /api/v1/plans/{id}/approve` | Requires `ad.user.disable.approve`, a **different** operator, and the reviewed digest; queues execution |
| `GET /api/v1/plans/{id}`, `GET /api/v1/jobs/{id}` | Plan state plus per-target outcomes |

Execution claims the plan with a conditional update, then re-reads and re-classifies every target before writing. A target that logged on, was disabled, moved out of scope, or became protected between review and execution is recorded as `skipped` with a detail code rather than acted on. Final states are `succeeded`, `failed`, or `needs_review` for mixed results, and every write is audited under the approving operator with the plan ID as correlation ID. `POST /api/v1/ad/users/{id}/enable` is the scoped recovery path.

### LDAPS adapter

Setting `ADNMS_AD_LDAP_HOST` replaces the fixture with a real domain controller (`backend/app/ad_ldap.py`). TLS is mandatory: the server is built with an explicit CA bundle and the platform's hostname checks, so an untrusted issuer or mismatched name fails the connection instead of degrading. A half-configured directory refuses to start — missing bind credentials, CA bundle, or scope map is a startup error, and plain port 389 without StartTLS is rejected.

Object identity is the immutable `objectGUID`; DNs are reported alongside it so a rename or move never changes the ID the UI holds. Searches are paged (200 per page) and scoped to the configured OUs. `lastLogonTimestamp` and `userAccountControl` are decoded locally, so the review, disable, unlock, move, and password paths behave exactly as they do against the fixture. `POST /api/v1/ad/users/{id}/move` takes the expected current DN as a concurrency token and validates that the destination is an OU inside the caller's scope.

## Endpoint inventory

Reads come from stored snapshots, so an offline workstation still shows its last known software list with the age of that observation.

| Route | Notes |
|---|---|
| `GET /api/v1/endpoints` | Endpoints in the caller's `site:` scopes with online state, logged-in user, IP/MAC, and latest snapshot |
| `POST/PATCH/DELETE /api/v1/endpoints` | Enroll, update IP/MAC/site, or remove an endpoint (`endpoint.change`) |
| `POST /api/v1/endpoints/sync-ad` | Imports all in-scope AD computer objects into a site fleet idempotently |
| `GET /api/v1/endpoints/{id}/inventory` | Latest successful snapshot and its software items |
| `POST /api/v1/endpoints/{id}/inventory-jobs` | Requires `endpoint.change`; queues one collection and returns an operation ID |
| `POST /api/v1/endpoints/{id}/actions` | Remote PC control (`probe`, `gpupdate`, `message`, `map_printer`, `service_control`, plus `endpoint.power` actions: `restart`, `shutdown`, `logoff`, `wol`, `rename`) |
| `GET /api/v1/endpoints/{id}/actions` | Audited action history for one PC |
| `GET /api/v1/endpoints/{id}/sessions`, `.../services` | Live interactive sessions and Windows services via WinRM (`endpoint.control`) |
| `POST /api/v1/endpoints/bulk-actions` | Run fleet-wide actions across up to `ADNMS_ENDPOINT_BULK_MAX` PCs in one audited batch (`endpoint.bulk`) |

Collection runs a fixed, read-only PowerShell payload that reads both uninstall registry views plus the OS caption and emits one JSON document. Nothing from the request is interpolated into the script. Duplicate entries across the 32-bit and 64-bit views are collapsed, preferring the 64-bit registration. Failed attempts are stored as snapshots too, so staleness is visible rather than silent. `ADNMS_WINRM_ENABLED` must be set with credentials, otherwise the job route answers 503.

```bash
uv run --project backend python backend/scripts/enroll_endpoint.py --hostname LAB-CLIENT-01 --site lab-a
```

## Inventory drift and exports

Two consecutive successful snapshots are compared by `(name, registry view)`, which classifies every application as added, removed, upgraded, or unchanged. A single snapshot reports `baseline_at: null` instead of pretending nothing changed.

```http
GET /api/v1/endpoints/{id}/drift
GET /api/v1/endpoints/{id}/inventory.csv
GET /api/v1/audit/events.csv?limit=1000
GET /api/v1/network/interfaces/{id}/samples.csv?minutes=1440
```

CSV cells that begin with `=`, `+`, `-`, or `@` are prefixed with a quote, so a hostname or software title cannot be interpreted as a formula by a spreadsheet.

## Alerting

Alerts are evaluated twice: inline with the observation that changes the condition, and by a five-minute sweep for conditions that only time can create ("not polled recently").

| Rule | Default | Severity |
|---|---|---|
| `device_unreachable` | poll failed or was rejected | critical |
| `device_stale` | no successful poll in 15 minutes | warning |
| `port_down` | admin up, link down | warning |
| `port_utilisation` | inbound ≥ 85% of link speed | warning |
| `endpoint_collection_failed` | last inventory attempt failed | warning |
| `endpoint_stale` | no successful collection in 7 days | warning |

An alert is an **episode**: `fingerprint` is `rule:subject_type:subject_id`, so repeated evaluations update one row (`occurrences`, `last_seen`) instead of piling up duplicates, and a recurrence after resolution opens a new episode with its own timeline. Acknowledging records who and when and survives further observations of the same condition. Resolution is automatic when the condition clears, or manual from the console.

A successful poll clears both `device_unreachable` and `device_stale` immediately — the observation that proves freshness is the poll itself, not a later sweep. Deleting a device or endpoint resolves its alerts with `subject_removed`.

```http
GET  /api/v1/alerts?state=active|open|acknowledged|resolved|all
GET  /api/v1/alerts/summary
GET  /api/v1/alerts/rules
PATCH /api/v1/alerts/rules/{key}      # enabled, severity, threshold
POST /api/v1/alerts/{id}/acknowledge
POST /api/v1/alerts/{id}/resolve
POST /api/v1/alerts/sweep             # evaluate time-based rules now
```

Reads require `alert.read` (viewer and above), acknowledge/resolve require `alert.manage`, and tuning rules requires `alert.configure` (platform administrators). Alerts are scoped by `site:` tokens like the rest of the telemetry surface.

## Telemetry retention

`interface_samples` grows by roughly 700k rows a day at pilot scale. On PostgreSQL the table is range-partitioned by month, so retention drops whole months instead of scanning rows; SQLite keeps a plain table and falls back to batched deletes. The worker purges nightly at 03:15 and creates the next months on the first of each month.

Partition creation and drops are DDL, so they run on an owner connection rather than the append-only runtime role:

```dotenv
ADNMS_MAINTENANCE_DATABASE_URL=postgresql+psycopg://ad_nms_migration:...@127.0.0.1:5432/ad_nms
```

Without it, retention still deletes expired rows but never touches partitions, and **Status** says so.

## Audit forwarding

Audit rows are immutable; forwarding state lives in `audit_deliveries`, one row per event. A worker task runs every five minutes and sends RFC 5424 messages that carry the event ID, action, outcome, actor, target, and correlation ID, so the receiver can deduplicate a re-delivery after a crash.

```dotenv
ADNMS_AUDIT_FORWARD_ENABLED=true
ADNMS_AUDIT_SYSLOG_HOST=syslog.example.test
ADNMS_AUDIT_SYSLOG_PORT=6514
ADNMS_AUDIT_SYSLOG_PROTOCOL=tls
ADNMS_AUDIT_SYSLOG_CA_BUNDLE=/etc/ssl/certs/syslog-ca.pem
```

Failures mark the delivery `failed` with an attempt count and error, and the next run retries. The backlog is reported by `GET /api/v1/status` and shown in the Status view, so a stalled receiver is visible instead of silent.

## Network telemetry module

Fixture mode enrolls two switches — `LAB-CORE-01` in `site:lab-a` and `LAB-ACCESS-02` in `site:lab-b` — with 39 minutes of seeded history. The history deliberately contains one collection gap and one agent restart so the quality flags and chart gaps can be reviewed without lab hardware.

| Route | Notes |
|---|---|
| `GET /api/v1/network/devices` | Devices inside the caller's `site:` scopes |
| `GET /api/v1/network/devices/{id}/interfaces` | Ports with classification, speed, and the latest derived rate |
| `GET /api/v1/network/interfaces/{id}/samples?minutes=` | Bounded series with per-point quality flags |
| `POST /api/v1/network/devices/{id}/poll` | Polls using the configured collector and requires `network.poll` |
| `POST/PATCH/DELETE /api/v1/network/devices` | Enrollment, address/port/credential changes, removal; `platform.configure` |
| `GET/POST/DELETE /api/v1/network/credentials` | Encrypted SNMPv3 profiles; keys are never returned |
| `GET /api/v1/network/interfaces/{id}/samples.csv` | The same series as CSV, quality flags included |

A rate is `8 × octet delta ÷ actual elapsed seconds ÷ 1,000,000`. Octet counts use `numeric(20,0)` so the full unsigned 64-bit counter range fits. A point is suppressed rather than zeroed when the observation is a baseline, a duplicate timestamp, out of order, beyond the 300-second gap threshold, or after a counter or uptime regression — the UI draws a gap instead of a misleading line.

### SNMPv3 collection

Set `ADNMS_SNMP_ENABLED=true` with a username, authentication key, and privacy key. Only authPriv is supported: there is no v2c or noAuthNoPriv fallback, and a partially configured collector refuses to start. Enroll devices, then poll from the UI or let Celery beat sweep them every 60 seconds:

```bash
uv run --project backend python backend/scripts/enroll_device.py --list
uv run --project backend python backend/scripts/enroll_device.py \
  --name LAB-CORE-01 --address 10.20.0.11 --site lab-a --vendor Cisco --model "Catalyst 9300"
```

Collection walks `ifName`, `ifDescr`, `ifAlias`, `ifAdminStatus`, `ifOperStatus`, `ifHighSpeed`, `ifHCInOctets`, and `ifHCOutOctets`, keyed by `ifIndex`. Discovered ports start as `classification=unknown`; that field is an operator decision and is never overwritten by discovery.

#### Per-device credential profiles

The server-wide credentials are a fallback, not a requirement. A named profile holds a username, the auth and privacy protocols, and both keys encrypted with a key derived from `ADNMS_SECRET_KEY`; a device points at one profile, and devices with no profile keep using the server defaults.

```bash
# generate a key once, then set ADNMS_SECRET_KEY in .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keys are sealed with Fernet before they reach the database and are never returned by the API or written to the audit trail. Creating a profile without a configured key fails with `503` rather than storing plaintext, and deleting a profile that a device still uses returns `409`.

### Local SNMP simulator

`backend/scripts/snmp_simulator.py` serves a switch image over SNMPv3 authPriv on loopback with counters that advance in real time, so the collector can be exercised without lab hardware:

```bash
uv run --project backend python backend/scripts/snmp_simulator.py --port 1161
uv run --project backend python backend/scripts/enroll_device.py \
  --name LAB-SIM-01 --address 127.0.0.1 --site lab-a --port 1161
```

It is a development aid only, binds to loopback, and is never imported by the application.

## Readiness and cutover

The console's **Status** view answers "what does this deployment actually do right now?" — the transport each integration is using, live counts, an index of every control with the permission it needs, and the roadmap split into done / ready / blocked / planned. The same data is available at `GET /api/v1/status`.

Two preflight scripts run the real transport with the credentials the application will use, and modify nothing:

```bash
uv run --project backend python backend/scripts/verify_ldaps.py
uv run --project backend python backend/scripts/verify_winrm.py --host LAB-CLIENT-01
```

Both exit `2` when the integration is not configured, `1` on failure, and `0` when ready. Cutover procedures, expected output, rollback steps, and the evidence to record live in [LDAPS cutover](runbooks/ldaps-cutover.md) and [WinRM enablement](runbooks/winrm-enablement.md); [lab checklist](lab-inventory.md) carries the checklist and the evidence table.

## Checks

```powershell
uv sync --project backend --locked
uv run --project backend pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```
