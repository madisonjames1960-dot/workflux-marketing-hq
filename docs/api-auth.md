# Authentication and organisation API

All endpoints are under `/api`. Interactive docs: `/api/docs` (not in production).

## How sign-in works

- Sign-in sets an **HttpOnly, SameSite=Lax** cookie (`wmhq_session`), HTTPS-only in staging/production.
  JavaScript cannot read it.
- The database stores only a SHA-256 hash of the session token.
- Responses include a `csrf_token`. Send it as the `X-CSRF-Token` header on every
  POST/PUT/PATCH/DELETE. Requests without it get 403.
- Sessions end after 7 days of no activity or 30 days in total, on logout, or when the
  user is disabled.
- Passwords: Argon2id hashes. 10–128 characters, not trivial, must not contain the email name.
- Wrong password and unknown email give the same answer and take the same time.
- Rate limits (Redis): login 20/IP and 8/email per 15 minutes; sign-up 10/IP per hour.
  Over the limit: 429 with `Retry-After`.

## Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| POST | `/api/auth/register` | — | Create user + organisation, sign in |
| POST | `/api/auth/login` | — | Sign in |
| POST | `/api/auth/logout` | session + CSRF | Sign out (session revoked) |
| GET | `/api/auth/me` | session | User, organisations, current org, CSRF token |
| POST | `/api/auth/switch-organization` | session + CSRF | Choose which organisation to work in |
| POST | `/api/organizations` | session + CSRF | Create another organisation |
| GET | `/api/organizations/current` | member | Current organisation |
| GET | `/api/workspaces` | member | Workspaces of current organisation |
| POST | `/api/workspaces` | `workspaces.manage` + CSRF | Agencies: add a client workspace |

## Every request in an organisation

1. Session valid → 2. CSRF (unsafe methods) → 3. active membership in an active organisation
→ 4. RLS context set → 5. permission check. Removing a member takes effect on their next request.

## Not yet built (planned)

- Email verification and password reset (needs email sending — Resend).
- Optional two-step login (MFA, authenticator app).
- Trusted proxy setting for real client IPs behind Render/Vercel.
