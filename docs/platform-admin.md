# Platform administration

For Workflux staff who run the SaaS. Customers never see this area (non-admins get 404).

## Create the first admin (on the server)

The person must sign up on the website first. Then, on the server:

```
cd apps/api
python -m app.cli grant-platform-admin --email you@workfluxhq.site --role superadmin
```

There is no way to become an admin through the website. **The admin must then turn on
two-step login** (authenticator app) — the admin area refuses accounts without it. After that, a superadmin can add
other admins in the admin API.

## Roles

| Role | Can |
| --- | --- |
| superadmin | Everything below + suspend/reactivate customers + manage admins |
| support | View customers' account details, platform log; request support access |

Rules: you cannot remove yourself; there is always at least one superadmin.

## What admins can and cannot see

| Always visible (account details) | Never visible without customer approval (content) |
| --- | --- |
| Organisation name, address, type, status, created date | Workspaces and everything inside them |
| Member names, emails, roles, status; member counts | Brand files, campaigns, content, leads, AI memory (future) |
| Platform-level log (sign-ups, logins, admin changes) | The customer's own audit log |

This is enforced by the database (Row-Level Security, migration `0005`), not only the code.

## Support access (to see content)

1. Admin requests access for one organisation with a reason (`POST /api/admin/support-access`).
2. The customer's Owner/Admin (`org.manage`) sees the request and reason, then approves for
   1–72 hours, or denies (`/api/support-access`).
3. Admin enters support mode (`.../enter`). Access is **read-only**.
4. Every page viewed is written to the **customer's own audit log** (`support.viewed`).
5. Access ends when time runs out, the customer revokes it, the admin exits, or the admin
   loses admin rights — checked on every request.

## Suspending a customer

Superadmins can suspend (members lose access immediately) and reactivate, with a reason.
The action is recorded in the customer's own audit log so they can see it.

## Admin endpoints

| Method | Path | Who |
| --- | --- | --- |
| GET | `/api/admin/me` | admin |
| GET | `/api/admin/organizations?search=&status=&limit=&offset=` | admin |
| GET | `/api/admin/organizations/{id}` | admin |
| POST | `/api/admin/organizations/{id}/suspend` · `/reactivate` | superadmin |
| GET | `/api/admin/audit-events` | admin |
| GET/POST | `/api/admin/admins` · DELETE `/api/admin/admins/{user_id}` | superadmin |
| POST/GET | `/api/admin/support-access` | admin |
| POST | `/api/admin/support-access/{id}/enter` · `/api/admin/support-access/exit` | admin |
| GET | `/api/support-access` · POST `/{id}/approve` `/deny` `/revoke` | customer `org.manage` |

## Planned

- Revenue, usage and AI infrastructure views arrive with billing (Phase 6) and AI (Phase 3).
