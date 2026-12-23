"use client";

import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { ApiError, api } from "@/lib/api";
import type { AIJob } from "@/lib/aiTypes";
import type { Channel } from "@/lib/messagingTypes";

const POLL_MS = 2500;
const GIVE_UP_MS = 3 * 60_000;

type Picked = { subject?: string; body: string };

function options(channel: Channel, out: Record<string, unknown>): { subjects: string[]; bodies: string[] } {
  const strings = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  if (channel === "sms") return { subjects: [], bodies: strings(out.messages) };
  const body = typeof out.body === "string" ? out.body : "";
  const cta = typeof out.call_to_action === "string" && out.call_to_action ? `\n\n${out.call_to_action}` : "";
  return { subjects: strings(out.subject_lines), bodies: body ? [body + cta] : [] };
}

/** "Write with AI": Bola, the Email & WhatsApp Marketer, drafts it. Nothing is sent. */
export function AiWriter({ channel, onUse }: { channel: Channel; onUse: (p: Picked) => void }) {
  const [open, setOpen] = useState(false);
  const [topic, setTopic] = useState("");
  const [goal, setGoal] = useState("");
  const [job, setJob] = useState<AIJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [subject, setSubject] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const started = useRef(0);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  function poll(id: string) {
    timer.current = setTimeout(async () => {
      try {
        const j = await api<AIJob>(`/api/ai/jobs/${id}`);
        setJob(j);
        if ((j.status === "queued" || j.status === "running") && Date.now() - started.current < GIVE_UP_MS) poll(id);
        else if (j.status === "queued" || j.status === "running") setError("This is taking long. Check Tasks later for the result.");
      } catch {
        poll(id);
      }
    }, POLL_MS);
  }

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setJob(null);
    try {
      const inputs: Record<string, string> = { topic: topic.trim() };
      if (goal.trim()) inputs.goal = goal.trim();
      const j = await api<AIJob>("/api/ai/employees/email_whatsapp/tasks", {
        method: "POST",
        body: { task: channel === "sms" ? "sms_campaign" : "email_campaign", inputs },
      });
      setJob(j);
      started.current = Date.now();
      poll(j.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start.");
    }
  }

  if (!open)
    return (
      <Button type="button" variant="secondary" onClick={() => setOpen(true)}>
        ✨ Write with AI
      </Button>
    );

  const working = job && (job.status === "queued" || job.status === "running");
  const got = job?.status === "succeeded" && job.output ? options(channel, job.output) : null;
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-brand-100 bg-brand-50 p-4">
      <p className="text-sm font-medium">Bola, your Email &amp; WhatsApp Marketer, will write a draft. You choose what to keep.</p>
      <form onSubmit={start} className="flex flex-col gap-3">
        <TextField label="What is it about?" required maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. 20% off jollof trays this weekend" />
        <TextField label="Goal (optional)" maxLength={200} value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="e.g. more weekend orders" />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={Boolean(working)} disabled={!topic.trim()}>
            {job ? "Write again" : "Write it"}
          </Button>
          <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
            Close
          </Button>
        </div>
      </form>
      {error && <Alert tone="error">{error}</Alert>}
      {working && <p className="text-sm text-muted">Bola is writing… (usually under a minute)</p>}
      {job?.status === "failed" && <Alert tone="error">{job.error ?? "The AI could not write it this time."}</Alert>}
      {got && (
        <div className="flex flex-col gap-3" data-testid="ai-options">
          {got.subjects.length > 0 && (
            <fieldset className="flex flex-col gap-1">
              <legend className="text-sm font-medium">Pick a subject line</legend>
              {got.subjects.map((s, i) => (
                <label key={i} className="flex items-start gap-2 text-sm">
                  <input type="radio" name="ai-subject" className="mt-1" checked={subject === i} onChange={() => setSubject(i)} />
                  <span>{s}</span>
                </label>
              ))}
            </fieldset>
          )}
          {got.bodies.map((b, i) => (
            <div key={i} className="rounded-lg border border-slate-200 bg-surface p-3">
              <p className="whitespace-pre-wrap break-words text-sm">{b}</p>
              <Button
                type="button"
                variant="secondary"
                className="mt-2"
                onClick={() => {
                  onUse({ subject: got.subjects[subject], body: b });
                  setOpen(false);
                }}
              >
                Use this
              </Button>
            </div>
          ))}
          {got.bodies.length === 0 && <Alert tone="info">The AI answer was empty. Try again with more detail.</Alert>}
        </div>
      )}
    </div>
  );
}
