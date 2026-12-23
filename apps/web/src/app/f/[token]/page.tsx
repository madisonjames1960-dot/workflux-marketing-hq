"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { whenAwake } from "@/lib/serverWake";

/** Public contact form (no login). Each message becomes a lead for the business. */
export default function PublicFormPage() {
  const { token } = useParams<{ token: string }>();
  const [info, setInfo] = useState<{ business: string; title: string; intro: string } | null>(null);
  const [missing, setMissing] = useState(false);
  const [f, setF] = useState({ name: "", phone: "", email: "", message: "", consent: false, website: "" });
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    whenAwake()
      .then(() => fetch(`/api/public/forms/${encodeURIComponent(token)}`))
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setInfo)
      .catch(() => setMissing(true));
  }, [token]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = { name: f.name, message: f.message, consent: f.consent, website: f.website };
    if (f.phone.trim()) body.phone = f.phone.trim();
    if (f.email.trim()) body.email = f.email.trim();
    try {
      await whenAwake();
      const r = await fetch(`/api/public/forms/${encodeURIComponent(token)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please check your details and try again.");
      setDone(data.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-start justify-center bg-slate-50 px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-surface p-6 shadow-sm">
        {missing ? (
          <p className="text-sm">This form is not available.</p>
        ) : !info ? (
          <p className="text-sm text-muted">Loading…</p>
        ) : done ? (
          <Alert tone="success">{done}</Alert>
        ) : (
          <form onSubmit={send} className="flex flex-col gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted">{info.business}</p>
              <h1 className="text-xl font-semibold">{info.title}</h1>
              {info.intro && <p className="mt-1 text-sm text-slate-700">{info.intro}</p>}
            </div>
            {error && <Alert tone="error">{error}</Alert>}
            <TextField label="Your name" required maxLength={200} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
            <TextField label="Phone or WhatsApp" type="tel" maxLength={40} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
            <TextField label="Email" type="email" maxLength={320} value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
            <TextArea label="How can we help?" rows={4} maxLength={2000} value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} />
            <div aria-hidden="true" className="absolute -left-[9999px]" tabIndex={-1}>
              <label>
                Website
                <input tabIndex={-1} autoComplete="off" value={f.website} onChange={(e) => setF({ ...f, website: e.target.value })} />
              </label>
            </div>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1 h-4 w-4" checked={f.consent} onChange={(e) => setF({ ...f, consent: e.target.checked })} />
              You may send me offers and news. I can stop them at any time.
            </label>
            <Button type="submit" loading={busy}>
              Send
            </Button>
            <p className="text-center text-xs text-muted">Powered by Workflux Marketing HQ</p>
          </form>
        )}
      </div>
    </main>
  );
}
