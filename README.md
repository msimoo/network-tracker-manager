<div align="center">

<img src="docs/ad-nms-banner.svg" width="960" alt="" />

# AD-NMS · Network Tracker &amp; Manager

**An operations console for Active Directory, Windows endpoints, and network telemetry.**

[![CI](https://github.com/msimoo/network-tracker-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/msimoo/network-tracker-manager/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3670A0)
![React and TypeScript](https://img.shields.io/badge/React-TypeScript-087EA4)
![SNMPv3](https://img.shields.io/badge/SNMPv3-authPriv-127C69)

[Explore the console](#explore-the-console) · [Run the fixture lab](#run-the-fixture-lab) · [Read the operator guide](docs/operator-reference.md)

</div>

---

AD-NMS brings directory administration, fleet inventory, and switch monitoring into one browser console. Helpdesk operators can work within assigned organizational units, endpoint teams can review software changes by site, and network operators can inspect traffic and acknowledge alerts.

## Explore the console

| Workspace | What you can do |
| --- | --- |
| **Directory** | Browse organizational units, search users and computers, manage groups, and perform scoped account operations. |
| **Review** | Inspect inactivity candidates, draft a bulk-disable plan, and route the reviewed plan to a second operator. |
| **Endpoints** | Enroll Windows PCs, see last-known software inventories, compare snapshots, and submit audited WinRM actions when configured. |
| **Network** | Monitor switch interfaces with SNMPv3, chart utilization from counter samples, and export CSV data with sample quality flags. |
| **Infrastructure** | Discover devices on an authorized LAN, run TCP reachability checks for SMB and LDAP, and maintain app-local DNS and DHCP records. |
| **Alerts, activity, and status** | Acknowledge alert episodes, review audit events, and see which integrations are enabled. |

> **Live integrations** · Directory and Windows endpoint operations require lab validation against the intended LDAPS and WinRM environments. Switch-port bounce is simulated in fixture mode. Live switch writes and DNS/DHCP server synchronization are unimplemented.

## Run the fixture lab

Use Python 3.12 or later with `uv`, Node.js 22 with npm, and Docker Compose. Run these commands from the repository root.

```bash
git clone https://github.com/msimoo/network-tracker-manager.git
cd network-tracker-manager
cp .env.example .env
docker compose up -d --wait postgres redis
uv sync --project backend --locked
uv run --project backend alembic -c backend/alembic.ini upgrade head
npm --prefix frontend ci
```

On PowerShell, use `Copy-Item .env.example .env` to create the fixture configuration.

Run each service in a separate terminal. Use a Linux or WSL terminal for the Celery worker, or add `--pool=solo` when running the worker locally on Windows.

| Service | Command |
| --- | --- |
| API | `uv run --project backend uvicorn app.main:app --app-dir backend --reload --port 8010` |
| Worker | `uv run --project backend celery -A app.worker.celery_app worker --loglevel=INFO` |
| Web console | `npm --prefix frontend run dev` |

Open [the web console](http://127.0.0.1:5173) and choose **Local fixture sign-in**. Browse the sample directory, inspect interface charts for the seeded switches, or switch fixture personas to walk through requester and approver roles. The API exposes [interactive API docs](http://127.0.0.1:8010/docs) and a [readiness endpoint](http://127.0.0.1:8010/health/ready).

### Running without Docker

Use a local PostgreSQL instance and follow the [manual database setup](docs/operator-reference.md#running-without-docker). For a local fixture session without Redis or a separate worker, set `ADNMS_CELERY_TASK_ALWAYS_EAGER=true`.

## Architecture

```mermaid
flowchart LR
    Console["React + TypeScript console"] --> API["FastAPI"]
    API --> DB[("PostgreSQL")]
    API --> Queue[("Redis broker")]
    Queue --> Worker["Celery workers"]
    Worker --> DB
    API --> AD["Active Directory · LDAPS"]
    API --> Windows["Windows endpoints · WinRM"]
    Worker --> Windows
    Worker --> Switches["Managed switches · SNMPv3"]
```

Live deployments use OpenID Connect with group-to-role and group-to-scope mappings. The application uses append-only audit events for tracked operations and can forward those events to syslog. Keep fixture sign-in on a development workstation and use delegated credentials for live integrations.

## Operator resources

| Guide | Use it to |
| --- | --- |
| [Operator reference](docs/operator-reference.md) | Look up API routes, polling behavior, data retention, CSV exports, and local setup. |
| [LDAPS cutover](docs/runbooks/ldaps-cutover.md) | Validate TLS, scope mapping, and delegated access before enabling directory writes. |
| [WinRM enablement](docs/runbooks/winrm-enablement.md) | Verify transport and permissions against a pilot endpoint. |
| [Lab readiness checklist](docs/lab-inventory.md) | Record integration evidence and track rollout prerequisites. |

## Development checks

```bash
uv run --project backend --locked pytest backend/tests -q
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```
