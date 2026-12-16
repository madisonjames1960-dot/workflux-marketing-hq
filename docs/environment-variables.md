# Environment variables

Each environment (development, staging, production) has its own values. Real values live in `.env` (local) or the hosting platform's secret settings — never in git.

## Backend (`apps/api`)

| Variable | Required | Example | Notes |
| --- | --- | --- | --- |
| `ENVIRONMENT` | No | `development` | One of `development`, `test`, `staging`, `production` |
| `DEBUG` | No | `false` | Must be `false` in staging and production |
| `DATABASE_URL` | Yes* | `postgresql://user:pass@host:5432/db` | The app's login. Must **not** be able to skip RLS (checked at start in staging/production). *Or leave empty and use the two below |
| `MIGRATION_DATABASE_URL` | No | Neon owner string | Login for setup + migrations only |
| `APP_DB_PASSWORD` | No | random 32+ chars | With `MIGRATION_DATABASE_URL`: the backend creates/uses the restricted login `APP_DB_ROLE` |
| `APP_DB_ROLE` | No | `wmhq_app` | Name of that restricted login |
| `DATABASE_POOL_SIZE` | No | `5` | 1–50 |
| `SECRET_KEY` | Yes | (random) | Min 16 chars in development, min 32 in staging/production |
| `DATA_ENCRYPTION_KEY` | Yes | (random) | 32 random bytes, base64. Encrypts secrets in the database (MFA now, integration tokens later). **Back it up**: if lost, those secrets cannot be read. Different per environment |
| `CORS_ORIGINS` | No | `http://localhost:3000` | Comma-separated. `*` is refused in staging/production |
| `APP_BASE_URL` | Yes (prod) | `https://app.workfluxhq.site` | Web app address used in email links. Must be https in staging/production |
| `EMAIL_BACKEND` | Yes (prod) | `resend` | `resend` (real email), `console` (log only, default), `file` (local/E2E), `memory` (tests). Staging/production must use `resend` |
| `RESEND_API_KEY` | Yes (prod) | `re_...` | Secret. A key made **only** for Marketing HQ, with "Sending access". Set it in Render's environment settings, never in git or chat |
| `PAYSTACK_SECRET_KEY` | Yes (to take payments) | `sk_test_...` / `sk_live_...` | Secret. From Marketing HQ's **own** Paystack business (Settings → API Keys & Webhooks). Set it in Render only. Empty = the Pay buttons say online payment is not set up yet |
| `PAYSTACK_USD_ENABLED` | No | `false` | `true` shows dollar prices too. Only after Paystack has approved USD for the business |
| `PLATFORM_ADMIN_EMAILS` | No | empty | Emails (comma-separated) made platform superadmins when the API starts, for hosts with no shell. Only adds, never removes |
| `EMAIL_FROM` | Yes (prod) | `Workflux Marketing HQ <no-reply@workfluxhq.site>` | Sender. Its domain must be verified in Resend |
| `EMAIL_FILE_PATH` | No | `sent-emails.jsonl` | Only for `EMAIL_BACKEND=file` |
| `REDIS_URL` | No | `redis://localhost:6379/0` | Empty = rate limits stored in PostgreSQL. Needed later for background workers |
| `AI_REQUEST_TIMEOUT_SECONDS` | No | `60` | Longest wait for one AI answer (5–600) |
| `AI_MAX_RETRIES` | No | `2` | Extra tries after a rate limit, outage or timeout (0–5) |
| `AI_DEFAULT_MONTHLY_BUDGET_USD` | No | `5.00` | AI spend per customer per month, unless a platform admin sets their own figure |
| `AI_PRACTICE_PROVIDER` | No | `auto` | `auto` = labelled practice answers allowed everywhere except production, until a real provider is set up. `on` / `off` to force |
| `SESSION_COOKIE_NAME` | No | `wmhq_session` | |
| `SESSION_IDLE_HOURS` | No | `168` | Sign out after this long with no activity (1–720) |
| `SESSION_ABSOLUTE_DAYS` | No | `30` | Sign out after this long regardless (1–90) |
| `LOGIN_LIMIT_PER_IP` | No | `20` | Login attempts per IP per 15 min |
| `LOGIN_LIMIT_PER_EMAIL` | No | `8` | Login attempts per email per 15 min |
| `REGISTER_LIMIT_PER_IP_HOUR` | No | `10` | Sign-ups per IP per hour |
| `TEST_REDIS_URL` | Tests only | `redis://localhost:6379/15` | Wiped before each test |
| `TEST_DATABASE_URL` | Tests only | `postgresql+psycopg://…/wmhq_test` | Separate throwaway database |

Generate a secret key:

```
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Generate a data encryption key:

```
python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"
```

New variables (AI providers, payments, storage, email) will be added here in the phase that introduces them.

## File storage (Phase 2.2)

| Variable | Example | Notes |
|---|---|---|
| `STORAGE_BACKEND` | `s3` | `s3` (Cloudflare R2 / any S3), `local` (development only), `memory` (tests only). Production refuses anything but `s3`. On staging with `local`, uploads are refused with a clear message (hosted disks are wiped on restart). |
| `S3_BUCKET` | `marketing-hq-staging` | |
| `S3_ENDPOINT_URL` | `https://<account>.r2.cloudflarestorage.com` | Must be https on staging/production. |
| `S3_REGION` | `auto` | R2 uses `auto`. |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | (secret) | R2 API token limited to this one bucket, Object Read & Write. |
| `STORAGE_LOCAL_PATH` | `uploads` | Only for `local`. |
| `MAX_UPLOAD_MB` | `15` | 1–100. |

AI provider keys (Anthropic, OpenAI, Ollama) are not environment variables. A platform
superadmin adds them in the admin area (`/api/admin/ai/providers`); they are stored
encrypted with `DATA_ENCRYPTION_KEY` and never shown again.

## Gemini one-time setup and background AI worker (Phase 3)

| Variable | Example | Notes |
|---|---|---|
| `GEMINI_API_KEY` | (secret) | Only used once: if no AI provider exists yet, startup creates a Gemini provider with this key stored **encrypted in the database** (as if a platform admin added it). After that the database copy is used; the variable can be removed. |
| `GEMINI_FAST_MODEL` / `GEMINI_SMART_MODEL` | `gemini-3.5-flash-lite` | Models for the two AI levels at that first setup. Later changes are made by the platform admin. |
| `GEMINI_INPUT_PRICE_PER_MTOK` / `GEMINI_OUTPUT_PRICE_PER_MTOK` | `0.30` / `2.50` | USD per 1M tokens, used for budgets. Check Google's price page; the platform admin can edit. |
| `RUN_AI_WORKER` | (unset) | Runs background AI tasks inside the web server. Unset = on for staging, off elsewhere; production runs `python -m app.cli ai-worker` as its own service. |

At startup on staging/production the log shows `ai setup: ...` and `ai check: ...` (one tiny real call per model level, not charged to any customer).
