# Workflux Marketing HQ

A multi-tenant AI marketing SaaS: each subscribing business gets its own coordinated AI marketing department.

This is an **independent product**. It shares no code, database, credentials or hosting with other Workflux products.

## Status

| Phase | State |
| --- | --- |
| 0 — Inspection and architecture | Approved |
| 1 — SaaS foundation | In progress (steps 1–5 done: backend skeleton, tenancy + RLS, sign-up/login, team + roles, platform admin, two-step login) |

## Repository layout

```
apps/api       FastAPI backend (Python 3.12, PostgreSQL 16)
apps/web       Next.js web app            (later in Phase 1)
apps/desktop   Tauri desktop shell        (Phase 9)
packages/      Shared code (generated API client)
infra/         Docker and deployment config
docs/          Architecture, environment variables, phase reports
```

## Run the backend locally (Windows PowerShell)

Needs Python 3.12, PostgreSQL 16 and Redis (on Windows: Memurai or Redis in WSL). Docker is **not** required for local development.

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

## Run the tests

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://wmhq_app:YOUR_PASSWORD@localhost:5432/wmhq_test"
pytest
ruff check .
```

Tests use a real PostgreSQL test database, never the development or production one.
