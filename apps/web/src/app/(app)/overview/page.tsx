"use client";

import Link from "next/link";

import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { useSession } from "@/lib/session";

export default function OverviewPage() {
  const { session } = useSession();
  const first = session?.user.full_name.split(" ")[0];
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Welcome, {first}</h1>
        <p className="mt-1 text-sm text-muted">This is where your marketing performance will appear.</p>
      </div>
      <Alert tone="info">
        Workflux Marketing HQ is being built in stages. Your account, team and security are ready now.
        Business onboarding and your Brand Centre come next, followed by your AI marketing employees.
      </Alert>
      <div className="grid gap-4 sm:grid-cols-2">
        <Card title="Your team" description="Invite colleagues and choose what they can do.">
          <Link href="/team" className="text-sm font-medium text-brand-600 hover:underline">
            Manage team →
          </Link>
        </Card>
        <Card
          title="Account security"
          description={session?.mfa_enabled ? "Two-step login is on." : "Protect your account with two-step login."}
        >
          <Link href="/settings/security" className="text-sm font-medium text-brand-600 hover:underline">
            {session?.mfa_enabled ? "View security settings →" : "Turn on two-step login →"}
          </Link>
        </Card>
      </div>
    </div>
  );
}
