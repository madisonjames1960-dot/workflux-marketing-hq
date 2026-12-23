"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { StatusBadge } from "@/components/content/StatusBadge";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { KINDS, KIND_LABEL, fmtDateTime, useRoles, type Campaign, type ContentItem, type ContentStatus } from "@/lib/contentTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

const TABS: { key: ContentStatus | "all" | "calendar"; label: string }[] = [
  { key: "all", label: "All" },
  { key: "draft", label: "Drafts" },
  { key: "in_review", label: "Waiting for approval" },
  { key: "changes_requested", label: "Changes requested" },
  { key: "approved", label: "Approved" },
  { key: "scheduled", label: "Scheduled" },
  { key: "published", label: "Published" },
  { key: "calendar", label: "Calendar" },
];

function CalendarView() {
  const range = useMemo(() => {
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    const end = new Date(start.getTime() + 35 * 86400000);
    return `start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}`;
  }, []);
  const items = useApi<ContentItem[]>(`/api/content?${range}&limit=300`);
  if (items.error) return <Alert tone="error">{items.error}</Alert>;
  if (!items.data) return <PageSpinner />;
  const byDay = new Map<string, ContentItem[]>();
  for (const i of [...items.data].sort((a, b) => (a.scheduled_for ?? "").localeCompare(b.scheduled_for ?? ""))) {
    const day = new Date(i.scheduled_for!).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    byDay.set(day, [...(byDay.get(day) ?? []), i]);
  }
  if (!byDay.size) return <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">Nothing scheduled in the next 5 weeks.</p>;
  return (
    <ol className="flex flex-col gap-4">
      {[...byDay.entries()].map(([day, list]) => (
        <li key={day}>
          <h3 className="mb-2 text-sm font-semibold">{day}</h3>
          <ul className="flex flex-col gap-2">
            {list.map((i) => (
              <li key={i.id}>
                <Link href={`/content/${i.id}`} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-surface p-3 hover:border-brand-500">
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">{i.title}</span>
                    <span className="block text-xs text-muted">
                      {new Date(i.scheduled_for!).toLocaleTimeString(undefined, { timeStyle: "short" })} · {KIND_LABEL[i.kind]}
                      {i.channel ? ` · ${i.channel}` : ""}
                    </span>
                  </span>
                  <StatusBadge status={i.status} />
                </Link>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}

export default function ContentStudioPage() {
  const router = useRouter();
  const { session } = useSession();
  const { canCreate } = useRoles(session?.organizations.find((o) => o.id === session.current_organization_id)?.role);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("all");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ kind: "social_post", title: "", body: "", channel: "", campaign_id: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const params = new URLSearchParams();
  if (tab !== "all" && tab !== "calendar") params.set("status", tab);
  if (search) params.set("q", search);
  const items = useApi<ContentItem[]>(tab === "calendar" ? null : `/api/content?${params}`);
  const summary = useApi<Record<string, number>>("/api/content/summary");
  const campaigns = useApi<Campaign[]>("/api/campaigns");

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string> = { kind: form.kind, title: form.title, body: form.body };
      if (form.channel.trim()) body.channel = form.channel.trim();
      if (form.campaign_id) body.campaign_id = form.campaign_id;
      const item = await api<ContentItem>("/api/content", { method: "POST", body });
      router.push(`/content/${item.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create.");
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Content Studio</h1>
          <p className="mt-1 text-sm text-muted">Write, review, approve and schedule your marketing content.</p>
        </div>
        {canCreate && !creating && <Button onClick={() => setCreating(true)}>New content</Button>}
      </div>

      {creating && (
        <Card title="New content" description="Tip: your AI employees can draft this for you. Open their work and choose “Save to Content Studio”.">
          <form onSubmit={create} className="flex flex-col gap-4">
            {error && <Alert tone="error">{error}</Alert>}
            <div className="grid gap-4 sm:grid-cols-2">
              <SelectField label="Type" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} options={KINDS} />
              <TextField label="Channel (optional)" placeholder="e.g. instagram" maxLength={40} value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })} />
            </div>
            <TextField label="Title" required maxLength={200} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            <TextArea label="Text" rows={6} maxLength={20000} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
            {campaigns.data && campaigns.data.length > 0 && (
              <SelectField
                label="Campaign (optional)"
                value={form.campaign_id}
                onChange={(e) => setForm({ ...form, campaign_id: e.target.value })}
                options={[{ value: "", label: "No campaign" }, ...campaigns.data.map((c) => ({ value: c.id, label: c.name }))]}
              />
            )}
            <div className="flex gap-2">
              <Button type="submit" loading={busy}>
                Create draft
              </Button>
              <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      <div role="tablist" aria-label="Content" className="flex gap-1 overflow-x-auto border-b border-slate-200">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={`min-h-11 whitespace-nowrap border-b-2 px-3 text-sm font-medium ${tab === t.key ? "border-brand-500 text-brand-300" : "border-transparent text-slate-600"}`}
          >
            {t.label}
            {summary.data && t.key !== "all" && t.key !== "calendar" && summary.data[t.key] ? ` (${summary.data[t.key]})` : ""}
          </button>
        ))}
      </div>

      {tab === "calendar" ? (
        <CalendarView />
      ) : (
        <>
          <form
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              setSearch(q.trim());
            }}
            className="flex gap-2"
          >
            <label htmlFor="content-search" className="sr-only">
              Search content
            </label>
            <input
              id="content-search"
              value={q}
              maxLength={100}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search titles and text…"
              className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-300 px-3 text-base sm:text-sm"
            />
            <Button type="submit" variant="secondary">
              Search
            </Button>
          </form>
          {items.error && <Alert tone="error">{items.error}</Alert>}
          {!items.data ? (
            <PageSpinner />
          ) : items.data.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">No content here yet.</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {items.data.map((i) => (
                <li key={i.id}>
                  <Link href={`/content/${i.id}`} className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-surface p-4 hover:border-brand-500 sm:flex-row sm:items-center sm:justify-between">
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{i.title}</span>
                      <span className="block text-xs text-muted">
                        {KIND_LABEL[i.kind]}
                        {i.channel ? ` · ${i.channel}` : ""}
                        {i.scheduled_for ? ` · ${fmtDateTime(i.scheduled_for)}` : ""}
                        {i.source_job_id ? " · drafted by AI" : ""}
                      </span>
                    </span>
                    <StatusBadge status={i.status} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
