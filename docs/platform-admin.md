# Platform administration

For Workflux staff who run the SaaS. Customers never see this area (non-admins get 404).

## Create the first admin (on the server)

The person must sign up on the website first. Then, on the server:

```
cd apps/api
python -m app.cli grant-platform-admin --email you@workfluxhq.site --role superadmin
```

No server shell (for example Render's free plan)? Set `PLATFORM_ADMIN_EMAILS` on the API
service to the person's email (comma-separated for several) and let it restart. On every
start the API makes those accounts superadmins if they are not admins yet. It only adds:
removing an email from the list does not take admin rights away.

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
| GET | `/api/admin/billing?search=&limit=&offset=` | admin |
| POST | `/api/admin/billing/{id}` (`extend_trial` + `days`, `make_free` + `reason`, `end_free`) | superadmin |

## Customers and trials (billing)

The web app shows **Customers and trials** (`/admin/billing`) in the sidebar to platform admins only.
It lists every customer with their owner, number of people, plan and the day their free trial ends.

- **Extend trial** adds days (1 to 365) from the later of today or the current trial end. Not for paying or free customers.
- **Make free** gives free access with no end date, with a reason for your records. Not for paying customers.
- **End free access** starts a fresh 14-day trial.

Every change is written to the customer's audit log as `platform.billing_*`.

Billing rules: every new customer gets a 14-day free trial. Plans are Starter (3 people), Growth (5) and
Business (unlimited) at ₦15,000 / ₦25,000 / ₦35,000 a month ($15 / $25 / $35), yearly = 11 months' price.
Payment is by Paystack (`/api/billing/paystack/webhook` must be set as the business's webhook URL).
When a trial or plan ends the account becomes view-only: reading works, changes return 402, scheduled work waits.
A failed renewal gives 3 days' grace first.

## Planned

- Revenue and usage views.
