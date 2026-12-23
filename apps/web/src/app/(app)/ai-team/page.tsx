"use client";

import Link from "next/link";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { PageSpinner } from "@/components/ui/Spinner";
import type { AIEmployee } from "@/lib/aiTypes";
import { useApi } from "@/lib/useApi";

export default function AITeamPage() {
  const team = useApi<AIEmployee[]>("/api/ai/employees");
  const status = useApi<{ enabled: boolean }>("/api/ai/status");
  if (team.error) return <Alert tone="error">{team.error}</Alert>;
  if (!team.data) return <PageSpinner />;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">AI Employees</h1>
        <p className="mt-1 text-sm text-muted">Your AI marketing team. They draft the work; you review and decide.</p>
      </div>
      {status.data && !status.data.enabled && <Alert tone="info">AI is not set up yet. The account owner needs to add an AI key.</Alert>}
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {team.data.map((e) => (
          <li key={e.code}>
            <Link
              href={`/ai-team/${e.code}`}
              className={`flex h-full flex-col gap-2 rounded-xl border bg-surface p-4 transition-colors hover:border-brand-500 ${e.code === "director" ? "border-brand-300" : "border-slate-200"}`}
            >
              <div className="flex items-center gap-3">
                <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand-50 font-semibold text-brand-300">
                  {e.name[0]}
                </span>
                <span className="min-w-0">
                  <span className="block font-semibold">{e.title}</span>
                  <span className="block text-xs text-muted">{e.name}</span>
                </span>
              </div>
              <p className="text-sm text-slate-700">{e.summary}</p>
              <div className="mt-auto flex flex-wrap gap-1 pt-1">
                {!e.enabled && <Badge tone="neutral">Switched off</Badge>}
                <Badge tone="brand">{e.tasks.length} {e.tasks.length === 1 ? "skill" : "skills"}</Badge>
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
