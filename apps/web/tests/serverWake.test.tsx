import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LoadingOrWaking, ServerWakeBanner } from "@/components/ServerWake";
import { api } from "@/lib/api";
import { __setAwakeForTests, isAwake, whenAwake } from "@/lib/serverWake";

const healthOk = () => new Response(JSON.stringify({ status: "ok" }), { status: 200 });
const hostPage = () => new Response("<html>host loading page</html>", { status: 503 });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  __setAwakeForTests(false);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("server wake-up", () => {
  it("api() waits for the server to wake, then sends the real request once", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(hostPage()) // asleep: the host's loading page
      .mockResolvedValueOnce(healthOk()) // awake
      .mockResolvedValueOnce(new Response(JSON.stringify({ hello: 1 }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = api<{ hello: number }>("/api/x");
    await vi.advanceTimersByTimeAsync(3_100);
    await expect(result).resolves.toEqual({ hello: 1 });

    const paths = fetchMock.mock.calls.map(([p]) => p);
    expect(paths).toEqual(["/api/health", "/api/health", "/api/x"]);
    expect(isAwake()).toBe(true);
  });

  it("many callers share one check loop", async () => {
    const fetchMock = vi.fn().mockResolvedValue(healthOk());
    vi.stubGlobal("fetch", fetchMock);
    await Promise.all([whenAwake(), whenAwake(), whenAwake()]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("a quick server shows no banner", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(healthOk()));
    render(<ServerWakeBanner />);
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.queryByText(/Connecting to the server/)).toBeNull();
  });

  it("a sleeping server shows the small banner, which goes when it wakes", async () => {
    let up = false;
    vi.stubGlobal("fetch", vi.fn(async () => (up ? healthOk() : hostPage())));
    render(<ServerWakeBanner />);
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByText(/Connecting to the server/)).toBeTruthy();
    expect(screen.queryByText(/host loading page/)).toBeNull();
    up = true;
    await act(() => vi.advanceTimersByTimeAsync(3_500));
    expect(screen.queryByText(/Connecting to the server/)).toBeNull();
  });

  it("signed-in pages show the full waking screen, and the banner hides behind it", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => hostPage()));
    render(
      <>
        <LoadingOrWaking />
        <ServerWakeBanner />
      </>,
    );
    expect(screen.getByRole("status").textContent).toContain("Loading");
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByRole("heading", { name: "Waking up your marketing team…" })).toBeTruthy();
    expect(screen.queryByText(/Connecting to the server/)).toBeNull();
  });
});
