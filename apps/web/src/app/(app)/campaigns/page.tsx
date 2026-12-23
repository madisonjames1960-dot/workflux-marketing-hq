"use client";

import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageSpinner } from "@/components/ui/Spinner";
import { CAMPAIGN_STATUS, useRoles, type Campaign } from "@/lib/contentTypes";
import { useSession } from "@/lib/session";
import type { Catalog } from "@/lib/types";
import { useApi } from "@/lib/useApi";

import { CampaignForm } from "./CampaignForm";

export default function CampaignsPage() {
  const { session } = useSession();
  const { canCreate } = useRoles(session?.organizations.find((o) => o.id === session.current_organization_id)?.role);
  const list = useApi<Campaign[]>("/api/campaigns");
  const catalog = useApi<Catalog>("/api/onboarding/catalog");
  const [creating, setCreating] = useState(false);
  if (list.error) return <Alert tone="error">{list.error}</Alert>;
  if (!list.data || !catalog.data) return <PageSpinner />;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Campaigns</h1>
          <p className="mt-1 text-sm text-muted">Group your content around a goal and a date range.</p>
        </div>
        {canCreate && !creating && <Button onClick={() => setCreating(true)}>New campaign</Button>}
      </div>
      {creating && (
        <Card title="New campaign">
          <CampaignForm
            catalog={catalog.data}
            onCancel={() => setCreating(false)}
            onSaved={() => {
              setCreating(false);
              list.reload();
            }}
          />
        </Card>
      )}
      {list.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">No campaigns yet.</p>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2">
          {list.data.map((c) => {
            const [label, tone] = CAMPAIGN_STATUS[c.status];
            return (
              <li key={c.id}>
                <Link href={`/campaigns/${c.id}`} className="flex h-full flex-col gap-2 rounded-xl border border-slate-200 bg-surface p-4 hover:border-brand-500">
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-semibold">{c.name}</span>
                    <Badge tone={tone}>{label}</Badge>
                  </div>
                  <span className="text-xs text-muted">
                    {c.start_date ?? "No start date"} → {c.end_date ?? "no end date"} · {c.content_count ?? 0} content
                  </span>
                  {c.description && <p className="line-clamp-2 text-sm text-slate-700">{c.description}</p>}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
