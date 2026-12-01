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

## Two-step login (MFA)

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/api/auth/mfa` | session | `enabled`, `recovery_codes_left` |
| POST | `/api/auth/mfa/setup` | session + CSRF | Get `secret` + `otpauth_uri` (show as QR code) |
| POST | `/api/auth/mfa/enable` | session + CSRF | Confirm with a 6-digit code; returns 10 recovery codes (shown once) |
| POST | `/api/auth/mfa/verify` | password-step session + CSRF | Second login step: app code or recovery code |
| POST | `/api/auth/mfa/disable` | session + CSRF | Needs password **and** a code |
| POST | `/api/auth/mfa/recovery-codes` | session + CSRF | New set of recovery codes (old ones stop working) |

Login with MFA on: `/api/auth/login` returns `mfa_required: true` and no organisations. Until
`/mfa/verify` succeeds, every other endpoint returns 401 (log out still works).

Security: TOTP (RFC 6238, 6 digits, 30 s, ±30 s drift); secret encrypted with AES-256-GCM
(`DATA_ENCRYPTION_KEY`), bound to the user; recovery codes stored as HMACs, single use;
each app code works once; 5 wrong codes per 15 minutes per account; turning MFA on or off
signs out the user's other devices. **Platform admins cannot use the admin area without MFA.**

## Email: verify address and reset password

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| POST | `/api/auth/verify-email` | — (rate limited) | Confirm address with the emailed token |
| POST | `/api/auth/resend-verification` | session + CSRF | New link (3 per hour); old links stop working |
| POST | `/api/auth/forgot-password` | — (rate limited) | Always the same answer; email only if the account exists |
| POST | `/api/auth/reset-password` | — (rate limited) | New password with the emailed token; signs out every session |

Links: verify 24 hours, reset 1 hour, single use, newest link only, stored as SHA-256 hashes.
Sign-up sends the verification email. Owners/admins must confirm their email before inviting.
Invitations are emailed (the link is also shown once to copy). Security alerts are emailed
when the password is reset or two-step login is turned on/off. Emails are sent after the
response; failures are recorded in `email_log` (no bodies or links) and never break the
user's action.

## Team

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/api/members` | member | Team list |
| PATCH | `/api/members/{id}` | `members.manage` + CSRF | Change role and/or status (active/disabled) |
| DELETE | `/api/members/{id}` | `members.manage` + CSRF (or yourself, to leave) | Remove member |
| POST | `/api/invitations` | `members.manage` + CSRF | Invite by email + role; returns the link token once |
| GET | `/api/invitations` | `members.manage` | Open invitations (with `expired` flag) |
| DELETE | `/api/invitations/{id}` | `members.manage` + CSRF | Cancel an invitation |
| POST | `/api/invitations/preview` | — (rate limited) | Show org, email and role for a link |
| POST | `/api/invitations/accept` | session + CSRF | Signed-in user joins (email must match) |
| POST | `/api/invitations/accept-new` | — (rate limited) | New person creates account with the invited email and joins |

Rules: nobody changes their own role or status; only owners grant, change or remove owners;
every organisation keeps at least one active owner; links expire after 7 days, work once,
and only for the invited email; re-inviting replaces the old link; only a hash of each link
is stored. The link is emailed and also shown once to the inviter.

## Every request in an organisation

1. Session valid → 2. CSRF (unsafe methods) → 3. active membership in an active organisation
→ 4. RLS context set → 5. permission check. Removing a member takes effect on their next request.

## Not yet built (planned)

- Optional two-step login (MFA, authenticator app).
- Trusted proxy setting for real client IPs behind Render/Vercel.
