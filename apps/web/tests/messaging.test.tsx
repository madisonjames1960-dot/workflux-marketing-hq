import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const api = vi.fn();
vi.mock("@/lib/api", () => ({
  api: (...args: unknown[]) => api(...args),
  ApiError: class ApiError extends Error {},
}));

import { ReachPanel } from "@/components/messaging/Audiences";
import { describeFilters } from "@/lib/messagingTypes";

afterEach(() => {
  cleanup();
  api.mockReset();
});

const reach = (eligible: number, extra = {}) => ({
  matched: eligible,
  eligible,
  no_consent: 0,
  no_address: 0,
  do_not_contact: 0,
  duplicates: 0,
  sample: [],
  ...extra,
});

describe("describeFilters", () => {
  it("says 'everyone' when nothing is chosen, and lists choices otherwise", () => {
    const id = (s: string) => s.toUpperCase();
    expect(describeFilters({ stages: [], tags: [], sources: [] }, id, id)).toBe("Everyone in your leads");
    expect(describeFilters({ stages: ["won"], tags: ["VIP", "Lagos"], sources: [] }, id, id)).toBe("Stage: WON · Tags: VIP, Lagos");
  });
});

describe("ReachPanel", () => {
  it("shows who gets the message and who is left out, and why", async () => {
    api.mockResolvedValue({
      email: reach(2, { matched: 5, no_consent: 1, do_not_contact: 1, duplicates: 1, sample: [{ name: "Ada", address: "ada@x.ng" }] }),
      sms: reach(0, { matched: 5, no_address: 5 }),
    });
    render(<ReachPanel filters={{ stages: [], tags: ["VIP"], sources: [] }} />);
    await waitFor(() => expect(screen.getByTestId("reach-email").textContent).toContain("2 will receive it"));
    const email = screen.getByTestId("reach-email").textContent!;
    expect(email).toContain("1 have not agreed to messages");
    expect(email).toContain("1 on your do-not-contact list");
    expect(email).toContain("1 share an address");
    expect(email).toContain("For example: Ada");
    expect(screen.getByTestId("reach-sms").textContent).toContain("5 have no phone number");
    expect(api).toHaveBeenCalledWith("/api/messaging/audiences/preview", {
      method: "POST",
      body: { stages: [], tags: ["VIP"], sources: [] },
    });
  });
});
