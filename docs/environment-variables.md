# Environment variables

Each environment (development, staging, production) has its own values. Real values live in `.env` (local) or the hosting platform's secret settings — never in git.

## Backend (`apps/api`)

| Variable | Required | Example | Notes |
| --- | --- | --- | --- |
| `ENVIRONMENT` | No | `development` | One of `development`, `test`, `staging`, `production` |
| `DEBUG` | No | `false` | Must be `false` in staging and production |
| `DATABASE_URL` | Yes | `postgresql+psycopg://user:pass@host:5432/db` | PostgreSQL only |
| `DATABASE_POOL_SIZE` | No | `5` | 1–50 |
| `SECRET_KEY` | Yes | (random) | Min 16 chars in development, min 32 in staging/production |
| `CORS_ORIGINS` | No | `http://localhost:3000` | Comma-separated. `*` is refused in staging/production |
| `REDIS_URL` | Yes | `redis://localhost:6379/0` | Rate limits now; job queues later |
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

New variables (AI providers, payments, storage, email) will be added here in the phase that introduces them.
