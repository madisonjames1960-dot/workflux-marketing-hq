"use client";

import { useCallback, useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { type AdminBillingRow, formatDay } from "@/lib/billing";

type Page = { items: AdminBillingRow[]; total: number; waiting: number; billing_enabled: boolean; approval_required: boolean };
type ApprovalFilter = "" | "pending" | "approved" | "removed" | "declined";

const FILTERS: { key: ApprovalFilter; label: string }[] = [
  { key: "pending", label: "Waiting" },
  { key: "approved", label: "Approved" },
  { key: "removed", label: "Removed" },
  { key: "declined", label: "Declined" },
  { key: "", label: "All" },
];

const APPROVAL: Record<AdminBillingRow["approval_status"], { label: string; tone: "brand" | "green" | "amber" | "red" | "neutral" }> = {
  pending: { label: "Waiting", tone: "amber" },
  approved: { label: "Approved", tone: "green" },
  declined: { label: "Declined", tone: "neutral" },
  removed: { label: "Access removed", tone: "red" },
};

/** What the admin needs at a glance: the plan, and the day free use ends. */
function describe(r: AdminBillingRow): { label: string; tone: "brand" | "green" | "amber" | "red" | "neutral"; until: string } {
  if (r.status === "free") return { label: "Free", tone: "green", until: r.free_reason || "No end date" };
  if (r.status === "trialing") {
    const left = r.days_left === 1 ? "1 day left" : `${r.days_left} days left`;
    return { label: "Free trial", tone: "brand", until: `${formatDay(r.trial_ends_at)} (${left})` };
  }
  if (r.status === "active") return { label: r.plan_name, tone: "green", until: `Paid until ${formatDay(r.current_period_end)}` };
  if (r.status === "cancelled") return { label: `${r.plan_name}, cancelled`, tone: "amber", until: `Ends ${formatDay(r.current_period_end)}` };
  if (r.status === "past_due") return { label: "Payment failed", tone: "amber", until: `Locks ${formatDay(r.grace_ends_at)}` };
  const ended = r.current_period_end ?? r.trial_ends_at;
  return { label: "View-only", tone: "red", until: ended ? `Ended ${formatDay(ended)}` : "Ended" };
}

function canExtend(r: AdminBillingRow) {
  return !["active", "past_due", "free"].includes(r.status);
}

export default function AdminBillingPage() {
  const [page, setPage] = useState<Page | null>(null);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<ApprovalFilter>("pending");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async (q: string, approval: ApprovalFilter) => {
    try {
      const params = new URLSearchParams();
      if (q.trim()) params.set("search", q.trim());
      if (approval) params.set("approval_status", approval);
      const query = params.toString();
      setPage(await api<Page>(`/api/admin/billing${query ? `?${query}` : ""}`));
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 404
          ? "This page is only for Marketing HQ platform admins."
          : e instanceof ApiError
            ? e.message
            : "Could not load the list",
      );
    }
  }, []);

  useEffect(() => {
    load("", "pending");
  }, [load]);

  async function decide(r: AdminBillingRow, action: "approve" | "decline" | "remove") {
    if (action === "remove" && !window.confirm(`Turn off access for ${r.name}? Their data is kept, and you can approve them again later.`)) return;
    if (action === "decline" && !window.confirm(`Decline ${r.name}? You can still approve them later.`)) return;
    setError(null);
    setNotice(null);
    setBusy(r.organization_id);
    try {
      await api<AdminBillingRow>(`/api/admin/billing/${r.organization_id}/approval`, { method: "POST", body: { action } });
      const done = action === "approve" ? "approved. We emailed the owner." : action === "decline" ? "declined." : "no longer has access.";
      setNotice(`${r.name}: ${done}`);
      await load(search, filter);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work");
    } finally {
      setBusy(null);
    }
  }

  function ApprovalButtons({ r }: { r: AdminBillingRow }) {
    const loading = busy === r.organization_id;
    return (
      <div className="flex flex-wrap gap-2">
        {r.approval_status !== "approved" && (
          <Button loading={loading} onClick={() => decide(r, "approve")}>
            Approve
          </Button>
        )}
        {r.approval_status === "pending" && (
          <Button variant="secondary" disabled={loading} onClick={() => decide(r, "decline")}>
            Decline
          </Button>
        )}
        {r.approval_status === "approved" && (
          <Button variant="ghost" disabled={loading} onClick={() => decide(r, "remove")}>
            Remove access
          </Button>
        )}
      </div>
    );
  }

  async function act(r: AdminBillingRow, body: Record<string, unknown>, done: string) {
    setError(null);
    setNotice(null);
    setBusy(r.organization_id);
    try {
      const updated = await api<AdminBillingRow>(`/api/admin/billing/${r.organization_id}`, { method: "POST", body });
      setPage((p) => p && { ...p, items: p.items.map((x) => (x.organization_id === r.organization_id ? updated : x)) });
      setNotice(`${r.name}: ${done}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work");
    } finally {
      setBusy(null);
    }
  }

  function extend(r: AdminBillingRow) {
    const answer = window.prompt(`How many days to add to ${r.name}'s free trial? (1 to 365)`, "14");
    if (answer === null) return;
    const days = Number(answer);
    if (!Number.isInteger(days) || days < 1 || days > 365) {
      setError("Enter a whole number of days from 1 to 365.");
      return;
    }
    act(r, { action: "extend_trial", days }, `free trial extended by ${days} days.`);
  }

  function makeFree(r: AdminBillingRow) {
    const reason = window.prompt(`Why does ${r.name} get free access? (for your records)`, "");
    if (reason === null) return;
    act(r, { action: "make_free", reason }, "now has free access.");
  }

  function endFree(r: AdminBillingRow) {
    if (!window.confirm(`End ${r.name}'s free access? They get a fresh 14-day trial, then need to pay.`)) return;
    act(r, { action: "end_free" }, "free access ended; a 14-day trial started.");
  }

  function Actions({ r }: { r: AdminBillingRow }) {
    const loading = busy === r.organization_id;
    return (
      <div className="flex flex-wrap gap-2">
        {canExtend(r) && (
          <Button variant="secondary" loading={loading} onClick={() => extend(r)}>
            Extend trial
          </Button>
        )}
        {r.status === "free" ? (
          <Button variant="ghost" disabled={loading} onClick={() => endFree(r)}>
            End free access
          </Button>
        ) : (
          !["active", "past_due"].includes(r.status) && (
            <Button variant="ghost" disabled={loading} onClick={() => makeFree(r)}>
              Make free
            </Button>
          )
        )}
      </div>
    );
  }

  if (!page) return error ? <Alert tone="error">{error}</Alert> : <PageSpinner label="Loading customers" />;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Customers</h1>
        <p className="mt-1 text-sm text-muted">
          New sign-ups can use Marketing HQ only after you approve them. People an approved organisation invites get in
          without your approval.
          {page.billing_enabled ? " Plans and free trial end dates are shown too." : ""}
        </p>
        {!page.approval_required && (
          <p className="mt-2 text-sm text-amber-700">Approval is switched off on the server, so new sign-ups get in straight away.</p>
        )}
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          load(search, filter);
        }}
      >
        <label className="flex-1">
          <span className="sr-only">Search by name or owner email</span>
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by name or owner email"
            className="min-h-11 w-full rounded-lg border border-slate-300 px-3 text-sm"
          />
        </label>
        <Button type="submit" variant="secondary">
          Search
        </Button>
      </form>

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter customers">
        {FILTERS.map((f) => (
          <button
            key={f.key || "all"}
            role="tab"
            aria-selected={filter === f.key}
            onClick={() => {
              setFilter(f.key);
              load(search, f.key);
            }}
            className={`min-h-10 rounded-full border px-4 text-sm font-medium ${filter === f.key ? "border-brand-500 bg-brand-500 text-white" : "border-slate-300 bg-surface text-slate-700 hover:bg-slate-50"}`}
          >
            {f.label}
            {f.key === "pending" && page.waiting > 0 ? ` (${page.waiting})` : ""}
          </button>
        ))}
      </div>

      {/* Phones: one card per customer. */}
      <ul className="flex flex-col gap-3 md:hidden">
        {page.items.map((r) => {
          const d = describe(r);
          return (
            <li key={r.organization_id} className="rounded-xl border border-slate-200 bg-surface p-4" data-testid={`customer-${r.slug}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate font-semibold">{r.name}</p>
                  <p className="truncate text-xs text-muted">{r.owner_email ?? "No owner"}</p>
                </div>
                <Badge tone={APPROVAL[r.approval_status].tone}>{APPROVAL[r.approval_status].label}</Badge>
              </div>
              {page.billing_enabled && (
                <p className="mt-2 text-sm">
                  {d.label}: {d.until}
                </p>
              )}
              <p className="mt-1 text-xs text-muted">
                {r.active_members} {r.active_members === 1 ? "person" : "people"} · joined {formatDay(r.created_at)}
              </p>
              <div className="mt-3 flex flex-col gap-2">
                <ApprovalButtons r={r} />
                {page.billing_enabled && <Actions r={r} />}
              </div>
            </li>
          );
        })}
      </ul>

      {/* Larger screens: a table. */}
      <div className="hidden overflow-x-auto rounded-xl border border-slate-200 bg-surface md:block">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-muted">
            <tr>
              <th className="px-4 py-3">Customer</th>
              <th className="px-4 py-3">Access</th>
              {page.billing_enabled && <th className="px-4 py-3">Plan</th>}
              {page.billing_enabled && <th className="px-4 py-3">Free until / paid until</th>}
              <th className="px-4 py-3">People</th>
              <th className="px-4 py-3">Joined</th>
              <th className="px-4 py-3">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {page.items.map((r) => {
              const d = describe(r);
              return (
                <tr key={r.organization_id}>
                  <td className="px-4 py-3">
                    <p className="font-medium">{r.name}</p>
                    <p className="text-xs text-muted">{r.owner_email ?? "No owner"}</p>
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={APPROVAL[r.approval_status].tone}>{APPROVAL[r.approval_status].label}</Badge>
                  </td>
                  {page.billing_enabled && (
                    <td className="px-4 py-3">
                      <Badge tone={d.tone}>{d.label}</Badge>
                    </td>
                  )}
                  {page.billing_enabled && <td className="px-4 py-3">{d.until}</td>}
                  <td className="px-4 py-3">{r.active_members}</td>
                  <td className="px-4 py-3 text-muted">{formatDay(r.created_at)}</td>
                  <td className="px-4 py-3">
                    <div className="flex flex-col gap-2">
                      <ApprovalButtons r={r} />
                      {page.billing_enabled && <Actions r={r} />}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {page.items.length === 0 && (
        <p className="text-sm text-muted">{filter === "pending" && !search.trim() ? "Nobody is waiting for approval." : "No customers match."}</p>
      )}
    </div>
  );
}
