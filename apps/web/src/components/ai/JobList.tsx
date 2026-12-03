"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ApiError, api } from "@/lib/api";
import { STATUS_LABEL, humanKey, isActive, type AIJob } from "@/lib/aiTypes";

import { WorkView } from "./WorkView";

const POLL_MS = 3000;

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
          <li key={j.id} className="rounded-xl border border-slate-200 bg-white" data-testid="ai-job">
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
                {finished && <span className="text-sm text-brand-600">{isOpen ? "Hide" : "Open"}</span>}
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
                {j.status === "succeeded" && (
                  <p className="mt-4 text-xs text-muted">This is a draft. Review it before you use it. Approvals and publishing come in the next phase.</p>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
