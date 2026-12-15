import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { ApiError, api, setCsrfToken } from "@/lib/api";
import { __setAwakeForTests } from "@/lib/serverWake";

// These tests are about the request itself; the server counts as awake.
beforeAll(() => __setAwakeForTests(true));

function mockFetch(status: number, body: unknown, headers: Record<string, string> = {}) {
  const fn = vi.fn().mockResolvedValue(
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json", ...headers },
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

describe("api()", () => {
  it("sends the CSRF token on changes but not on reads", async () => {
    setCsrfToken("tok-123");
    const f = mockFetch(200, { ok: true });
    await api("/api/x");
    expect(f.mock.calls[0][1].headers["X-CSRF-Token"]).toBeUndefined();
    await api("/api/x", { method: "POST", body: {} });
    expect(f.mock.calls[1][1].headers["X-CSRF-Token"]).toBe("tok-123");
  });

  it("remembers the CSRF token from a session response", async () => {
    mockFetch(200, { csrf_token: "new-token", user: {} });
    await api("/api/auth/login", { method: "POST", body: {} });
    const f = mockFetch(200, {});
    await api("/api/x", { method: "DELETE" });
    expect(f.mock.calls[0][1].headers["X-CSRF-Token"]).toBe("new-token");
  });

  it("shows the server's plain message", async () => {
    mockFetch(401, { detail: "Email or password is incorrect" });
    await expect(api("/api/auth/login", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 401,
      message: "Email or password is incorrect",
    });
  });

  it("turns validation errors into a readable line", async () => {
    mockFetch(422, { detail: [{ loc: ["body", "email"], msg: "value is not a valid email address" }] });
    await expect(api("/api/auth/register", { method: "POST", body: {} })).rejects.toThrow(
      "Email: value is not a valid email address",
    );
  });

  it("explains rate limits in minutes", async () => {
    mockFetch(429, { detail: "Too many" }, { "Retry-After": "300" });
    await expect(api("/api/auth/login", { method: "POST", body: {} })).rejects.toThrow("wait 5 minute(s)");
  });

  it("gives a friendly message when the server cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = (await api("/api/x").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
  });

  it("hides server error details", async () => {
    mockFetch(500, { trace: "secret internals" });
    await expect(api("/api/x")).rejects.toThrow("Something went wrong on our side");
  });
});
