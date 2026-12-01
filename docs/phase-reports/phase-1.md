# Phase 1 — SaaS foundation: completion report

Date: 2026-12-01 · Repo: `madisonjames1960-dot/workflux-marketing-hq` · Status: **complete,
with the open items listed at the end** (none block Phase 2).

## What was built

| Step | Delivered |
| --- | --- |
| 1 | Repo layout, FastAPI backend, settings per environment (refuses unsafe production settings), health checks, Alembic migrations, CI |
| 2 | Users, organisations, workspaces (agencies: one per client), roles, permissions, memberships, append-only audit log, **PostgreSQL Row-Level Security** on every tenant table |
| 3 | Sign-up (creates user + organisation), login, logout, organisation switching; Argon2id passwords; server-side sessions in HttpOnly cookies (stored hashed); CSRF tokens; Redis rate limits |
| 4 | Team invitations (single use, 7 days, only for the invited email), change role, turn access off/on, remove, leave; owner safety rules |
| 5 | Platform admin area (superadmin/support) with **no automatic access to customer content**; customer-approved, time-limited, read-only, fully logged support access; suspend/reactivate customers |
| 6 | Two-step login (authenticator app + 10 single-use backup codes); secrets encrypted (AES-256-GCM); required for platform admins |
| 7 | Web app (Next.js): sign-up, sign-in + code step, choose organisation, accept invitation, app layout with menu, team page, security page; phone, tablet and desktop |
| 8 | Email via Resend: confirm address, forgot/reset password, invitation emails, security alerts |

## Acceptance tests from the brief

| Test | Result | Evidence |
| --- | --- | --- |
| A. A business can register and create an organisation | **Pass** | `test_auth_api.py::test_business_can_register_and_create_organisation`; browser test "sign up, invite a colleague…" |
| B. Two organisations cannot access each other's data | **Pass** | `test_tenant_isolation.py` (database level), `test_auth_api.py::test_two_orgs_over_http_see_only_their_own_workspaces`, team regression tests |
| L. Platform admins manage the SaaS without unrestricted access to customer information | **Pass** | `test_platform_admin.py` (20 tests); key tests proven to fail when the protection is removed |
| M. Interface works across screen sizes | **Pass for Phase 1 screens** | 8 browser scenarios × 2 devices (desktop 1280 px, Pixel 7 phone) incl. "no sideways scrolling" |
| C–K, N | Later phases | Onboarding (2), AI (3–4), approvals (5), billing (6), integrations (7), backups (10) |

## Test results (final run)

| Suite | Result |
| --- | --- |
| Backend (pytest, real PostgreSQL 16 + Redis) | **143 passed** |
| Web unit tests (Vitest) | **9 passed** |
| Browser end-to-end (Playwright, real Chrome, real backend + database), desktop + phone | **16 passed** |
| Migrations upgrade → downgrade → upgrade | Pass for all 7 |
| Dependency security scans (pip-audit, npm audit) | No known vulnerabilities |
| GitHub CI (both jobs, non-superuser database role) | Pass |

## Security in place

- Tenant isolation enforced by the database (FORCE RLS), checked to run as a non-superuser.
- Argon2id passwords; session, invite, email and support tokens stored only as hashes.
- HttpOnly + SameSite cookies, CSRF tokens, security headers on the web app.
- Rate limits: login, sign-up, two-step codes, invitation links, email links.
- No account guessing: same answer for wrong password vs unknown email, and for
  "forgot password" with unknown emails.
- Two-step login; required for platform admins.
- Secrets in the database encrypted with a key kept outside the database.
- Audit log that cannot be edited; customers see what the platform did in their account.
- Emails: user-entered names are HTML-escaped; bodies and links are never stored.

## Problems found and fixed during Phase 1

1. A membership could point at another organisation's custom role (fixed with a database check).
2. A user's memberships in *other* organisations leaked into team lists and the "last owner"
   count (fixed at the root, migration 0004; regression tests proven to fail without the fix).
3. Pending changes could be saved under the wrong organisation when switching (fixed globally).
4. Platform log events were refused on save because of a read-back under RLS (fixed).
5. CI ran tests as a database superuser, which skips RLS — 9 isolation tests failed (CI fixed).
6. Two libraries with known security issues were replaced by fixed versions before release.
7. Next.js fixes the backend address at build time (documented for deployment).
8. A stray Redis data file was committed (removed and ignored).

## Open items (carried forward)

| Item | Why open | When |
| --- | --- | --- |
| Real email send through Resend | Needs the Marketing HQ Resend key and a verified sending domain on the live server | At first deployment (staging) |
| Sending address | Decision needed (e.g. `no-reply@workfluxhq.site`) | Before staging |
| Staging + production deployment | Not deployed yet; Render free plan sleeps — paid plan needed for customers | Staging soon; production in Phase 10 |
| Real client IP behind the hosting proxy | Rate limits use the connection IP until the proxy setting is configured | At deployment |
| Email retries | Emails are sent after the response; failures are logged but not retried yet | Phase 3 (background workers) |
| Platform admin web screens | Admin backend is complete; screens not built | Before launch |
| Backup and restore test (acceptance N) | Production-readiness task | Phase 10 |

## Next: Phase 2 — Business onboarding

Business profile wizard, industries and markets, brand identity, file uploads (S3-compatible
storage), knowledge extraction for the AI employees, and a brand builder for businesses
without brand guidelines.
