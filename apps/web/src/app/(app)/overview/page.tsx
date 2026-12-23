"use client";

import Link from "next/link";

import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { useSession } from "@/lib/session";
import type { BusinessProfile } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function OverviewPage() {
  const { session } = useSession();
  const first = session?.user.full_name.split(" ")[0];
  const profile = useApi<BusinessProfile>("/api/business-profile");
  const p = profile.data;
  const threats = useApi<{ open_by_risk: Record<string, number>; enabled: boolean }>("/api/brand-protection/summary");
  const highThreats = threats.data?.open_by_risk.high ?? 0;
  const ai = useApi<{ enabled: boolean; spent_usd: string; budget_usd: string }>("/api/ai/status");
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Welcome, {first}</h1>
        <p className="mt-1 text-sm text-muted">This is where your marketing performance will appear.</p>
      </div>
      {highThreats > 0 && (
        <Alert tone="error">
          Your Digital Supervisor found {highThreats} high-risk fake {highThreats === 1 ? "copy" : "copies"} of your business.{" "}
          <Link href="/brand-protection" className="font-semibold underline">
            Review now
          </Link>
        </Alert>
      )}
      {p && !p.onboarding_completed_at && (
        <Card title="Get started" description={`Your business profile is ${p.progress_percent}% complete.`}>
          <div className="mb-3 h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={p.progress_percent} aria-valuemin={0} aria-valuemax={100} aria-label="Profile progress">
            <div className="h-full bg-brand-500" style={{ width: `${p.progress_percent}%` }} />
          </div>
          <ul className="mb-4 flex flex-col gap-1.5">
            {p.checklist.map((c) => (
              <li key={c.key} className="flex items-center gap-2 text-sm">
                <span aria-hidden className={c.done ? "text-green-600" : "text-slate-400"}>{c.done ? "✓" : "○"}</span>
                <span className={c.done ? "" : "text-muted"}>{c.label}</span>
                <span className="sr-only">{c.done ? "done" : "not done"}</span>
              </li>
            ))}
          </ul>
          <Link href="/onboarding" className="inline-flex min-h-11 items-center rounded-lg bg-brand-500 px-4 text-sm font-semibold text-white">
            {p.progress_percent > 0 ? "Continue onboarding" : "Start onboarding"}
          </Link>
        </Card>
      )}
      {p?.onboarding_completed_at && (
        <Card title="Brand Centre" description="Your brand, logo, files and knowledge for the AI team.">
          <Link href="/brand" className="text-sm font-medium text-brand-400 hover:underline">
            Open Brand Centre →
          </Link>
        </Card>
      )}
      {ai.data?.enabled && (
        <Card title="AI use this month" description="Your organisation's monthly AI allowance.">
          {(() => {
            const spent = Number(ai.data.spent_usd);
            const budget = Math.max(0.01, Number(ai.data.budget_usd));
            const pct = Math.min(100, Math.round((100 * spent) / budget));
            return (
              <>
                <p className="text-sm">
                  <strong>${spent.toFixed(2)}</strong> of ${Number(ai.data.budget_usd).toFixed(2)} used ({pct}%)
                </p>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-label="AI allowance used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
                  <div className="h-full bg-brand-500" style={{ width: `${pct}%` }} />
                </div>
              </>
            );
          })()}
        </Card>
      )}
      <Alert tone="info">
        Your AI marketing employees arrive in the next stages. They will use your business profile, brand and approved knowledge.
      </Alert>
      <div className="grid gap-4 sm:grid-cols-2">
        <Card title="Your team" description="Invite colleagues and choose what they can do.">
          <Link href="/team" className="text-sm font-medium text-brand-400 hover:underline">
            Manage team →
          </Link>
        </Card>
        <Card
          title="Account security"
          description={session?.mfa_enabled ? "Two-step login is on." : "Protect your account with two-step login."}
        >
          <Link href="/settings/security" className="text-sm font-medium text-brand-400 hover:underline">
            {session?.mfa_enabled ? "View security settings →" : "Turn on two-step login →"}
          </Link>
        </Card>
      </div>
    </div>
  );
}
