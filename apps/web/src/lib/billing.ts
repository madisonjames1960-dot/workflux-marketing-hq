/** Billing types and plain-words helpers shared by the Billing page, the banner and the
 * platform admin's billing list. Amounts come from the server in kobo / cents. */

export type Access = {
  state: "full" | "read_only";
  status: "trialing" | "active" | "past_due" | "cancelled" | "free" | "expired";
  plan: string | null;
  plan_name: string;
  max_users: number | null;
  interval: "monthly" | "yearly";
  currency: "NGN" | "USD";
  trial_ends_at: string | null;
  current_period_end: string | null;
  grace_ends_at: string | null;
  days_left: number | null;
  cancel_at_period_end: boolean;
  free_reason: string;
};

export type Plan = {
  key: string;
  name: string;
  max_users: number | null;
  prices: Record<"NGN" | "USD", Record<"monthly" | "yearly", number>>;
};

export type Overview = {
  access: Access;
  active_members: number;
  can_manage: boolean;
  payments_ready: boolean;
  currencies: ("NGN" | "USD")[];
  plans: Plan[];
  has_saved_card: boolean;
  /** False while billing is switched off. */
  billing_enabled?: boolean;
};

export type PaymentRow = {
  reference: string;
  plan: string;
  interval: string;
  currency: "NGN" | "USD";
  amount: number;
  status: string;
  paid_at: string | null;
  created_at: string;
};

export type AdminBillingRow = Access & {
  organization_id: string;
  name: string;
  slug: string;
  kind: string;
  organization_status: string;
  created_at: string;
  owner_name: string | null;
  owner_email: string | null;
  active_members: number;
  approval_status: "pending" | "approved" | "declined" | "removed";
  approval_decided_at: string | null;
};

export function formatMoney(amount: number, currency: "NGN" | "USD"): string {
  const symbol = currency === "NGN" ? "₦" : "$";
  return `${symbol}${Math.round(amount / 100).toLocaleString("en-US")}`;
}

export function formatDay(value: string | null): string {
  if (!value) return "";
  return new Date(value).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

function daysWord(n: number | null): string {
  if (n === null) return "";
  return n === 1 ? "1 day" : `${n} days`;
}

/** One plain sentence about where the account stands. */
export function describeAccess(a: Access): string {
  switch (a.status) {
    case "free":
      return a.free_reason ? `Free access (${a.free_reason}).` : "Free access.";
    case "trialing":
      return `Free trial: ${daysWord(a.days_left)} left, until ${formatDay(a.trial_ends_at)}.`;
    case "active":
      return a.cancel_at_period_end
        ? `${a.plan_name} plan, ends on ${formatDay(a.current_period_end)}.`
        : `${a.plan_name} plan, renews on ${formatDay(a.current_period_end)}.`;
    case "cancelled":
      return `${a.plan_name} plan cancelled. You can keep using it until ${formatDay(a.current_period_end)}.`;
    case "past_due":
      return `The last payment did not go through. Everything keeps working until ${formatDay(a.grace_ends_at)}.`;
    case "expired":
      if (a.trial_ends_at && !a.current_period_end) return `The free trial ended on ${formatDay(a.trial_ends_at)}.`;
      return "The plan has ended.";
  }
}

/** Whether the banner at the top of every page should show, and how loudly. */
export function bannerFor(a: Access): { tone: "warning" | "error"; text: string } | null {
  if (a.state === "read_only") {
    return { tone: "error", text: "This account is view-only because the plan is not active. Choose a plan to unlock it." };
  }
  if (a.status === "past_due") return { tone: "warning", text: describeAccess(a) };
  if (a.status === "trialing" && a.days_left !== null && a.days_left <= 3) {
    return { tone: "warning", text: `Your free trial ends in ${daysWord(a.days_left)}. Choose a plan to keep going.` };
  }
  return null;
}
