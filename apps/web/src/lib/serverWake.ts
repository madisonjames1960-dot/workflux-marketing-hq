/**
 * The free backend sleeps when nobody uses it and takes up to a minute to wake.
 *
 * Pages no longer wait for it: they show at once, and this module wakes the backend in
 * the background. Calls to the backend (api(), upload(), the public form) wait here until
 * it answers /api/health, so they never hit a sleeping server through the proxy.
 *
 * The host puts the server to sleep after about 15 minutes with no visits. So if the
 * server answered in this tab within the last few minutes, it is still awake, and we skip
 * the extra health check on the next page load (one less round trip before real data).
 */

type Listener = (awake: boolean) => void;

const CHECK_TIMEOUT_MS = 20_000;
const RETRY_GAP_MS = 3_000;

// Well under the host's 15 idle minutes, so a server marked awake really is awake.
const RECENT_MS = 5 * 60_000;
const RECENT_KEY = "wmhq_server_awake_at";
const NOTE_GAP_MS = 30_000;

let awake = false;
let lastNoted = 0;
let started = false;
let startedAt = 0;
let resolveReady: () => void = () => undefined;
let ready: Promise<void> = new Promise((r) => (resolveReady = r));
const listeners = new Set<Listener>();

async function healthy(): Promise<boolean> {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), CHECK_TIMEOUT_MS);
  try {
    const r = await fetch("/api/health", { cache: "no-store", signal: ctrl.signal });
    if (!r.ok) return false;
    const body = (await r.json().catch(() => null)) as { status?: string } | null;
    return body?.status === "ok";
  } catch {
    return false;
  } finally {
    clearTimeout(t);
  }
}

function markAwake() {
  awake = true;
  resolveReady();
  listeners.forEach((fn) => fn(true));
}

function answeredRecently(): boolean {
  try {
    const at = Number(sessionStorage.getItem(RECENT_KEY));
    return at > 0 && Date.now() - at < RECENT_MS;
  } catch {
    return false;
  }
}

/** The server just answered a real request: remember it (at most every 30 seconds). */
export function noteServerAnswered(): void {
  const now = Date.now();
  if (now - lastNoted < NOTE_GAP_MS) return;
  lastNoted = now;
  try {
    sessionStorage.setItem(RECENT_KEY, String(now));
  } catch {
    /* storage blocked: we just keep doing the health check */
  }
}

/** A request met the host's "waking up" page: go back to waiting for the server. */
export function markAsleep(): void {
  if (!awake) return;
  awake = false;
  started = false;
  startedAt = 0;
  lastNoted = 0;
  try {
    sessionStorage.removeItem(RECENT_KEY);
  } catch {
    /* ignore */
  }
  ready = new Promise((r) => (resolveReady = r));
  listeners.forEach((fn) => fn(false));
}

/** Start waking the backend. Safe to call many times; only one check loop runs. */
export function startWaking(): void {
  if (started || awake) return;
  if (answeredRecently()) {
    markAwake();
    return;
  }
  started = true;
  startedAt = Date.now();
  void (async () => {
    while (!awake) {
      if (await healthy()) {
        noteServerAnswered();
        markAwake();
        return;
      }
      await new Promise((r) => setTimeout(r, RETRY_GAP_MS));
    }
  })();
}

/** Resolves once the backend has answered. Starts waking it if nothing has yet. */
export function whenAwake(): Promise<void> {
  if (awake) return Promise.resolve();
  startWaking();
  return ready;
}

export function isAwake(): boolean {
  return awake;
}

/** Milliseconds since waking started (0 if it has not started). */
export function wakingFor(): number {
  return started ? Date.now() - startedAt : 0;
}

export function onWakeChange(fn: Listener): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Tests only: pretend the backend is already awake, or reset to asleep. */
export function __setAwakeForTests(value: boolean): void {
  if (value) {
    markAwake();
    return;
  }
  awake = false;
  started = false;
  startedAt = 0;
  lastNoted = 0;
  try {
    sessionStorage.removeItem(RECENT_KEY);
  } catch {
    /* ignore */
  }
  ready = new Promise((r) => (resolveReady = r));
}
