"use client";

import { useHideWakeBanner, useSlowWake } from "@/components/ServerWake";

/** After this long we say plainly that it is slower than usual (we keep trying). */
const LATE_SECONDS = 120;

/**
 * A small light that shows whether the server is ready: grey while checking, amber while it
 * wakes (with a seconds count), green when ready. Replaces the corner banner while shown.
 */
export function ServerStatus({ className = "" }: { className?: string }) {
  useHideWakeBanner();
  const { slow, seconds, awake } = useSlowWake();

  let dot = "bg-slate-400";
  let text = "Checking the server…";
  let tone = "border-slate-200 bg-surface text-slate-700";
  let pulse = true;
  if (awake) {
    dot = "bg-emerald-500";
    text = "Server ready";
    tone = "border-emerald-200 bg-emerald-50 text-emerald-800";
    pulse = false;
  } else if (slow && seconds >= LATE_SECONDS) {
    dot = "bg-red-500";
    text = "Taking longer than usual. Still trying, check your connection.";
    tone = "border-red-200 bg-red-50 text-red-800";
  } else if (slow) {
    dot = "bg-amber-500";
    text = `Waking up the server… ${seconds}s`;
    tone = "border-amber-200 bg-amber-50 text-amber-900";
  }

  return (
    <div role="status" aria-live="polite" className={`inline-flex max-w-full items-center gap-2 rounded-full border px-3 py-1.5 text-sm ${tone} ${className}`}>
      <span aria-hidden className="relative flex h-2.5 w-2.5 shrink-0">
        {pulse && <span className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${dot}`} />}
        <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${dot}`} />
      </span>
      <span>{text}</span>
    </div>
  );
}

/** One line under the status light: what the wait means. */
export function ServerStatusNote() {
  const { slow, awake } = useSlowWake();
  if (awake || !slow) return null;
  return (
    <p className="text-xs text-muted">
      The server rests when nobody uses it. The first visit can take up to a minute. You can read on, or sign in now and it
      will carry on once the server is ready.
    </p>
  );
}
