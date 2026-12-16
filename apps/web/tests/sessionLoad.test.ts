import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import { loadSessionWithRetry } from "@/lib/sessionLoad";

const noWait = () => Promise.resolve();

describe("loadSessionWithRetry()", () => {
  it("returns the session when the server answers", async () => {
    const get = vi.fn().mockResolvedValue({ user: "ada" });
    await expect(loadSessionWithRetry(get, [1, 1], noWait)).resolves.toEqual({ user: "ada" });
    expect(get).toHaveBeenCalledTimes(1);
  });

  it("treats 401 as signed out, without trying again", async () => {
    const get = vi.fn().mockRejectedValue(new ApiError(401, "Please sign in"));
    await expect(loadSessionWithRetry(get, [1, 1], noWait)).resolves.toBeNull();
    expect(get).toHaveBeenCalledTimes(1);
  });

  it("tries again after a network blip or a server error, then succeeds", async () => {
    const get = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(0, "Cannot reach the server"))
      .mockRejectedValueOnce(new ApiError(502, "Bad gateway"))
      .mockResolvedValue({ user: "ada" });
    const wait = vi.fn((_ms: number) => Promise.resolve());
    await expect(loadSessionWithRetry(get, [10, 20, 30], wait)).resolves.toEqual({ user: "ada" });
    expect(get).toHaveBeenCalledTimes(3);
    expect(wait.mock.calls.map((c) => c[0])).toEqual([10, 20]);
  });

  it("gives up after the last try with the error, never as signed out", async () => {
    const get = vi.fn().mockRejectedValue(new ApiError(504, "Timeout"));
    await expect(loadSessionWithRetry(get, [1, 1], noWait)).rejects.toMatchObject({ status: 504 });
    expect(get).toHaveBeenCalledTimes(3);
  });

  it("does not repeat other refusals", async () => {
    const get = vi.fn().mockRejectedValue(new ApiError(403, "Forbidden"));
    await expect(loadSessionWithRetry(get, [1, 1], noWait)).rejects.toMatchObject({ status: 403 });
    expect(get).toHaveBeenCalledTimes(1);
  });
});
