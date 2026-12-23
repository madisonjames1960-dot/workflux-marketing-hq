"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { LeadFinder, safeLinkedIn } from "@/components/crm/LeadFinder";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api, upload } from "@/lib/api";
import { STAGE, STAGES, SOURCES, SOURCE_LABEL, type Lead } from "@/lib/crmTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Summary = { by_stage: Record<string, number>; open_value: Record<string, string>; follow_ups_due: number };
type FormInfo = { title: string; intro: string; thank_you: string; enabled: boolean; token_hint: string; url?: string } | null;

function LeadForm({ canManage }: { canManage: boolean }) {
  const form = useApi<FormInfo>("/api/lead-form");
  const [url, setUrl] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function save(body: Record<string, unknown>) {
    try {
      const out = await api<NonNullable<FormInfo>>("/api/lead-form", { method: "PUT", body });
      if (out.url) setUrl(out.url);
      setMsg("Saved.");
      form.reload();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Could not save.");
    }
  }
  async function newAddress() {
    const out = await api<NonNullable<FormInfo>>("/api/lead-form/new-address", { method: "POST" });
    setUrl(out.url ?? null);
  }
  if (!canManage) return null;
  return (
    <Card title="Website contact form" description="A simple form customers fill in. Each message becomes a new lead here.">
      {msg && <p className="mb-2 text-sm text-muted">{msg}</p>}
      {url && (
        <Alert tone="success">
          Your form address (copy it now; it is shown only once):{" "}
          <a href={url} target="_blank" rel="noopener" className="break-all font-semibold underline">
            {url}
          </a>
        </Alert>
      )}
      {!form.data ? (
        <Button className="mt-2" onClick={() => save({})}>
          Create my form
        </Button>
      ) : (
        <div className="mt-2 flex flex-col gap-3">
          <p className="text-sm">
            Form “{form.data.title}” is <strong>{form.data.enabled ? "on" : "off"}</strong>. Address starts with …/f/{form.data.token_hint}…
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => save({ enabled: !form.data!.enabled })}>
              {form.data.enabled ? "Turn off" : "Turn on"}
            </Button>
            <Button variant="ghost" onClick={newAddress}>
              Make a new address (old one stops working)
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}

export default function LeadsPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canCreate = role === "owner" || role === "admin" || role === "member";
  const canManage = role === "owner" || role === "admin";
  const [stage, setStage] = useState<string>("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [due, setDue] = useState(false);
  const params = new URLSearchParams();
  if (stage) params.set("stage", stage);
  if (search) params.set("q", search);
  if (due) params.set("due", "true");
  const leads = useApi<Lead[]>(`/api/leads?${params}`);
  const summary = useApi<Summary>("/api/leads/summary");
  const [adding, setAdding] = useState(false);
  const [f, setF] = useState({ name: "", phone: "", email: "", linkedin_url: "", source: "manual", interest: "" });
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<"leads" | "find">("leads");

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "find") setTab("find");
  }, []);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const body: Record<string, string> = { name: f.name, source: f.source, interest: f.interest };
    if (f.phone.trim()) body.phone = f.phone.trim();
    if (f.email.trim()) body.email = f.email.trim();
    if (f.linkedin_url.trim()) body.linkedin_url = f.linkedin_url.trim();
    try {
      await api("/api/leads", { method: "POST", body });
      setAdding(false);
      setF({ name: "", phone: "", email: "", linkedin_url: "", source: "manual", interest: "" });
      leads.reload();
      summary.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add.");
    }
  }

  async function importFile(file: File | undefined) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await upload<{ created: number; skipped: number; errors: string[] }>("/api/leads/import", form);
      setNotice(`Imported ${r.created}. Skipped ${r.skipped} (duplicates or no contact).${r.errors.length ? " Problems: " + r.errors.join("; ") : ""}`);
      leads.reload();
      summary.reload();
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : "Import failed.");
    } finally {
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Leads and CRM</h1>
          <p className="mt-1 text-sm text-muted">Everyone who showed interest, and where they are on the way to buying.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {canCreate && !adding && (
            <Button
              onClick={() => {
                setAdding(true);
                setTab("leads");
              }}
            >
              Add lead
            </Button>
          )}
          {canManage && (
            <>
              <input ref={fileRef} type="file" accept=".csv,text/csv" className="sr-only" id="lead-import" onChange={(e) => importFile(e.target.files?.[0])} />
              <Button variant="secondary" onClick={() => fileRef.current?.click()}>
                Import CSV
              </Button>
              <a href="/api/leads/export.csv" className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 px-4 text-sm font-medium hover:bg-slate-50">
                Export CSV
              </a>
            </>
          )}
        </div>
      </div>
      {canManage && (
        <div className="flex gap-2" role="tablist" aria-label="Leads views">
          {(
            [
              ["leads", "My leads"],
              ["find", "Find new leads"],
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
      )}
      {canManage && tab === "find" ? (
        <LeadFinder
          onSaved={() => {
            leads.reload();
            summary.reload();
          }}
        />
      ) : (
        <>
          {notice && <Alert tone="info">{notice}</Alert>}

          {summary.data && (
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
              {STAGES.map((s) => (
                <button
                  key={s.value}
                  type="button"
                  aria-pressed={stage === s.value}
                  onClick={() => setStage(stage === s.value ? "" : s.value)}
                  className={`rounded-xl border p-3 text-left ${stage === s.value ? "border-brand-500 bg-brand-50" : "border-slate-200 bg-surface"}`}
                >
                  <span className="block text-xl font-semibold">{summary.data!.by_stage[s.value] ?? 0}</span>
                  <span className="block text-xs text-muted">{s.label}</span>
                </button>
              ))}
            </div>
          )}
          {summary.data && summary.data.follow_ups_due > 0 && (
            <Alert tone="warning">
              {summary.data.follow_ups_due} follow-up{summary.data.follow_ups_due === 1 ? " is" : "s are"} due.{" "}
              <button className="font-semibold underline" onClick={() => setDue(true)}>
                Show them
              </button>
            </Alert>
          )}

          {adding && (
            <Card title="New lead">
              <form onSubmit={add} className="flex flex-col gap-4">
                {error && <Alert tone="error">{error}</Alert>}
                <TextField label="Name" required maxLength={200} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
                <div className="grid gap-4 sm:grid-cols-2">
                  <TextField label="Phone" type="tel" maxLength={40} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
                  <TextField label="Email" type="email" maxLength={320} value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
                </div>
                <TextField label="LinkedIn link (optional)" hint="Add a phone, an email or a LinkedIn link." maxLength={300} value={f.linkedin_url} onChange={(e) => setF({ ...f, linkedin_url: e.target.value })} />
                <SelectField label="Where did they come from?" value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })} options={SOURCES.filter((s) => !["import", "web_form", "found_by_ai"].includes(s.value))} />
                <TextArea label="What do they want?" rows={3} maxLength={4000} value={f.interest} onChange={(e) => setF({ ...f, interest: e.target.value })} />
                <div className="flex gap-2">
                  <Button type="submit">Save lead</Button>
                  <Button type="button" variant="ghost" onClick={() => setAdding(false)}>
                    Cancel
                  </Button>
                </div>
              </form>
            </Card>
          )}

          <form
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              setSearch(q.trim());
            }}
            className="flex flex-wrap gap-2"
          >
            <label htmlFor="lead-search" className="sr-only">
              Search leads
            </label>
            <input id="lead-search" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} placeholder="Search name, phone, email…" className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-300 px-3 text-base sm:text-sm" />
            <Button type="submit" variant="secondary">
              Search
            </Button>
            {(stage || search || due) && (
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setStage("");
                  setSearch("");
                  setQ("");
                  setDue(false);
                }}
              >
                Clear filters
              </Button>
            )}
          </form>

          {leads.error && <Alert tone="error">{leads.error}</Alert>}
          {!leads.data ? (
            <PageSpinner />
          ) : leads.data.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">No leads here yet.</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {leads.data.map((l) => (
                <li key={l.id}>
                  <Link href={`/leads/${l.id}`} className="flex flex-col gap-1 rounded-xl border border-slate-200 bg-surface p-4 hover:border-brand-500 sm:flex-row sm:items-center sm:justify-between">
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{l.name}</span>
                      <span className="block truncate text-xs text-muted">
                        {[l.phone, l.email, l.job_title, l.company].filter(Boolean).join(" · ") || (safeLinkedIn(l.linkedin_url) ? "LinkedIn" : "")} · {SOURCE_LABEL[l.source]}
                        {l.next_follow_up ? ` · follow up ${l.next_follow_up}` : ""}
                      </span>
                    </span>
                    <span className="flex items-center gap-2">
                      {l.value && (
                        <span className="text-sm text-muted">
                          {l.currency} {Number(l.value).toLocaleString()}
                        </span>
                      )}
                      <Badge tone={STAGE[l.stage].tone}>{STAGE[l.stage].label}</Badge>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <LeadForm canManage={canManage} />
        </>
      )}
    </div>
  );
}
