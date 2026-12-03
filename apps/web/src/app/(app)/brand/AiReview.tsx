"use client";

import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ApiError, api } from "@/lib/api";

export type Review = {
  tagline_options: string[];
  mission: string;
  positioning: string;
  values: string[];
  tone_do: string[];
  tone_dont: string[];
  missing_information: string[];
  summary: string;
};
type Job = { id: string; status: "queued" | "running" | "succeeded" | "failed" | "cancelled"; output: Review | null; error: string | null };
type Apply = (field: "tagline" | "mission" | "positioning" | "values" | "tone_do" | "tone_dont", value: string | string[]) => void;

const POLL_MS = 2500;
const MAX_WAIT_MS = 4 * 60 * 1000;

/** Brand Manager AI: asks for a review in the background, shows suggestions to accept one by one. */
export function AiReview({ onApply }: { onApply: Apply }) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [focus, setFocus] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [used, setUsed] = useState<Set<string>>(new Set());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const started = useRef(0);

  useEffect(() => {
    api<{ enabled: boolean }>("/api/ai/status").then((s) => setEnabled(s.enabled)).catch(() => setEnabled(false));
    // Show the latest finished review, or keep watching one still running.
    api<Job[]>("/api/ai/jobs?kind=brand_review")
      .then((list) => {
        const latest = list[0];
        if (latest && latest.status !== "cancelled") {
          setJob(latest);
          if (latest.status === "queued" || latest.status === "running") poll(latest.id);
        }
      })
      .catch(() => undefined);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function poll(id: string) {
    started.current = started.current || Date.now();
    timer.current = setTimeout(async () => {
      try {
        const j = await api<Job>(`/api/ai/jobs/${id}`);
        setJob(j);
        if ((j.status === "queued" || j.status === "running") && Date.now() - started.current < MAX_WAIT_MS) poll(id);
        else if (j.status === "queued" || j.status === "running") setError("This is taking longer than usual. Check back in a few minutes.");
      } catch {
        poll(id);
      }
    }, POLL_MS);
  }

  async function start() {
    setError(null);
    setUsed(new Set());
    started.current = Date.now();
    try {
      const j = await api<Job>("/api/ai/brand-review", { method: "POST", body: { focus: focus.trim() } });
      setJob(j);
      poll(j.id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the review.");
    }
  }

  async function cancel() {
    if (!job) return;
    if (timer.current) clearTimeout(timer.current);
    await api(`/api/ai/jobs/${job.id}/cancel`, { method: "POST" }).catch(() => undefined);
    setJob(null);
  }

  function use(key: string, field: Parameters<Apply>[0], value: string | string[]) {
    onApply(field, value);
    setUsed((u) => new Set(u).add(key));
  }

  if (enabled === null) return null;
  const busy = job?.status === "queued" || job?.status === "running";
  const r = job?.status === "succeeded" ? job.output : null;
  const UseBtn = ({ k, field, value }: { k: string; field: Parameters<Apply>[0]; value: string | string[] }) =>
    used.has(k) ? (
      <span className="text-xs font-semibold text-green-700">Added ✓</span>
    ) : (
      <Button variant="ghost" onClick={() => use(k, field, value)}>
        Use this
      </Button>
    );

  return (
    <Card title="Ask your AI Brand Manager" description="Get suggestions based on your business profile and approved knowledge. Nothing changes until you choose “Use this” and save.">
      {!enabled ? (
        <Alert tone="info">AI is not set up yet. The account owner needs to add an AI key.</Alert>
      ) : (
        <div className="flex flex-col gap-4">
          {error && <Alert tone="error">{error}</Alert>}
          {!busy && (
            <div className="flex flex-col gap-2 sm:flex-row">
              <label htmlFor="ai-focus" className="sr-only">
                Anything to focus on (optional)
              </label>
              <input
                id="ai-focus"
                value={focus}
                maxLength={500}
                onChange={(e) => setFocus(e.target.value)}
                placeholder="Anything to focus on? (optional) e.g. sound more premium"
                className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-300 px-3 text-base sm:text-sm"
              />
              <Button type="button" onClick={start}>
                {r ? "Ask again" : "Get AI suggestions"}
              </Button>
            </div>
          )}
          {busy && (
            <div className="flex items-center justify-between gap-3 rounded-lg bg-brand-50 p-3 text-sm" role="status">
              <span>Your Brand Manager is working on it… (usually under a minute)</span>
              <Button variant="ghost" onClick={cancel}>
                Cancel
              </Button>
            </div>
          )}
          {job?.status === "failed" && <Alert tone="error">{job.error ?? "The review failed. Please try again."}</Alert>}
          {r && (
            <div className="flex flex-col gap-4 text-sm">
              {r.summary && <p className="rounded-lg bg-slate-50 p-3">{r.summary}</p>}
              {r.tagline_options.length > 0 && (
                <div>
                  <p className="mb-1 font-medium">Tagline ideas</p>
                  <ul className="flex flex-col gap-1">
                    {r.tagline_options.map((t, i) => (
                      <li key={t} className="flex items-center justify-between gap-2">
                        <span>“{t}”</span>
                        <UseBtn k={`tag${i}`} field="tagline" value={t} />
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {(["mission", "positioning"] as const).map((f) =>
                r[f] ? (
                  <div key={f} className="flex items-start justify-between gap-2">
                    <p>
                      <span className="font-medium">{f === "mission" ? "Mission" : "What makes you different"}: </span>
                      {r[f]}
                    </p>
                    <UseBtn k={f} field={f} value={r[f]} />
                  </div>
                ) : null,
              )}
              {(["values", "tone_do", "tone_dont"] as const).map((f) =>
                r[f].length ? (
                  <div key={f} className="flex items-start justify-between gap-2">
                    <p>
                      <span className="font-medium">{{ values: "Values", tone_do: "Always", tone_dont: "Never" }[f]}: </span>
                      {r[f].join(" · ")}
                    </p>
                    <UseBtn k={f} field={f} value={r[f]} />
                  </div>
                ) : null,
              )}
              {r.missing_information.length > 0 && (
                <Alert tone="warning">To get better results, add: {r.missing_information.join("; ")}.</Alert>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
