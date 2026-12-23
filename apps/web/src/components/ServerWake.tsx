"use client";

import { useEffect, useState } from "react";

import { Logo } from "@/components/ui/Logo";
import { PageSpinner } from "@/components/ui/Spinner";
import { isAwake, onWakeChange, startWaking, wakingFor } from "@/lib/serverWake";

/** A healthy server answers well within this; only after it do we tell the user. */
const QUICK_MS = 1500;

// While a full waking screen is on the page, the small banner stays hidden (one message).
let fullScreens = 0;
const screenListeners = new Set<() => void>();
function setFullScreen(delta: number) {
  fullScreens += delta;
  screenListeners.forEach((fn) => fn());
}

/** Hide the small corner banner while this component is on the page (it shows its own status). */
export function useHideWakeBanner(): void {
  useEffect(() => {
    setFullScreen(1);
    return () => setFullScreen(-1);
  }, []);
}

/** true once the server has been asleep for longer than a normal answer takes. */
export function useSlowWake(): { slow: boolean; seconds: number; awake: boolean } {
  const [awake, setAwake] = useState(isAwake);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    startWaking();
    if (isAwake()) {
      setAwake(true);
      return;
    }
    const off = onWakeChange(setAwake);
    const tick = setInterval(() => setElapsed(wakingFor()), 500);
    return () => {
      off();
      clearInterval(tick);
    };
  }, []);

  return { slow: !awake && elapsed >= QUICK_MS, seconds: Math.round(elapsed / 1000), awake };
}

/**
 * Starts waking the server as soon as any page opens. The page itself shows at once;
 * if the server is slow, a small note says why buttons may take a moment.
 */
export function ServerWakeBanner() {
  const { slow } = useSlowWake();
  const [, rerender] = useState(0);

  useEffect(() => {
    const fn = () => rerender((n) => n + 1);
    screenListeners.add(fn);
    return () => {
      screenListeners.delete(fn);
    };
  }, []);

  if (!slow || fullScreens > 0) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed inset-x-0 bottom-0 z-50 flex justify-center px-4 pb-[max(1rem,env(safe-area-inset-bottom))]"
    >
      <div className="flex max-w-md items-center gap-3 rounded-full border border-slate-200 bg-surface px-4 py-2 text-sm text-slate-700 shadow-lg">
        <span aria-hidden className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-brand-100 border-t-brand-500" />
        <span>Connecting to the server… the first visit can take up to a minute.</span>
      </div>
    </div>
  );
}

/** Full-page waiting screen, for signed-in pages that cannot show anything without data. */
export function WakingScreen({ seconds }: { seconds: number }) {
  useHideWakeBanner();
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

/** Use instead of PageSpinner while signed-in data loads: explains a slow wake-up. */
export function LoadingOrWaking({ label }: { label?: string }) {
  const { slow, seconds } = useSlowWake();
  return slow ? <WakingScreen seconds={seconds} /> : <PageSpinner label={label} />;
}
