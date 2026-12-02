# Test version (staging) — Neon + Render, $0

| Piece | Where | Plan |
| --- | --- | --- |
| Database (PostgreSQL) | Neon, region Frankfurt (AWS eu-central-1) | Free (no expiry; sleeps when idle) |
| Backend (FastAPI) | Render web service `marketing-hq-staging-api`, Frankfurt | Free (sleeps after 15 min idle) |
| Web app (Next.js) | Render web service `marketing-hq-staging-web`, Frankfurt | Free (sleeps after 15 min idle) |
| Redis | none — rate limits are stored in PostgreSQL | — |
| Email | Resend | Free tier |

## Database logins

Neon's owner login (`neondb_owner`) can **skip Row-Level Security**, so the app never uses it
for normal work:

- `MIGRATION_DATABASE_URL` = Neon's owner connection string (setup and migrations only).
- On every start the backend runs `python -m app.cli provision-db-role`, which creates (or
  updates the password of) the restricted login `wmhq_app` (no superuser, no BYPASSRLS, rows
  only) and proves it is restricted.
- The app connects as `wmhq_app` (built from `MIGRATION_DATABASE_URL` + `APP_DB_PASSWORD`).
- In staging/production the backend **refuses to start** if its login could skip RLS.

Use Neon's connection string with **connection pooling turned off** (the direct one).

## Backend environment (Render → marketing-hq-staging-api → Environment)

| Key | Value |
| --- | --- |
| `ENVIRONMENT` | `staging` |
| `PYTHON_VERSION` | `3.12.7` |
| `MIGRATION_DATABASE_URL` | Neon owner connection string — **you paste this** |
| `APP_DB_PASSWORD` | random, 32+ characters (set at creation) |
| `SECRET_KEY` | random (set at creation) |
| `DATA_ENCRYPTION_KEY` | random 32 bytes, base64 (set at creation; back it up) |
| `APP_BASE_URL`, `CORS_ORIGINS` | the web app's address |
| `EMAIL_BACKEND` | `resend` |
| `EMAIL_FROM` | e.g. `Workflux Marketing HQ <no-reply@workflux.site>` (domain verified in Resend) |
| `RESEND_API_KEY` | Marketing HQ's own Resend key — **you paste this** |

Build: `cd apps/api && pip install -r requirements.txt`
Start: `cd apps/api && python -m app.cli provision-db-role && alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`

## Web app environment (Render → marketing-hq-staging-web → Environment)

| Key | Value |
| --- | --- |
| `API_ORIGIN` | the backend's address (read at **build** time) |
| `NODE_VERSION` | `22` |
| `NEXT_TELEMETRY_DISABLED` | `1` |

Build: `cd apps/web && npm ci && npm run build`
Start: `cd apps/web && npx next start -p $PORT`

## First platform admin

Sign up on the website, then in Render → backend → **Shell**:
`cd apps/api && python -m app.cli grant-platform-admin --email you@... --role superadmin`,
then turn on two-step login in Security (the admin area requires it).

## Known limits of the test version

- First visit after 15 idle minutes takes about a minute (free plans sleep).
- All requests reach the backend through the web app, so the per-IP login limit is shared
  by everyone; the per-email limit still applies. Fixed when a trusted proxy setting is added.
