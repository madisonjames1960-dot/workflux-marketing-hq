"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { whenAwake } from "@/lib/serverWake";

type Info = { business: string; unsubscribed: boolean };

/** Public page behind the "Unsubscribe" link in every campaign email. No login. */
export default function UnsubscribePage() {
  const { token } = useParams<{ token: string }>();
  const [info, setInfo] = useState<Info | null>(null);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    whenAwake()
      .then(() => fetch(`/api/public/u/${encodeURIComponent(token)}`))
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setInfo)
      .catch(() => setMissing(true));
  }, [token]);

  async function go() {
    setBusy(true);
    setError(null);
    try {
      await whenAwake();
      const r = await fetch(`/api/public/u/${encodeURIComponent(token)}`, { method: "POST" });
      if (!r.ok) throw new Error();
      setInfo(await r.json());
    } catch {
      setError("Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-surface p-6 text-center shadow-sm sm:p-8">
        {missing ? (
          <p className="text-sm text-muted">This link is not valid. If you keep getting messages, reply to the sender and ask them to stop.</p>
        ) : !info ? (
          <p className="text-sm text-muted">Loading…</p>
        ) : info.unsubscribed ? (
          <>
            <h1 className="text-xl font-semibold">You are unsubscribed</h1>
            <p className="mt-2 text-sm text-muted">{info.business} will not send you marketing messages any more.</p>
          </>
        ) : (
          <>
            <h1 className="text-xl font-semibold">Unsubscribe?</h1>
            <p className="mt-2 text-sm text-muted">Stop getting marketing messages from {info.business}.</p>
            {error && (
              <div className="mt-4">
                <Alert tone="error">{error}</Alert>
              </div>
            )}
            <Button className="mt-6" full loading={busy} onClick={go}>
              Unsubscribe
            </Button>
          </>
        )}
        <p className="mt-8 text-xs text-muted">Sent with Workflux Marketing HQ</p>
      </div>
    </main>
  );
}
