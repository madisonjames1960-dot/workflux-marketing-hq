# Workflux Marketing HQ

A multi-tenant AI marketing SaaS: each subscribing business gets its own coordinated AI marketing department.

This is an **independent product**. It shares no code, database, credentials or hosting with other Workflux products.

## Status

| Phase | State |
| --- | --- |
| 0 — Inspection and architecture | Approved |
| 1 — SaaS foundation | Complete — see `docs/phase-reports/phase-1.md` |
| 2 — Business onboarding | Next |

## Repository layout

```
apps/api       FastAPI backend (Python 3.12, PostgreSQL 16)
apps/web       Next.js web app (TypeScript, Tailwind)
apps/desktop   Tauri desktop shell        (Phase 9)
packages/      Shared code (generated API client)
infra/         Docker and deployment config
docs/          Architecture, environment variables, phase reports
```

## Run the backend locally (Windows PowerShell)

Needs Python 3.12 and PostgreSQL 16. Redis is optional (rate limits use PostgreSQL without it). Docker is **not** required for local development.

```powershell
cd apps\api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env          # then edit .env with your local database password
alembic upgrade head
uvicorn app.main:app --reload --port 8800
```

Open http://127.0.0.1:8800/api/health and http://127.0.0.1:8800/api/docs

## Test version online

See `docs/deploy-staging.md`.

## Run the web app locally

Needs Node.js 20+. Start the backend first (above), then in a second window:

```powershell
cd apps\web
npm install
npm run dev
```

Open http://localhost:3000. The web app forwards `/api/*` to the backend at
`http://127.0.0.1:8800` (change with `API_ORIGIN`; for `npm run build` it must be set before
building). For local development the backend's `CORS_ORIGINS` is not needed, because the
browser only talks to the web app.

## Run the tests

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://wmhq_app:YOUR_PASSWORD@localhost:5432/wmhq_test"
pytest
ruff check .
```

Tests use a real PostgreSQL test database, never the development or production one.

Web: `npm run typecheck`, `npm test` (unit), and `npx playwright test` (real browser,
see `apps/web/e2e/README.md`).

## Brand Protection
Bayo, the Digital Supervisor, checks daily for look-alike domains, certificates with the brand name and cloned pages. See `docs/phase-reports/brand-protection.md`.
