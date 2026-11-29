# AD-NMS

Internal Active Directory, endpoint, and network operations platform.

## Local development

1. Copy `.env.example` to `.env` and replace local-only passwords.
2. Start PostgreSQL and Redis with `docker compose up -d postgres redis`.
3. Apply the schema with `uv run --project backend alembic -c backend/alembic.ini upgrade head`.
4. Start the API with `uv run --project backend uvicorn app.main:app --app-dir backend --reload --port 8010`.
5. Start a worker with `uv run --project backend celery -A app.worker.celery_app worker --loglevel=INFO`.
6. Install and start the UI with `npm --prefix frontend install` and `npm --prefix frontend run dev`.

Fixture jobs are available only while `ADNMS_FIXTURE_MODE=true`. Real AD, WinRM, and SNMP integrations remain disabled until their lab gates pass.

Local fixture mode exposes `POST /api/v1/auth/dev-session` for browser testing. Keep fixture mode disabled outside a developer workstation. Production login requires all OIDC settings shown in `.env.example`, a random state secret of at least 32 characters, and organization group-to-role and group-to-scope mappings.

The Vite development server proxies `/api` to `http://127.0.0.1:8010`. Open `http://127.0.0.1:5173`, choose **Local fixture sign-in**, and browse the fixture directory or run the protected fixture job from the dashboard.

## Active Directory module

Fixture mode serves one lab tree: `AD-NMS Lab` → `Pilot Users`, `Pilot Computers`, `Legacy Users`. `Pilot Users` holds a locked and an unlocked test account; `Legacy Users` is outside the `ou:pilot` scope so denial paths can be exercised from the UI.

| Route | Notes |
|---|---|
| `GET /api/v1/ad/objects` | Cursor-paginated children of an OU, filtered to the caller's scopes |
| `POST /api/v1/ad/users/{id}/unlock` | Requires `ad.user.unlock`, CSRF, and a target inside scope |
| `POST /api/v1/ad/users/{id}/reset-password` | Requires `ad.user.reset`; the password is used once and never stored |

Both write routes take a `request_key`, record intent before touching the directory, and return the prior result for a duplicate submission. LDAPS is not wired yet: outside fixture mode the directory module answers 503, and `ADNMS_AD_WRITE_ENABLED` gates the write routes until the lab transport and delegation checks in `docs/lab-inventory.md` pass.

## Network telemetry module

Fixture mode enrolls two switches — `LAB-CORE-01` in `site:lab-a` and `LAB-ACCESS-02` in `site:lab-b` — with 39 minutes of seeded history. The history deliberately contains one collection gap and one agent restart so the quality flags and chart gaps can be reviewed without lab hardware.

| Route | Notes |
|---|---|
| `GET /api/v1/network/devices` | Devices inside the caller's `site:` scopes |
| `GET /api/v1/network/devices/{id}/interfaces` | Ports with classification, speed, and the latest derived rate |
| `GET /api/v1/network/interfaces/{id}/samples?minutes=` | Bounded series with per-point quality flags |
| `POST /api/v1/network/devices/{id}/poll` | Fixture collector; requires `network.poll` |

A rate is `8 × octet delta ÷ actual elapsed seconds ÷ 1,000,000`. Octet counts use `numeric(20,0)` so the full unsigned 64-bit counter range fits. A point is suppressed rather than zeroed when the observation is a baseline, a duplicate timestamp, out of order, beyond the 300-second gap threshold, or after a counter or uptime regression — the UI draws a gap instead of a misleading line.

SNMPv3 collection is not wired yet: outside fixture mode these routes answer 503.

## Checks

```powershell
uv sync --project backend --locked
uv run --project backend pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

