import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const api = vi.fn();
vi.mock("@/lib/api", () => ({
  api: (...args: unknown[]) => api(...args),
  ApiError: class ApiError extends Error {},
}));

import { LeadFinder, safeLinkedIn } from "@/components/crm/LeadFinder";

afterEach(() => {
  cleanup();
  api.mockReset();
});

const person = (index: number, name: string, extra = {}) => ({
  index,
  name,
  title: "Marketing Manager",
  company: "Chops & Co",
  location: "Lagos",
  linkedin_url: null,
  already_saved: false,
  lead_id: null,
  ...extra,
});

describe("safeLinkedIn", () => {
  it("only lets real LinkedIn addresses become links", () => {
    expect(safeLinkedIn("https://www.linkedin.com/in/ada")).toBe("https://www.linkedin.com/in/ada");
    expect(safeLinkedIn("javascript:alert(1)")).toBeNull();
    expect(safeLinkedIn("https://www.linkedin.com.evil.example/in/ada")).toBeNull();
    expect(safeLinkedIn(null)).toBeNull();
  });
});

describe("LeadFinder", () => {
  it("asks for a Monid key when none is connected", async () => {
    api.mockResolvedValueOnce({ connected: false, key_status: null, key_error: null, searches: [] });
    render(<LeadFinder onSaved={() => {}} />);
    const link = await screen.findByRole("link", { name: "Go to Integrations" });
    expect(link.getAttribute("href")).toBe("/integrations");
  });

  it("lets the owner tick people and saves only those", async () => {
    const search = {
      id: "s1",
      status: "succeeded",
      error: null,
      description: "marketing managers in Lagos",
      saved: false,
      created_at: "2026-12-15T12:00:00Z",
      people: [person(0, "Ada Obi"), person(1, "Known Person", { already_saved: true, lead_id: "l1" }), person(2, "Tunde Bello")],
    };
    api.mockImplementation(async (path: string, opts?: { method?: string; body?: unknown }) => {
      if (path === "/api/lead-finder")
        return { connected: true, key_status: "active", key_error: null, searches: [{ id: "s1", status: "succeeded", description: search.description, found: 3, saved: false, created_at: search.created_at }] };
      if (path === "/api/lead-finder/searches/s1") return search;
      if (path === "/api/lead-finder/searches/s1/save") return { created: 1, skipped: 0, sent: opts?.body };
      throw new Error(`unexpected ${path}`);
    });
    const onSaved = vi.fn();
    const user = userEvent.setup();
    render(<LeadFinder onSaved={onSaved} />);
    await user.click(await screen.findByRole("button", { name: /marketing managers in Lagos/ }));

    // People already saved cannot be ticked; the others start ticked.
    expect(await screen.findByRole("checkbox", { name: "Save Ada Obi" })).toBeTruthy();
    expect(screen.queryByRole("checkbox", { name: "Save Known Person" })).toBeNull();
    expect(screen.getByText("Already in your leads")).toBeTruthy();

    await user.click(screen.getByRole("checkbox", { name: "Save Tunde Bello" }));
    await user.click(screen.getByRole("button", { name: "Save 1 as lead" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    const saveCall = api.mock.calls.find(([p]) => p === "/api/lead-finder/searches/s1/save")!;
    expect(saveCall[1]).toEqual({ method: "POST", body: { picks: [0] } });
    expect(await screen.findByText(/no marketing consent/)).toBeTruthy();
  });
});
