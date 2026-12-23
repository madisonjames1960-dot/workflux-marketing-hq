"use client";

import Link from "next/link";
import { useState } from "react";

import { WorkView } from "@/components/ai/WorkView";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useRoles, type Plan } from "@/lib/contentTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

const TONE = { active: "green", draft: "neutral", archived: "neutral" } as const;
const LABEL = { active: "Active plan", draft: "Draft", archived: "Archived" } as const;

export default function StrategyPage() {
  const { session } = useSession();
  const { canApprove } = useRoles(session?.organizations.find((o) => o.id === session.current_organization_id)?.role);
  const plans = useApi<Plan[]>("/api/plans");
  const [open, setOpen] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function setStatus(p: Plan, status: Plan["status"]) {
    try {
      await api(`/api/plans/${p.id}`, { method: "PATCH", body: { status } });
      setMessage({ tone: "success", text: status === "active" ? `“${p.title}” is now your active plan.` : "Saved." });
      plans.reload();
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Could not save." });
    }
  }

  if (plans.error) return <Alert tone="error">{plans.error}</Alert>;
  if (!plans.data) return <PageSpinner />;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Marketing Strategy</h1>
        <p className="mt-1 text-sm text-muted">Your marketing plans. One plan is active at a time.</p>
      </div>
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      <Card title="Get a plan from your Marketing Director" description="Ade writes a monthly plan and hands tasks to the team. Then choose “Save as plan” on the result.">
        <Link href="/ai-team/director" className="inline-flex min-h-11 items-center rounded-lg bg-brand-500 px-4 text-sm font-semibold text-white">
          Ask the Marketing Director
        </Link>
      </Card>
      {plans.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">No plans saved yet.</p>
      ) : (
        <ul className="flex flex-col gap-4">
          {plans.data.map((p) => (
            <li key={p.id} className="rounded-xl border border-slate-200 bg-surface p-4">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <p className="font-semibold">{p.title}</p>
                  <p className="text-xs text-muted">{p.period_start ? `From ${p.period_start}` : `Saved ${new Date(p.created_at).toLocaleDateString()}`}</p>
                </div>
                <Badge tone={TONE[p.status]}>{LABEL[p.status]}</Badge>
              </div>
              {p.summary && <p className="mt-3 whitespace-pre-wrap text-sm">{p.summary}</p>}
              <div className="mt-3 flex flex-wrap gap-2">
                <Button variant="ghost" onClick={() => setOpen(open === p.id ? null : p.id)} aria-expanded={open === p.id}>
                  {open === p.id ? "Hide details" : "Show details"}
                </Button>
                {canApprove && p.status !== "active" && (
                  <Button variant="secondary" onClick={() => setStatus(p, "active")}>
                    Make active
                  </Button>
                )}
                {canApprove && p.status !== "archived" && (
                  <Button variant="ghost" onClick={() => setStatus(p, "archived")}>
                    Archive
                  </Button>
                )}
              </div>
              {open === p.id && (
                <div className="mt-4 border-t border-slate-100 pt-4">
                  <WorkView output={p.data} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
