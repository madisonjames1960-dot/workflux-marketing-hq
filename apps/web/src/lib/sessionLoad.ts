import { ApiError } from "./api";

/** Waits between tries when the server can't be reached (about 10 seconds in all). */
export const RETRY_DELAYS_MS = [1000, 3000, 6000];

/**
 * Ask the server who is signed in. Only a 401 means "signed out" (returns null).
 * Anything else (no connection, a timeout, a 5xx while the server wakes) is tried again,
 * so a short network blip never sends a signed-in person to the sign-in page.
 * After the last try the error is thrown.
 */
export async function loadSessionWithRetry<T>(
  get: () => Promise<T>,
  delays: number[] = RETRY_DELAYS_MS,
  wait: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
): Promise<T | null> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await get();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return null;
      // Other 4xx answers are real answers, not blips: don't repeat them.
      const retryable = !(e instanceof ApiError) || e.status === 0 || e.status === 408 || e.status === 429 || e.status >= 500;
      if (!retryable || attempt >= delays.length) throw e;
      await wait(delays[attempt]);
    }
  }
}
