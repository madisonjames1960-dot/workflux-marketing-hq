import { act, cleanup, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ServerStatus } from "@/components/ServerStatus";
import { ServerWakeBanner } from "@/components/ServerWake";
import { api } from "@/lib/api";
import { __setAwakeForTests, isAwake, whenAwake } from "@/lib/serverWake";
import { clearApiCache, setApiCacheScope, useApi } from "@/lib/useApi";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const healthOk = () => json({ status: "ok" });
const hostPage = () => new Response("<html>host loading page</html>", { status: 503, headers: { "Content-Type": "text/html" } });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  __setAwakeForTests(false);
  clearApiCache();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("skipping the extra health check", () => {
  it("after the server answered in this tab, the next page load goes straight to the data", async () => {
    sessionStorage.setItem("wmhq_server_awake_at", String(Date.now() - 60_000));
    const fetchMock = vi.fn().mockResolvedValue(json({ hello: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api("/api/x")).resolves.toEqual({ hello: 1 });
    expect(fetchMock.mock.calls.map(([p]) => p)).toEqual(["/api/x"]);
  });

  it("an old mark (server may be asleep again) still checks health first", async () => {
    sessionStorage.setItem("wmhq_server_awake_at", String(Date.now() - 20 * 60_000));
    const fetchMock = vi.fn().mockResolvedValueOnce(healthOk()).mockResolvedValueOnce(json({ hello: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    await api("/api/x");
    expect(fetchMock.mock.calls.map(([p]) => p)).toEqual(["/api/health", "/api/x"]);
  });

  it("a read that meets the host's waking page waits for the server and tries once more", async () => {
    sessionStorage.setItem("wmhq_server_awake_at", String(Date.now()));
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(hostPage()) // the server fell asleep after all
      .mockResolvedValueOnce(healthOk())
      .mockResolvedValueOnce(json({ hello: 2 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api("/api/x")).resolves.toEqual({ hello: 2 });
    expect(fetchMock.mock.calls.map(([p]) => p)).toEqual(["/api/x", "/api/health", "/api/x"]);
  });

  it("a change (POST) that meets the waking page is not sent twice", async () => {
    sessionStorage.setItem("wmhq_server_awake_at", String(Date.now()));
    const fetchMock = vi.fn().mockResolvedValueOnce(hostPage()).mockResolvedValue(healthOk());
    vi.stubGlobal("fetch", fetchMock);
    await expect(api("/api/x", { method: "POST", body: {} })).rejects.toThrow(/waking up/);
    await whenAwake();
    expect(fetchMock.mock.calls.filter(([p]) => p === "/api/x")).toHaveLength(1);
  });
});

describe("pages remember what they loaded", () => {
  it("shows the remembered data at once, then refreshes it quietly", async () => {
    __setAwakeForTests(true);
    let n = 0;
    vi.stubGlobal("fetch", vi.fn(async () => json({ n: ++n })));
    setApiCacheScope("user-1:org-1");

    const first = renderHook(() => useApi<{ n: number }>("/api/thing"));
    expect(first.result.current.loading).toBe(true);
    await waitFor(() => expect(first.result.current.data).toEqual({ n: 1 }));
    first.unmount();

    const second = renderHook(() => useApi<{ n: number }>("/api/thing"));
    expect(second.result.current.data).toEqual({ n: 1 }); // no spinner
    expect(second.result.current.loading).toBe(false);
    await waitFor(() => expect(second.result.current.data).toEqual({ n: 2 }));
  });

  it("another user or organisation never sees the remembered data", async () => {
    __setAwakeForTests(true);
    vi.stubGlobal("fetch", vi.fn(async () => json({ who: "a" })));
    setApiCacheScope("user-a:org-1");
    const a = renderHook(() => useApi<{ who: string }>("/api/me-thing"));
    await waitFor(() => expect(a.result.current.data).toEqual({ who: "a" }));
    a.unmount();

    setApiCacheScope("user-b:org-2");
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined))); // still loading
    const b = renderHook(() => useApi<{ who: string }>("/api/me-thing"));
    expect(b.result.current.data).toBeNull();
    expect(b.result.current.loading).toBe(true);
  });

  it("a failed refresh keeps the remembered data and shows no error", async () => {
    __setAwakeForTests(true);
    vi.stubGlobal("fetch", vi.fn(async () => json({ ok: 1 })));
    setApiCacheScope("u:o");
    const a = renderHook(() => useApi<{ ok: number }>("/api/list"));
    await waitFor(() => expect(a.result.current.data).toEqual({ ok: 1 }));
    a.unmount();

    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "boom" }, 500)));
    const b = renderHook(() => useApi<{ ok: number }>("/api/list"));
    await act(() => vi.advanceTimersByTimeAsync(10));
    expect(b.result.current.data).toEqual({ ok: 1 });
    expect(b.result.current.error).toBeNull();
  });
});

describe("the server status light", () => {
  it("goes from waking to ready, and hides the corner banner", async () => {
    let up = false;
    vi.stubGlobal("fetch", vi.fn(async () => (up ? healthOk() : hostPage())));
    render(
      <>
        <ServerStatus />
        <ServerWakeBanner />
      </>,
    );
    await act(() => vi.advanceTimersByTimeAsync(2_500));
    expect(screen.getByRole("status").textContent).toMatch(/Waking up the server… \d+s/);
    expect(screen.queryByText(/Connecting to the server/)).toBeNull();
    up = true;
    await act(() => vi.advanceTimersByTimeAsync(3_500));
    expect(isAwake()).toBe(true);
    expect(screen.getByRole("status").textContent).toBe("Server ready");
  });

  it("says plainly when it takes longer than usual", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => hostPage()));
    render(<ServerStatus />);
    await act(() => vi.advanceTimersByTimeAsync(125_000));
    expect(screen.getByRole("status").textContent).toMatch(/Taking longer than usual/);
  });
});
