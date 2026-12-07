"use client";

import { useEffect, useState } from "react";

import { Logo } from "@/components/ui/Logo";

/** How long a healthy server may take before we show the wake-up screen. */
const QUICK_MS = 1500;

async function awake(timeoutMs: number): Promise<boolean> {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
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

/**
 * The free server sleeps when nobody uses it. Instead of a host's loading page, show our
 * own calm screen while it wakes, then load the app. A healthy server shows nothing.
 */
export function WakeGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<"checking" | "waking" | "ready">("checking");
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    let stop = false;
    const slow = setTimeout(() => !stop && setState((s) => (s === "checking" ? "waking" : s)), QUICK_MS);
    const started = Date.now();
    const tick = setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 1000);
    (async () => {
      while (!stop) {
        if (await awake(20_000)) {
          if (!stop) setState("ready");
          break;
        }
        await new Promise((r) => setTimeout(r, 3000));
      }
    })();
    return () => {
      stop = true;
      clearTimeout(slow);
      clearInterval(tick);
    };
  }, []);

  if (state === "ready") return <>{children}</>;
  if (state === "checking") return <div className="min-h-screen" aria-busy="true" />;
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 px-6 text-center" aria-live="polite">
      <Logo />
      <div className="h-10 w-10 animate-spin rounded-full border-4 border-brand-100 border-t-brand-500" aria-hidden />
      <div>
        <h1 className="text-lg font-semibold">Waking up your marketing team…</h1>
        <p className="mt-1 text-sm text-muted">The server rests when nobody is using it. This usually takes under a minute.</p>
        {seconds > 90 && <p className="mt-3 text-sm text-amber-800">Taking longer than usual. Still trying — check your connection.</p>}
      </div>
    </main>
  );
}
