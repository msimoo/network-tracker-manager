<div align="center">

<img src="docs/ad-nms-banner.svg" width="960" alt="" />

# AD-NMS · Network Tracker &amp; Manager

**An operations console for Active Directory, Windows fleets, network monitoring, and IT support.**

[![CI](https://github.com/msimoo/network-tracker-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/msimoo/network-tracker-manager/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3670A0)
![React and TypeScript](https://img.shields.io/badge/React-TypeScript-087EA4)
![SNMPv3](https://img.shields.io/badge/SNMPv3-authPriv-127C69)
![English and Arabic](https://img.shields.io/badge/UI-English%20%7C%20Arabic-475569)

[Feature catalog](#feature-catalog) · [Integration status](#integration-status) · [Quick start](#quick-start) · [Architecture](#architecture) · [العربية](#العربية)

</div>

---

AD-NMS brings the helpdesk, desktop team, and network operators into one browser console. See which Windows PC a staff member is using, check the last software inventory, investigate a switch alert, or hand over an open ticket at the end of a shift. A separate staff portal lets users submit and track support requests.

## Feature catalog

| Workspace | Capabilities |
| --- | --- |
| **Overview and NOC Wallboard** | Directory and fleet counts, recent activity, alert and ticket summaries, traffic charts, an interactive 3D network scene, and a dedicated NOC display. |
| **Directory** | Browse organizational units and search users, groups, and computers. Create, enable, disable, unlock, move, and update accounts. Reset passwords, require password change, set expiration and workstation restrictions, manage group membership, preview bulk CSV imports, and retrieve LAPS passwords with an audit reason. |
| **Stale Account Review** | Review inactive users with a replication margin and explicit exclusions. Draft a dry-run plan, submit it for independent approval, and track per-target outcomes. The worker rechecks accounts before execution. |
| **Windows Endpoints** | Enroll PCs or sync them from AD. Search by hostname, IP, department, or signed-in user. Locate a user's PC, download an RDP file, compare software snapshots, export inventory CSV, and see the age of the last observation. |
| **Windows Remote Control** | Inspect sessions, services, processes, event logs, hardware, local administrators, startup items, and scheduled tasks. Send messages, map printers, clear print queues, refresh Group Policy, purge Kerberos tickets, manage services and processes, run Windows Update or winget actions, check Defender and BitLocker, and perform scoped power, Wake-on-LAN, rename, network repair, and quarantine actions. Supports bounded bulk actions and maintenance-window records with a run-now workflow. |
| **Network Telemetry** | Enroll switch targets, manage encrypted SNMPv3 authPriv credential profiles, label interfaces, chart throughput, and export samples with data-quality flags. Celery beat can schedule polling, alert sweeps, and PostgreSQL telemetry retention. |
| **Infrastructure** | Explore topology, discover hosts on authorized LANs, test TCP reachability to SMB and LDAP, manage local DNS and DHCP records, and review two-person access-port bounce requests. |
| **Security and GPO** | Review locked accounts and quarantined endpoints, browse GPO records and OU links, check directory reachability, manage approved PowerShell runbooks, record just-in-time local admin grants, scan inventory for prohibited software, and manage USB allowlists. |
| **Helpdesk and IT Assets** | Manage ticket assignment, priority, and status. Track equipment, locations, owners, serials, and warranties. Print QR and barcode labels, keep gateway block records, compare switch configuration snapshots, check TLS certificate expiry, export a JSON backup, and open a WebSocket operations feed. |
| **Staff Portal** | Submit and track tickets with a reference code at `/portal`. Staff can view service status cards and use the portal without an administrator session. |
| **Switch Ports, QR, and Handover** | Explore port-to-MAC records, look up PCs by switch port or asset tag, record backup destinations and run history, and generate a Markdown shift-handover digest. |
| **Alerts, Reports, and Audit** | Group repeated events into alert episodes, acknowledge and resolve them, tune alert rules, manage notification channels and send test messages, export compliance CSV or printable HTML, review the append-only audit log, and forward audit events to syslog. |
| **Sign-in and Operator Experience** | Direct AD sign-in or OIDC with PKCE and optional MFA claim enforcement. Map groups to application roles and site or OU scopes. Use English or Arabic RTL, light or dark mode, quick navigation, contextual page guides, or the installable PWA. |

### Advanced Ops

| Area | Workflow available in the console |
| --- | --- |
| **Remote access and patching** | RDP/VNC launch requests with an optional external browser gateway link, a patch advisory catalog with approval records, and a Linux/macOS/FreeBSD host registry with sample SSH command results. |
| **Network and security** | VLAN and 802.1X change records, sample NetFlow/sFlow top talkers, EDR incident intake, and local isolation and release records. |
| **Identity and warranty** | Onboarding and offboarding checklists with app-local ticket and asset updates, sample Entra ID/Intune sync history, and vendor warranty lookup previews. |
| **Wireless and monitoring** | AP inventory, seeded Wi-Fi heatmap measurements, and a rotating NOC wallboard backed by application data. |

## Integration status

- **Configurable transports** include LDAPS, WinRM, SNMPv3 interface telemetry, OIDC, Redis/Celery, and syslog. Validate each against your environment before enabling live operations. The DC health view checks reachability and shows summary indicators. It does not perform a comprehensive replication or FSMO audit.
- **Infrastructure previews** include switch-port MAC polling, access-port bounce, switch configuration capture, and portal service status cards. DNS/DHCP records, pfSense blocks, and advanced VLAN and EDR isolation records are stored locally. Live synchronization, configuration retrieval, and device enforcement for these workflows still require adapters.
- **Advanced integration previews** use sample patch, SSH, flow, Entra/Intune, warranty, and Wi-Fi data. The remote-session workflow needs an external gateway for browser-based control. Domain account provisioning and mailbox creation remain outside the onboarding workflow.
- **Operator-triggered workflows** include NAS/local JSON export, the shift digest, and JIT revocation or expiry sweeps. NAS backup schedules are stored with run history. Automatic scheduled NAS execution is pending. Telegram, Teams, and webhook test delivery can make outbound requests. Email delivery and automatic alert dispatch are pending.

## Quick start

Use Python 3.12 or later with `uv`, Node.js 22 with npm, and Docker Compose. The included Compose file runs PostgreSQL 17 and Redis.

```bash
git clone https://github.com/msimoo/network-tracker-manager.git
cd network-tracker-manager
cp .env.example .env
docker compose up -d --wait postgres redis
uv sync --project backend --locked
uv run --project backend alembic -c backend/alembic.ini upgrade head
npm --prefix frontend ci
```

On PowerShell, use `Copy-Item .env.example .env`. Start the API and web console in separate terminals.

| Service | Command |
| --- | --- |
| API | `uv run --project backend uvicorn app.main:app --app-dir backend --reload --port 8010` |
| Web console | `npm --prefix frontend run dev` |
| Celery worker | `uv run --project backend celery -A app.worker.celery_app worker --loglevel=INFO` |
| Celery beat | `uv run --project backend celery -A app.worker.celery_app beat --loglevel=INFO` |

Open the [console](http://127.0.0.1:5173) and select **Local fixture sign-in**. Try the sample switch charts, directory tree, and staff portal at [`/portal`](http://127.0.0.1:5173/portal). The API serves [OpenAPI documentation](http://127.0.0.1:8010/docs) and a [readiness endpoint](http://127.0.0.1:8010/health/ready).

### Windows and running without Docker

Use an existing PostgreSQL server with separate [migration and runtime roles](docs/operator-reference.md#running-without-docker). Once dependencies and `.env` are ready, run [start-app.bat](start-app.bat) to apply migrations and start the API and frontend. Set `ADNMS_CELERY_TASK_ALWAYS_EAGER=true` for inline development jobs, or run a worker with `--pool=solo` on Windows.

For a single-port Windows deployment, the [startup task installer](ops/windows/install-service.ps1) builds the frontend, migrates the database, and registers a scheduled task to start FastAPI and serve the React bundle on port 8010. Configure the bind address and TLS for your deployment. Run the worker and beat separately if you need scheduled processing.

## Live integration setup

Keep fixture sign-in disabled on live deployments. Configure AD and WinRM with delegated identities and trusted TLS certificates. If you enable direct AD sign-in, set `ADNMS_AD_LOGIN_ENABLED` and define `ADNMS_AD_LOGIN_ROLE_MAP` and `ADNMS_AD_LOGIN_SCOPE_MAP` for your organization. Use [`.env.example`](.env.example) for connection settings, and keep credentials in your local environment.

| Reference | Covers |
| --- | --- |
| [Operator reference](docs/operator-reference.md) | API routes, inventory, exports, alert rules, SNMPv3 simulation, and telemetry retention. |
| [LDAPS cutover](docs/runbooks/ldaps-cutover.md) | Certificate verification, directory scope, and delegated writes. |
| [WinRM enablement](docs/runbooks/winrm-enablement.md) | Pilot endpoint connectivity and permissions. |
| [Lab checklist](docs/lab-inventory.md) | Evidence for moving from fixture mode to live integrations. |

## Architecture

```mermaid
flowchart LR
    Admin["Admin console · React + TypeScript"] --> API["FastAPI · REST + WebSocket"]
    Staff["Staff portal · browser or PWA"] --> API
    API --> DB[("PostgreSQL")]
    API --> Queue[("Redis")]
    Queue --> Worker["Celery worker"]
    Beat["Celery beat"] --> Queue
    Worker --> DB
    API --> AD["Active Directory · LDAPS"]
    API --> Windows["Windows fleet · WinRM"]
    Worker --> Windows
    Worker --> SNMP["Switches · SNMPv3"]
    Worker --> Syslog["Audit sink · Syslog"]
```

## Development checks

```bash
uv run --project backend --locked pytest backend/tests -q
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

---

## العربية

<div dir="rtl" align="right">

**AD-NMS** لوحة لإدارة الدليل النشط وأجهزة ويندوز والشبكة والدعم الفني، بواجهة عربية وإنجليزية مع دعم تطبيق الويب التقدمي.

- **الهوية والصلاحيات** — تسجيل الدخول عبر Active Directory أو OIDC، وتحديد الصلاحيات حسب الموقع أو الوحدة التنظيمية، وإدارة الحسابات والمجموعات والسياسات وكلمات مرور LAPS، مع موافقة ثانية لتعطيل الحسابات الخاملة.
- **أجهزة ويندوز** — جرد البرامج ومقارنة اللقطات، وتحديد الجهاز الذي يستخدمه الموظف، وتنزيل ملف RDP، وإدارة الجلسات والخدمات والطباعة والتحديثات والطاقة عبر WinRM.
- **الشبكة والأمان** — قياس حركة المنافذ عبر SNMPv3، وخريطة تفاعلية، وفحص الاتصال، والتنبيهات، وسجل التدقيق، وتقارير الامتثال.
- **الدعم الفني والأصول** — تذاكر وبوابة للموظفين، وملصقات QR وباركود، ومتابعة الضمان والشهادات، وتصدير النسخ الاحتياطية، وملخص تسليم الوردية.
- **العمليات المتقدمة** — شاشة NOC، وواجهات معاينة للتحديثات وSSH وNetFlow وWi-Fi، وسجلات VLAN والحوادث ومزامنة Entra، وإجراءات محلية لانضمام الموظفين ومغادرتهم. تفاصيل الجاهزية موضحة في قسم [حالة التكامل](#integration-status).

</div>
