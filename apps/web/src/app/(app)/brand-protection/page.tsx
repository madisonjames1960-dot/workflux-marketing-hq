"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { WebsiteHealth } from "@/components/protection/WebsiteHealth";

import { Stat } from "@/components/analytics/Charts";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { ListEditor, TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Settings = { configured: boolean; enabled: boolean; domains: string[]; keywords: string[]; allowlist: string[]; last_scan_at: string | null; last_scan_summary: Record<string, unknown>; scan_queued: boolean; scan_running: boolean };
type Threat = { id: string; kind: string; target: string; status: string; risk: "low" | "medium" | "high"; score: number; reasons: string[]; evidence: Record<string, unknown>; online: boolean | null; first_seen_at: string; last_checked_at: string | null; note: string };
type Detail = { threat: Threat; events: { kind: string; body: string; created_at: string }[] };

const RISK = { high: ["High risk", "red"], medium: ["Medium risk", "amber"], low: ["Low risk", "neutral"] } as const;
const STATUS: Record<string, string> = { new: "New", watching: "Watching", reported: "Reported", taken_down: "Taken down", dismissed: "Not a threat" };
const KIND: Record<string, string> = { lookalike_domain: "Look-alike address", certificate: "New certificate with your name", reported_url: "Reported website", social_profile: "Social media account" };

/** Show addresses as text that cannot be clicked by accident: mamaput[.]com */
const defang = (s: string) => s.replace(/\./g, "[.]");

function ThreatCard({ t, canManage, canRun, onChanged }: { t: Threat; canManage: boolean; canRun: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const detail = useApi<Detail>(open ? `/api/brand-protection/threats/${t.id}` : null);
  const [recipient, setRecipient] = useState("registrar");
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [risk, tone] = RISK[t.risk];
  const e = t.evidence as Record<string, string | number | boolean | string[] | null>;

  async function run(fn: () => Promise<unknown>, ok: string) {
    setMsg(null);
    try {
      await fn();
      setMsg({ tone: "success", text: ok });
      detail.reload();
      onChanged();
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Something went wrong." });
    }
  }
  const setStatus = (status: string) => run(() => api(`/api/brand-protection/threats/${t.id}`, { method: "PATCH", body: { status } }), `Marked as ${STATUS[status].toLowerCase()}.`);
  const ask = (task: string) =>
    run(() => api(`/api/brand-protection/threats/${t.id}/ask-ai`, { method: "POST", body: { task, recipient } }), task === "takedown_request" ? "Bayo is writing the takedown request. Find it in Tasks." : "Bayo is writing a warning for customers. Find it in Tasks.");

  const facts: [string, unknown][] = [
    ["Live page", e.final_url ? defang(String(e.final_url)) : t.online === false ? "Nothing live right now" : null],
    ["Page title", e.title],
    ["Registered on", e.registered_on ? String(e.registered_on).slice(0, 10) : null],
    ["Registrar", e.registrar],
    ["Registrar abuse email", e.abuse_email],
    ["Same text as your site", typeof e.similarity === "number" ? `${Math.round(Number(e.similarity) * 100)}%` : null],
    ["Asks for password or card", e.login_form || e.card_form ? "Yes" : null],
    ["Reported link", e.reported_link ? defang(String(e.reported_link)) : null],
  ];

  return (
    <li className="rounded-xl border border-slate-200 bg-surface">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full flex-col gap-2 p-4 text-left sm:flex-row sm:items-center sm:justify-between">
        <span className="min-w-0">
          <span className="block break-all font-mono text-sm font-semibold">{defang(t.target)}</span>
          <span className="block text-xs text-muted">
            {KIND[t.kind]} · found {new Date(t.first_seen_at).toLocaleDateString()} · {t.online ? "site is live" : t.online === false ? "no live site" : "not checked yet"}
          </span>
        </span>
        <span className="flex shrink-0 flex-wrap items-center gap-2">
          <Badge tone={tone}>{risk}</Badge>
          <Badge>{STATUS[t.status]}</Badge>
        </span>
      </button>
      {open && (
        <div className="flex flex-col gap-4 border-t border-slate-100 p-4 text-sm">
          {msg && (
            <Alert tone={msg.tone}>
              {msg.text}{" "}
              {msg.tone === "success" && msg.text.includes("Tasks") && (
                <Link href="/tasks" className="font-semibold underline">
                  Open Tasks
                </Link>
              )}
            </Alert>
          )}
          {t.reasons.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Why it was flagged (score {t.score}/100)</p>
              <ul className="list-disc space-y-1 pl-5">
                {t.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </div>
          )}
          <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[12rem_1fr]">
            {facts
              .filter(([, v]) => v !== null && v !== undefined && v !== "")
              .map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted">{k}</dt>
                  <dd className="break-all">{String(v)}</dd>
                </div>
              ))}
          </dl>
          {t.note && <p className="rounded-lg bg-slate-50 p-2">Note: {t.note}</p>}
          <p className="text-xs text-muted">For your safety, addresses are shown with [.] and are not clickable. Do not visit them while logged in to anything.</p>
          {canRun && (
            <div className="flex flex-col gap-2 rounded-lg border border-slate-200 p-3">
              <p className="font-medium">Ask Bayo (Digital Supervisor)</p>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                {t.kind !== "social_profile" && (
                  <SelectField
                    label="Send the takedown request to"
                    value={recipient}
                    onChange={(ev) => setRecipient(ev.target.value)}
                    options={[
                      { value: "registrar", label: "Domain registrar" },
                      { value: "hosting", label: "Hosting company" },
                    ]}
                  />
                )}
                <Button onClick={() => ask("takedown_request")}>Write takedown request</Button>
                <Button variant="secondary" onClick={() => ask("customer_warning")}>
                  Warn customers
                </Button>
              </div>
              <p className="text-xs text-muted">
                Also report phishing to Google:{" "}
                <a href="https://safebrowsing.google.com/safebrowsing/report_phish/" target="_blank" rel="noopener noreferrer" className="text-brand-400 underline">
                  Google Safe Browsing report form
                </a>
              </p>
            </div>
          )}
          {canManage && (
            <div className="flex flex-wrap gap-2">
              {(["watching", "reported", "taken_down", "dismissed"] as const)
                .filter((s) => s !== t.status)
                .map((s) => (
                  <Button key={s} variant={s === "dismissed" ? "ghost" : "secondary"} onClick={() => setStatus(s)}>
                    {s === "dismissed" ? "Not a threat (never flag again)" : `Mark: ${STATUS[s]}`}
                  </Button>
                ))}
            </div>
          )}
          {detail.data && (
            <div>
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">History</p>
              <ol className="flex flex-col gap-2">
                {detail.data.events.map((ev, i) => (
                  <li key={i} className="border-l-2 border-slate-200 pl-3">
                    <span className="text-muted">{new Date(ev.created_at).toLocaleString()}</span> — {ev.body}
                  </li>
                ))}
              </ol>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

export default function BrandProtectionPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canManage = role === "owner" || role === "admin";
  const canRun = canManage || role === "member";
  const settings = useApi<Settings>("/api/brand-protection/settings");
  const [showClosed, setShowClosed] = useState(false);
  const threats = useApi<Threat[]>(`/api/brand-protection/threats?open_only=${!showClosed}`);
  const summary = useApi<{ open_by_risk: Record<string, number> }>("/api/brand-protection/summary");
  const [form, setForm] = useState<{ domains: string[]; keywords: string[]; enabled: boolean } | null>(null);
  const [report, setReport] = useState({ kind: "reported_url", target: "", note: "" });
  const [msg, setMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const [tab, setTab] = useState<"copies" | "health">("copies");

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "health") setTab("health");
  }, []);

  useEffect(() => {
    if (settings.data && !form) setForm({ domains: settings.data.domains, keywords: settings.data.keywords, enabled: settings.data.configured ? settings.data.enabled : true });
  }, [settings.data, form]);

  async function run(fn: () => Promise<unknown>, ok: string) {
    setMsg(null);
    try {
      await fn();
      setMsg({ tone: "success", text: ok });
      settings.reload();
      threats.reload();
      summary.reload();
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    }
  }

  if (settings.error) return <Alert tone="error">{settings.error}</Alert>;
  if (!settings.data || !form) return <PageSpinner />;
  const s = settings.data;
  const sum = s.last_scan_summary as { checked_lookalikes?: number; registered_lookalikes?: number; certificate_matches?: number; new_threats?: number; notes?: string[] };

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Brand Protection</h1>
        <p className="mt-1 text-sm text-muted">Bayo, your Digital Supervisor, checks the internet every day for fake copies of your website and business, and keeps an eye on your own website’s health.</p>
      </div>
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Brand Protection sections">
        {(
          [
            ["copies", "Fake copies"],
            ["health", "Website health"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={tab === value}
            onClick={() => setTab(value)}
            className={`min-h-10 rounded-full px-4 text-sm ${tab === value ? "bg-brand-500 text-white" : "bg-slate-100"}`}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "health" ? (
        <WebsiteHealth canManage={canManage} onSetUp={() => setTab("copies")} />
      ) : (
      <>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      {!s.configured && <Alert tone="info">Add your website address below to start. The first check runs within a few minutes, then every day.</Alert>}

      {s.configured && summary.data && (
        <div className="grid grid-cols-3 gap-3">
          <Stat label="High risk" value={String(summary.data.open_by_risk.high ?? 0)} />
          <Stat label="Medium risk" value={String(summary.data.open_by_risk.medium ?? 0)} />
          <Stat label="Low risk" value={String(summary.data.open_by_risk.low ?? 0)} />
        </div>
      )}

      {s.configured && (
        <Card title="Last check">
          {s.last_scan_at ? (
            <p className="text-sm">
              {new Date(s.last_scan_at).toLocaleString()}: checked {sum.checked_lookalikes ?? 0} look-alike addresses ({sum.registered_lookalikes ?? 0} are registered), {sum.certificate_matches ?? 0} new certificates with your name, {sum.new_threats ?? 0} new findings.
            </p>
          ) : (
            <p className="text-sm text-muted">{s.scan_running ? "The first check is running now…" : "The first check is waiting to run."}</p>
          )}
          {sum.notes && sum.notes.length > 0 && <p className="mt-2 text-xs text-muted">{sum.notes.join(" · ")}</p>}
          {canManage && (
            <Button className="mt-3" variant="secondary" disabled={s.scan_running} onClick={() => run(() => api("/api/brand-protection/scan", { method: "POST" }), "The check will start in a minute. Refresh this page in a few minutes.")}>
              {s.scan_running ? "Checking…" : "Check now"}
            </Button>
          )}
        </Card>
      )}

      {s.configured && (
        <section className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">Findings</h2>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="h-4 w-4" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} />
              Show closed cases
            </label>
          </div>
          {!threats.data ? (
            <PageSpinner />
          ) : threats.data.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">Nothing suspicious found.</p>
          ) : (
            <ul className="flex flex-col gap-3">
              {threats.data.map((t) => (
                <ThreatCard key={t.id} t={t} canManage={canManage} canRun={canRun} onChanged={() => { threats.reload(); summary.reload(); }} />
              ))}
            </ul>
          )}
        </section>
      )}

      {s.configured && canRun && (
        <Card title="Report something you saw" description="A fake website, or a fake Instagram, Facebook, TikTok or WhatsApp account using your name.">
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => api("/api/brand-protection/threats", { method: "POST", body: report }), "Added to your findings.").then(() => setReport({ ...report, target: "", note: "" }));
            }}
          >
            <SelectField label="What is it?" value={report.kind} onChange={(e) => setReport({ ...report, kind: e.target.value })} options={[{ value: "reported_url", label: "A website" }, { value: "social_profile", label: "A social media account" }]} />
            <TextField label={report.kind === "reported_url" ? "Website address" : "Account link or name"} required maxLength={500} value={report.target} onChange={(e) => setReport({ ...report, target: e.target.value })} />
            <TextArea label="What did you notice? (optional)" rows={2} maxLength={2000} value={report.note} onChange={(e) => setReport({ ...report, note: e.target.value })} />
            <Button type="submit">Report</Button>
          </form>
        </Card>
      )}

      {canManage && (
        <Card title="What to protect">
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => api("/api/brand-protection/settings", { method: "PUT", body: form }), s.configured ? "Saved." : "Saved. The first check starts in about a minute.");
            }}
          >
            <ListEditor label="Your website addresses (up to 5)" placeholder="e.g. mamaput.ng" max={5} maxLength={253} value={form.domains} onChange={(v) => setForm({ ...form, domains: v })} />
            <ListEditor label="Business names to look for (optional)" placeholder="e.g. Mama Put" max={5} maxLength={40} value={form.keywords} onChange={(v) => setForm({ ...form, keywords: v })} />
            <label className="flex min-h-11 items-center gap-3 text-sm">
              <input type="checkbox" className="h-5 w-5" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
              Check every day
            </label>
            <Button type="submit" disabled={form.domains.length === 0}>
              Save
            </Button>
          </form>
        </Card>
      )}
      {!canManage && !s.configured && <Alert tone="info">Ask an owner or admin to set up Brand Protection.</Alert>}
      </>
      )}
    </div>
  );
}
