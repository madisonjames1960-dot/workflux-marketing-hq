import { describe, expect, it } from "vitest";

import { type Access, bannerFor, describeAccess, formatMoney } from "@/lib/billing";

function access(over: Partial<Access> = {}): Access {
  return {
    state: "full",
    status: "trialing",
    plan: null,
    plan_name: "Free trial",
    max_users: null,
    interval: "monthly",
    currency: "NGN",
    trial_ends_at: "2026-12-30T12:00:00Z",
    current_period_end: null,
    grace_ends_at: null,
    days_left: 10,
    cancel_at_period_end: false,
    free_reason: "",
    ...over,
  };
}

describe("billing helpers", () => {
  it("shows prices in naira and dollars from kobo and cents", () => {
    expect(formatMoney(1_500_000, "NGN")).toBe("₦15,000");
    expect(formatMoney(16_500, "USD")).toBe("$165");
  });

  it("says plainly where the account stands", () => {
    expect(describeAccess(access())).toContain("10 days left");
    expect(describeAccess(access({ days_left: 1 }))).toContain("1 day left");
    expect(describeAccess(access({ status: "free", free_reason: "Partner" }))).toBe("Free access (Partner).");
    expect(
      describeAccess(access({ status: "active", plan_name: "Growth", current_period_end: "2027-01-16T12:00:00Z" })),
    ).toContain("Growth plan, renews on");
  });

  it("only shows the banner when it matters", () => {
    expect(bannerFor(access())).toBeNull();
    expect(bannerFor(access({ days_left: 3 }))?.tone).toBe("warning");
    expect(bannerFor(access({ status: "past_due", grace_ends_at: "2026-12-19T12:00:00Z" }))?.tone).toBe("warning");
    expect(bannerFor(access({ state: "read_only", status: "expired" }))?.tone).toBe("error");
    expect(bannerFor(access({ status: "active", days_left: null }))).toBeNull();
  });
});
