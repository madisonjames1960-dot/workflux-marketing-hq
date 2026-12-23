"use client";

import { useCallback, useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import {
  type Access,
  type Overview,
  type PaymentRow,
  describeAccess,
  formatDay,
  formatMoney,
} from "@/lib/billing";

type Interval = "monthly" | "yearly";
type Currency = "NGN" | "USD";

function Toggle<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-slate-300 bg-surface p-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`min-h-9 rounded-md px-3 text-sm font-medium ${value === o.value ? "bg-brand-500 text-white" : "text-slate-700 hover:bg-slate-100"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function statusBadge(a: Access) {
  if (a.state === "read_only") return <Badge tone="red">View-only</Badge>;
  if (a.status === "past_due") return <Badge tone="amber">Payment failed</Badge>;
  if (a.status === "trialing") return <Badge tone="brand">Free trial</Badge>;
  if (a.status === "free") return <Badge tone="green">Free</Badge>;
  if (a.status === "cancelled" || a.cancel_at_period_end) return <Badge tone="amber">Ends soon</Badge>;
  return <Badge tone="green">Active</Badge>;
}

export default function BillingPage() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [payments, setPayments] = useState<PaymentRow[]>([]);
  const [interval, setPeriod] = useState<Interval>("monthly");
  const [currency, setCurrency] = useState<Currency>("NGN");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const o = await api<Overview>("/api/billing/overview");
      setOverview(o);
      if (o.can_manage) setPayments(await api<PaymentRow[]>("/api/billing/payments"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load billing");
    }
  }, []);

  useEffect(() => {
    // Coming back from Paystack: it adds ?reference=... to our address. Check it first.
    const params = new URLSearchParams(window.location.search);
    const reference = params.get("reference") || params.get("trxref");
    if (!reference) {
      load();
      return;
    }
    window.history.replaceState(null, "", "/billing");
    setBusy("confirm");
    api<{ status: string }>("/api/billing/confirm", { method: "POST", body: { reference } })
      .then((r) => {
        if (r.status === "success") setNotice("Thank you. Your payment went through and your plan is active.");
        else if (r.status === "pending" || r.status === "ongoing")
          setNotice("Paystack is still processing your payment. This page will show it once it is done.");
        else setError("The payment did not go through. You have not been charged. You can try again.");
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not check the payment"))
      .finally(() => {
        setBusy(null);
        load();
      });
  }, [load]);

  async function pay(plan: string) {
    setError(null);
    setNotice(null);
    setBusy(plan);
    try {
      const r = await api<{ authorization_url: string }>("/api/billing/checkout", {
        method: "POST",
        body: { plan, interval, currency },
      });
      window.location.assign(r.authorization_url); // Paystack's own payment page
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the payment");
      setBusy(null);
    }
  }

  async function cancel() {
    if (!window.confirm("Cancel your plan? You keep full access until the end of the period you paid for.")) return;
    setError(null);
    setBusy("cancel");
    try {
      await api("/api/billing/cancel", { method: "POST" });
      setNotice("Your plan is cancelled. Your card will not be charged again.");
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not cancel");
    } finally {
      setBusy(null);
    }
  }

  async function updateCard() {
    setError(null);
    setBusy("card");
    try {
      const r = await api<{ link: string }>("/api/billing/card-link", { method: "POST" });
      window.location.assign(r.link);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not open the card page");
      setBusy(null);
    }
  }

  if (!overview) {
    return error ? <Alert tone="error">{error}</Alert> : <PageSpinner label={busy === "confirm" ? "Checking your payment" : "Loading billing"} />;
  }
  if (overview.billing_enabled === false) {
    return (
      <div className="flex flex-col gap-3">
        <h1 className="text-2xl font-semibold">Billing</h1>
        <p className="text-sm text-muted">There is nothing to pay. Your organisation has full access to Marketing HQ.</p>
      </div>
    );
  }
  const a = overview.access;
  const paidPlan = a.status === "active" || a.status === "past_due";
  const isCurrent = (plan: string) =>
    paidPlan && !a.cancel_at_period_end && a.plan === plan && a.interval === interval && a.currency === currency;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Billing</h1>
        <p className="mt-1 text-sm text-muted">Your plan and payments. Payments are handled securely by Paystack.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}

      <Card title="Your plan">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-lg font-semibold">{a.plan_name}</p>
              {statusBadge(a)}
            </div>
            <p className="mt-1 text-sm text-slate-700">{describeAccess(a)}</p>
            <p className="mt-1 text-sm text-muted">
              {overview.active_members} {overview.active_members === 1 ? "person" : "people"} on the team
              {a.max_users !== null ? `, up to ${a.max_users} on this plan` : ""}.
            </p>
            {a.state === "read_only" && (
              <p className="mt-2 text-sm text-red-800">
                Everything is kept safe. You can look around, but nothing new can be created or sent until you choose a plan.
              </p>
            )}
          </div>
          {overview.can_manage && (paidPlan || overview.has_saved_card) && (
            <div className="flex flex-wrap gap-2">
              {overview.has_saved_card && (
                <Button variant="secondary" loading={busy === "card"} onClick={updateCard}>
                  Update card
                </Button>
              )}
              {paidPlan && !a.cancel_at_period_end && (
                <Button variant="ghost" loading={busy === "cancel"} onClick={cancel}>
                  Cancel plan
                </Button>
              )}
            </div>
          )}
        </div>
      </Card>

      {a.status !== "free" && (
        <Card
          title="Plans"
          description="Pay monthly, or yearly and get one month free. Your card is charged automatically each period until you cancel."
          actions={
            <div className="flex flex-wrap gap-2">
              <Toggle
                label="Billing period"
                value={interval}
                onChange={setPeriod}
                options={[
                  { value: "monthly", label: "Monthly" },
                  { value: "yearly", label: "Yearly" },
                ]}
              />
              {overview.currencies.length > 1 && (
                <Toggle
                  label="Currency"
                  value={currency}
                  onChange={setCurrency}
                  options={overview.currencies.map((c) => ({ value: c, label: c === "NGN" ? "₦ Naira" : "$ Dollars" }))}
                />
              )}
            </div>
          }
        >
          {!overview.can_manage && (
            <div className="mb-4">
              <Alert tone="info">Only the owner of this account can choose or change the plan.</Alert>
            </div>
          )}
          {overview.can_manage && !overview.payments_ready && (
            <div className="mb-4">
              <Alert tone="warning">Online payment is not set up yet. Please try again later.</Alert>
            </div>
          )}
          <ul className="grid gap-4 md:grid-cols-3">
            {overview.plans.map((p) => {
              const tooSmall = p.max_users !== null && overview.active_members > p.max_users;
              return (
                <li key={p.key} className="flex flex-col rounded-xl border border-slate-200 p-4" data-testid={`plan-${p.key}`}>
                  <p className="font-semibold">{p.name}</p>
                  <p className="mt-2 text-2xl font-semibold">
                    {formatMoney(p.prices[currency][interval], currency)}
                    <span className="text-sm font-normal text-muted"> / {interval === "yearly" ? "year" : "month"}</span>
                  </p>
                  <p className="mt-1 text-sm text-muted">{p.max_users === null ? "Unlimited people" : `Up to ${p.max_users} people`}</p>
                  <div className="mt-4 flex-1" />
                  {isCurrent(p.key) ? (
                    <Badge tone="green">Your current plan</Badge>
                  ) : (
                    <Button
                      full
                      loading={busy === p.key}
                      disabled={!overview.can_manage || !overview.payments_ready || tooSmall || busy !== null}
                      onClick={() => pay(p.key)}
                    >
                      {paidPlan ? `Switch to ${p.name}` : `Choose ${p.name}`}
                    </Button>
                  )}
                  {tooSmall && (
                    <p className="mt-2 text-xs text-muted">Your team has {overview.active_members} people, more than this plan allows.</p>
                  )}
                </li>
              );
            })}
          </ul>
          {paidPlan && (
            <p className="mt-4 text-xs text-muted">
              Switching starts the new plan today at its full price. Your old plan stops, so you are never charged twice.
            </p>
          )}
        </Card>
      )}

      {overview.can_manage && payments.length > 0 && (
        <Card title="Payments">
          <ul className="divide-y divide-slate-100">
            {payments.map((p) => (
              <li key={p.reference} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
                <div>
                  <p className="font-medium capitalize">
                    {p.plan} · {p.interval}
                  </p>
                  <p className="text-xs text-muted">
                    {formatDay(p.paid_at ?? p.created_at)} · {p.reference}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-semibold">{formatMoney(p.amount, p.currency)}</span>
                  {p.status === "success" ? <Badge tone="green">Paid</Badge> : <Badge tone="red">Failed</Badge>}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
