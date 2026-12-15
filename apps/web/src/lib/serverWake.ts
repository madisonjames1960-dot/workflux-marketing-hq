/**
 * The free backend sleeps when nobody uses it and takes up to a minute to wake.
 *
 * Pages no longer wait for it: they show at once, and this module wakes the backend in
 * the background. Calls to the backend (api(), upload(), the public form) wait here until
 * it answers /api/health, so they never hit a sleeping server through the proxy.
 */

type Listener = (awake: boolean) => void;

const CHECK_TIMEOUT_MS = 20_000;
const RETRY_GAP_MS = 3_000;

let awake = false;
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

/** Start waking the backend. Safe to call many times; only one check loop runs. */
export function startWaking(): void {
  if (started || awake) return;
  started = true;
  startedAt = Date.now();
  void (async () => {
    while (!awake) {
      if (await healthy()) {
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
  ready = new Promise((r) => (resolveReady = r));
}
