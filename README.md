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

The Vite development server proxies `/api` to `http://127.0.0.1:8010`. Open `http://127.0.0.1:5173`, choose **Local fixture sign-in**, and run the protected fixture job from the dashboard.

## Checks

```powershell
uv sync --project backend --locked
uv run --project backend pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

