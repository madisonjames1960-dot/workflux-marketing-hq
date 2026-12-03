"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { StatusBadge } from "@/components/content/StatusBadge";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { PageSpinner } from "@/components/ui/Spinner";
import { KIND_LABEL, useRoles, type Campaign, type ContentItem } from "@/lib/contentTypes";
import { useSession } from "@/lib/session";
import type { Catalog } from "@/lib/types";
import { useApi } from "@/lib/useApi";

import { CampaignForm } from "../CampaignForm";

export default function CampaignPage() {
  const { id } = useParams<{ id: string }>();
  const { session } = useSession();
  const { canCreate } = useRoles(session?.organizations.find((o) => o.id === session.current_organization_id)?.role);
  const list = useApi<Campaign[]>("/api/campaigns");
  const catalog = useApi<Catalog>("/api/onboarding/catalog");
  const content = useApi<ContentItem[]>(`/api/content?campaign=${id}`);
  if (list.error) return <Alert tone="error">{list.error}</Alert>;
  if (!list.data || !catalog.data) return <PageSpinner />;
  const c = list.data.find((x) => x.id === id);
  if (!c) return <Alert tone="error">Campaign not found.</Alert>;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/campaigns" className="text-sm text-brand-600 hover:underline">
          ← Campaigns
        </Link>
        <h1 className="mt-2 text-2xl font-semibold">{c.name}</h1>
      </div>
      <Card title="Content in this campaign">
        {!content.data ? (
          <PageSpinner />
        ) : content.data.length === 0 ? (
          <p className="text-sm text-muted">No content yet. In the Content Studio, pick this campaign when you create or edit content.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {content.data.map((i) => (
              <li key={i.id}>
                <Link href={`/content/${i.id}`} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 hover:border-brand-500">
                  <span className="min-w-0 truncate text-sm">
                    {i.title} <span className="text-muted">· {KIND_LABEL[i.kind]}</span>
                  </span>
                  <StatusBadge status={i.status} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {canCreate && (
        <Card title="Campaign details">
          <CampaignForm key={c.id + c.status + c.name} catalog={catalog.data} campaign={c} onSaved={() => list.reload()} />
        </Card>
      )}
    </div>
  );
}
