"use client";

import Link from "next/link";

import { StatusBadge } from "@/components/content/StatusBadge";
import { SocialProfiles } from "@/components/social/SocialProfiles";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { PageSpinner } from "@/components/ui/Spinner";
import { fmtDateTime, type ContentItem } from "@/lib/contentTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Attempt = { content_item_id: string; account_id: string | null; status: "ok" | "error"; external_id: string | null; error: string | null; created_at: string };

export default function SocialPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const scheduled = useApi<ContentItem[]>("/api/content?status=scheduled");
  const published = useApi<ContentItem[]>("/api/content?status=published&limit=20");
  const attempts = useApi<Attempt[]>("/api/integrations/attempts?limit=30");
  const integ = useApi<{ accounts: { id: string; name: string }[] }>("/api/integrations");
  const names = Object.fromEntries((integ.data?.accounts ?? []).map((a) => [a.id, a.name]));
  if (scheduled.error) return <Alert tone="error">{scheduled.error}</Alert>;
  if (!scheduled.data || !published.data) return <PageSpinner />;
  const list = (items: ContentItem[], empty: string) =>
    items.length === 0 ? (
      <p className="text-sm text-muted">{empty}</p>
    ) : (
      <ul className="flex flex-col gap-2">
        {items.map((i) => (
          <li key={i.id}>
            <Link href={`/content/${i.id}`} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 hover:border-brand-500">
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium">{i.title}</span>
                <span className="block text-xs text-muted">
                  {fmtDateTime(i.scheduled_for ?? i.published_at)} · {i.publish_account_id ? `auto: ${names[i.publish_account_id] ?? "connection"}` : "post by hand"}
                </span>
              </span>
              <StatusBadge status={i.status} />
            </Link>
          </li>
        ))}
      </ul>
    );
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Social Media</h1>
        <p className="mt-1 text-sm text-muted">What is going out, what went out, and how each post went.</p>
      </div>
      {integ.data && integ.data.accounts.length === 0 && (
        <Alert tone="info">
          Nothing is connected, so posts are not sent automatically. <Link href="/integrations" className="font-semibold underline">Connect an account</Link>
        </Alert>
      )}
      <SocialProfiles canManage={role === "owner" || role === "admin"} />
      <Card title="Coming up">{list(scheduled.data, "Nothing scheduled.")}</Card>
      <Card title="Recently published">{list(published.data, "Nothing published yet.")}</Card>
      <Card title="Posting log">
        {!attempts.data || attempts.data.length === 0 ? (
          <p className="text-sm text-muted">No automatic posts yet.</p>
        ) : (
          <ul className="flex flex-col gap-2 text-sm">
            {attempts.data.map((a, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2">
                <Badge tone={a.status === "ok" ? "green" : "red"}>{a.status === "ok" ? "Posted" : "Failed"}</Badge>
                <span className="text-muted">{fmtDateTime(a.created_at)}</span>
                <span>{a.account_id ? names[a.account_id] ?? "connection" : "removed connection"}</span>
                {a.error && <span className="text-red-700">— {a.error}</span>}
                <Link href={`/content/${a.content_item_id}`} className="text-brand-400 hover:underline">
                  open
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
