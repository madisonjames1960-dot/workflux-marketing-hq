"use client";

import Link from "next/link";
import { useState } from "react";

import { BarList, Stat, WeeklyColumns } from "@/components/analytics/Charts";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { humanKey } from "@/lib/aiTypes";
import { SOURCE_LABEL, STAGES } from "@/lib/crmTypes";
import { useSession } from "@/lib/session";
import type { Catalog } from "@/lib/types";
import { useApi } from "@/lib/useApi";

type Overview = {
  period_days: number;
  content: { created: number; published: number; waiting_for_approval: number; published_by_channel: { channel: string; published: number }[]; avg_hours_to_approve: number | null; auto_posts_ok: number; auto_posts_failed: number };
  leads: { new: number; by_source: { source: string; leads: number }[]; by_stage: Record<string, number>; won: number; lost: number; win_rate_percent: number | null; won_value: Record<string, string>; avg_days_to_win: number | null };
  ai: { tasks_done: number; by_employee: { employee: string; tasks: number }[]; cost_usd_this_period: string; org_spent_this_month_usd: string; org_budget_usd: string };
  weekly: { week: string; leads: number; published: number }[];
};
type Metric = { channel: string; month: string; followers: number | null; reach: number | null; engagements: number | null; clicks: number | null; messages: number | null; notes: string };

const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last 12 months" },
];

function ChannelNumbers({ canEdit }: { canEdit: boolean }) {
  const rows = useApi<Metric[]>("/api/analytics/channel-metrics");
  const catalog = useApi<Catalog>("/api/onboarding/catalog");
  const thisMonth = new Date().toISOString().slice(0, 7);
  const [f, setF] = useState({ channel: "instagram", month: thisMonth, followers: "", reach: "", engagements: "", clicks: "", messages: "" });
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    const num = (v: string) => (v.trim() === "" ? null : Number(v));
    try {
      await api("/api/analytics/channel-metrics", {
        method: "PUT",
        body: { channel: f.channel, month: `${f.month}-01`, followers: num(f.followers), reach: num(f.reach), engagements: num(f.engagements), clicks: num(f.clicks), messages: num(f.messages) },
      });
      setMsg({ tone: "success", text: "Saved." });
      rows.reload();
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not save." });
    }
  }
  const n = (v: number | null) => (v === null ? "—" : v.toLocaleString());
  return (
    <Card title="Numbers from your social apps" description="Type in each month's numbers from Instagram, Facebook and others. Your AI Analyst uses them in reports. Automatic import arrives as each app gets connected.">
      {canEdit && (
        <form onSubmit={save} className="mb-4 flex flex-col gap-3">
          {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
          <div className="grid gap-3 sm:grid-cols-4">
            <SelectField label="Channel" value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })} options={(catalog.data?.channels ?? []).map((c) => ({ value: c.code, label: c.label }))} />
            <TextField label="Month" type="month" max={thisMonth} value={f.month} onChange={(e) => setF({ ...f, month: e.target.value })} />
            {(["followers", "reach", "engagements", "clicks", "messages"] as const).map((k) => (
              <TextField key={k} label={humanKey(k)} inputMode="numeric" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value.replace(/[^0-9]/g, "") })} />
            ))}
          </div>
          <Button type="submit" variant="secondary">
            Save numbers
          </Button>
        </form>
      )}
      {!rows.data || rows.data.length === 0 ? (
        <p className="text-sm text-muted">No numbers yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-sm">
            <thead>
              <tr className="text-left text-xs text-muted">
                {["Month", "Channel", "Followers", "Reach", "Engagements", "Clicks", "Messages"].map((h) => (
                  <th key={h} className="py-1 pr-3 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.data.map((r) => (
                <tr key={r.channel + r.month} className="border-t border-slate-100 tabular-nums">
                  <td className="py-1 pr-3">{r.month.slice(0, 7)}</td>
                  <td className="py-1 pr-3">{humanKey(r.channel)}</td>
                  <td className="py-1 pr-3">{n(r.followers)}</td>
                  <td className="py-1 pr-3">{n(r.reach)}</td>
                  <td className="py-1 pr-3">{n(r.engagements)}</td>
                  <td className="py-1 pr-3">{n(r.clicks)}</td>
                  <td className="py-1 pr-3">{n(r.messages)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export default function AnalyticsPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canEdit = role === "owner" || role === "admin" || role === "member";
  const canExport = role === "owner" || role === "admin";
  const [days, setDays] = useState("30");
  const data = useApi<Overview>(`/api/analytics/overview?days=${days}`);
  const aiStatus = useApi<{ enabled: boolean }>("/api/ai/status");
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function report() {
    setMsg(null);
    try {
      await api(`/api/analytics/ai-report?days=${Math.min(Number(days), 90)}`, { method: "POST" });
      setMsg({ tone: "success", text: "Femi (Analytics Analyst) is reading your numbers. The report will be in Tasks in a minute or two." });
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not start the report." });
    }
  }

  if (data.error) return <Alert tone="error">{data.error}</Alert>;
  if (!data.data) return <PageSpinner />;
  const d = data.data;
  const wonValue = Object.entries(d.leads.won_value).map(([c, v]) => `${c} ${Number(v).toLocaleString()}`).join(" + ") || "0";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Analytics and Reports</h1>
          <p className="mt-1 text-sm text-muted">Counted from your own content, leads and AI work. Nothing here is estimated.</p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <SelectField label="Period" value={days} onChange={(e) => setDays(e.target.value)} options={PERIODS} />
          {canExport && (
            <a href={`/api/analytics/export.csv?days=${days}`} className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 px-4 text-sm font-medium hover:bg-slate-50">
              Export CSV
            </a>
          )}
        </div>
      </div>
      {msg && (
        <Alert tone={msg.tone}>
          {msg.text}{" "}
          {msg.tone === "success" && (
            <Link href="/tasks" className="font-semibold underline">
              Open Tasks
            </Link>
          )}
        </Alert>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="New leads" value={d.leads.new.toLocaleString()} />
        <Stat label="Won" value={d.leads.won.toLocaleString()} note={d.leads.win_rate_percent === null ? "No closed leads yet" : `Win rate ${d.leads.win_rate_percent}%`} />
        <Stat label="Value won" value={wonValue} note={d.leads.avg_days_to_win === null ? undefined : `${d.leads.avg_days_to_win} days to win on average`} />
        <Stat label="Content published" value={d.content.published.toLocaleString()} note={`${d.content.waiting_for_approval} waiting for approval`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Leads per week">
          <WeeklyColumns label="New leads" points={d.weekly.map((w) => ({ week: w.week, value: w.leads }))} />
        </Card>
        <Card title="Content published per week">
          <WeeklyColumns label="Published" points={d.weekly.map((w) => ({ week: w.week, value: w.published }))} />
        </Card>
        <Card title="Where new leads came from">
          <BarList rows={d.leads.by_source.map((x) => ({ label: SOURCE_LABEL[x.source] ?? x.source, value: x.leads }))} empty="No new leads in this period." />
        </Card>
        <Card title="Pipeline right now">
          <BarList rows={STAGES.map((s) => ({ label: s.label, value: d.leads.by_stage[s.value] ?? 0 }))} empty="No leads yet." />
        </Card>
        <Card title="Published by channel">
          <BarList rows={d.content.published_by_channel.map((x) => ({ label: humanKey(x.channel), value: x.published }))} empty="Nothing published in this period." />
          <p className="mt-3 text-xs text-muted">
            Automatic posts: {d.content.auto_posts_ok} sent, {d.content.auto_posts_failed} failed.
            {d.content.avg_hours_to_approve !== null && ` Approval takes ${d.content.avg_hours_to_approve} hours on average.`}
          </p>
        </Card>
        <Card title="AI team">
          <BarList rows={d.ai.by_employee.map((x) => ({ label: humanKey(x.employee), value: x.tasks }))} empty="No AI work in this period." />
          <p className="mt-3 text-xs text-muted">
            {d.ai.tasks_done} tasks done · AI cost this period ${Number(d.ai.cost_usd_this_period).toFixed(2)} · this month ${Number(d.ai.org_spent_this_month_usd).toFixed(2)} of ${Number(d.ai.org_budget_usd).toFixed(2)}
          </p>
        </Card>
      </div>

      {canEdit && (
        <Card title="Monthly report from your AI Analyst" description="Femi reads these real numbers (plus the ones you type in below) and explains what is working and what to do next.">
          <Button onClick={report} disabled={!aiStatus.data?.enabled}>
            Write my report
          </Button>
          {aiStatus.data && !aiStatus.data.enabled && <p className="mt-2 text-xs text-muted">AI is not set up yet.</p>}
        </Card>
      )}

      <ChannelNumbers canEdit={canEdit} />
    </div>
  );
}
