# Tenant isolation

Each customer organisation's data is separated inside PostgreSQL itself, not only in the Python code.

## How it works

1. Every tenant table has an `organization_id` column.
2. Every database transaction sets two transaction-local values (`app/core/tenancy.py`):
   - `app.current_org_id` — the organisation being acted for
   - `app.current_user_id` — the signed-in user
3. Row-Level Security policies (migration `0001`) only return or accept rows whose
   `organization_id` equals `app.current_org_id`. `FORCE ROW LEVEL SECURITY` applies this
   even to the table owner.
4. With no organisation set, tenant tables return nothing.
5. The values are transaction-local, so they cannot leak to another request through the
   connection pool.

## Tables and rules

| Table | Read | Write |
| --- | --- | --- |
| organizations | current org, or orgs the user is an active member of | current org only |
| workspaces | current org | current org |
| memberships | current org; the user's own memberships elsewhere **only when no org is selected** (org picker) | current org |
| invitations | current org | current org |
| roles, role_permissions | system roles (shared) + current org | current org only; system roles cannot change |
| audit_events | current org | insert only; no update or delete (plus a trigger as a second lock) |
| users, permissions | global (not tenant data) | — |

Extra guard: a membership can only use a system role or a role of its own organisation
(trigger `app_check_role_in_same_org`), because foreign keys ignore RLS.

## Platform admins and support access

Platform-admin mode can read account details of every customer but no content. Content
needs a customer-approved, time-limited, read-only support grant. See `platform-admin.md`.

## Requirements for every deployment

- The app must connect as a normal database user: **not** a superuser and **without**
  `BYPASSRLS` (superusers skip RLS). A test checks this.
- Every new tenant table must enable and force RLS in its migration, with a policy, and
  have isolation tests. Content tables must **not** get a platform-admin policy.

## Tests

`apps/api/tests/test_tenant_isolation.py` — acceptance test B.
