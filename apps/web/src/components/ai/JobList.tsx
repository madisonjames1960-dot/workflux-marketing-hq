"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ApiError, api } from "@/lib/api";
import { STATUS_LABEL, humanKey, isActive, type AIJob } from "@/lib/aiTypes";

import { WorkView } from "./WorkView";

const POLL_MS = 3000;

const CONTENT_TASKS = new Set([
  "social_media.social_posts",
  "social_media.content_calendar",
  "content_writer.blog_post",
  "content_writer.content_ideas",
  "ads.ad_copy",
  "email_whatsapp.email_campaign",
  "email_whatsapp.whatsapp_broadcast",
  "designer.creative_brief",
  "crm.follow_up_messages",
  "brand_manager.brand_check",
  "digital_supervisor.customer_warning",
]);

export function SaveButtons({ job }: { job: AIJob }) {
  const [state, setState] = useState<{ tone: "success" | "error"; text: string; href?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const key = `${job.employee}.${job.task_type}`;
  const isPlan = key === "director.marketing_plan";
  if (!isPlan && !CONTENT_TASKS.has(key)) return null;

  async function save() {
    setBusy(true);
    try {
      if (isPlan) {
        await api(`/api/plans/from-ai/${job.id}`, { method: "POST", body: { title: `Plan from ${new Date(job.created_at).toLocaleDateString()}` } });
        setState({ tone: "success", text: "Saved to Marketing Strategy.", href: "/strategy" });
      } else {
        const items = await api<unknown[]>(`/api/content/from-ai/${job.id}`, { method: "POST", body: {} });
        setState({ tone: "success", text: `${items.length} draft${items.length === 1 ? "" : "s"} saved to the Content Studio.`, href: "/content" });
      }
    } catch (e) {
      setState({ tone: "error", text: e instanceof ApiError ? e.message : "Could not save." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-4 flex flex-col gap-2">
      {state ? (
        <Alert tone={state.tone}>
          {state.text}{" "}
          {state.href && (
            <a href={state.href} className="font-semibold underline">
              Open
            </a>
          )}
        </Alert>
      ) : (
        <Button variant="secondary" loading={busy} onClick={save}>
          {isPlan ? "Save as plan" : "Save to Content Studio"}
        </Button>
      )}
    </div>
  );
}

/** A live list of AI work. Polls while anything is still waiting or running. */
export function JobList({ query, refreshKey, canCancel, empty }: { query: string; refreshKey?: number; canCancel: boolean; empty: string }) {
  const [items, setItems] = useState<AIJob[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    try {
      const list = await api<AIJob[]>(`/api/ai/jobs?${query}`);
      if (!alive.current) return;
      setItems(list);
      setError(null);
      if (list.some(isActive)) timer.current = setTimeout(load, POLL_MS);
    } catch (e) {
      if (alive.current) setError(e instanceof ApiError ? e.message : "Could not load the work.");
    }
  }, [query]);

  useEffect(() => {
    alive.current = true;
    load();
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load, refreshKey]);

  async function cancel(id: string) {
    await api(`/api/ai/jobs/${id}/cancel`, { method: "POST" }).catch(() => undefined);
    load();
  }

  if (error) return <Alert tone="error">{error}</Alert>;
  if (!items) return <p className="text-sm text-muted">Loading…</p>;
  if (!items.length) return <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">{empty}</p>;
  return (
    <ul className="flex flex-col gap-3">
      {items.map((j) => {
        const st = STATUS_LABEL[j.status];
        const isOpen = open === j.id;
        const finished = j.status === "succeeded" || j.status === "failed";
        const topic = j.input?.inputs ? Object.values(j.input.inputs).find((v) => typeof v === "string") : undefined;
        return (
          <li key={j.id} className="rounded-xl border border-slate-200 bg-surface" data-testid="ai-job">
            <button
              type="button"
              onClick={() => setOpen(isOpen ? null : j.id)}
              aria-expanded={isOpen}
              disabled={!finished}
              className="flex w-full flex-col gap-2 p-4 text-left sm:flex-row sm:items-center sm:justify-between"
            >
              <span className="min-w-0">
                <span className="block font-medium">
                  {j.employee ? humanKey(j.employee) : "Brand Manager"} · {humanKey(j.task_type ?? j.kind)}
                </span>
                {topic !== undefined && <span className="block truncate text-sm text-muted">{String(topic)}</span>}
                <span className="block text-xs text-muted">{new Date(j.created_at).toLocaleString()}</span>
              </span>
              <span className="flex shrink-0 items-center gap-2">
                <Badge tone={st.tone}>{st.text}</Badge>
                {finished && <span className="text-sm text-brand-400">{isOpen ? "Hide" : "Open"}</span>}
              </span>
            </button>
            {isActive(j) && canCancel && (
              <div className="px-4 pb-3">
                <Button variant="ghost" onClick={() => cancel(j.id)}>
                  Cancel
                </Button>
              </div>
            )}
            {isOpen && (
              <div className="border-t border-slate-100 p-4">
                {j.status === "failed" ? <Alert tone="error">{j.error ?? "This task failed."}</Alert> : j.output && <WorkView output={j.output} />}
                {j.status === "succeeded" && canCancel && <SaveButtons job={j} />}
                {j.status === "succeeded" && (
                  <p className="mt-4 text-xs text-muted">This is AI draft work. Save it to the Content Studio to edit it and send it for approval.</p>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
