"use client";

import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { KIND_LABEL, fmtDateTime, useRoles, type ContentItem } from "@/lib/contentTypes";
import { CHANNEL_LABEL, type Campaign } from "@/lib/messagingTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

export default function ApprovalsPage() {
  const { session } = useSession();
  const { canApprove } = useRoles(session?.organizations.find((o) => o.id === session.current_organization_id)?.role);
  const items = useApi<ContentItem[]>("/api/content?status=in_review");
  const campaigns = useApi<Campaign[]>("/api/messaging/campaigns?status=in_review");
  const [comments, setComments] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function decide(id: string, action: "approve" | "request_changes") {
    setBusy(id + action);
    setMessage(null);
    try {
      await api(`/api/content/${id}/action`, { method: "POST", body: { action, comment: comments[id] ?? "" } });
      setMessage({ tone: "success", text: action === "approve" ? "Approved." : "Changes requested." });
      await items.reload();
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Approvals</h1>
        <p className="mt-1 text-sm text-muted">Content waiting for a decision. Nothing goes out without approval.</p>
      </div>
      {!canApprove && <Alert tone="info">Only owners and admins can approve. You can see what is waiting.</Alert>}
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      {campaigns.data && campaigns.data.length > 0 && (
        <section className="flex flex-col gap-2" aria-labelledby="campaigns-waiting">
          <h2 id="campaigns-waiting" className="text-lg font-semibold">
            Email &amp; SMS campaigns
          </h2>
          <ul className="flex flex-col gap-2">
            {campaigns.data.map((c) => (
              <li key={c.id} className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-surface p-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="truncate font-semibold">{c.name}</p>
                  <p className="text-xs text-muted">
                    {CHANNEL_LABEL[c.channel]} · {c.audience_name ?? "no audience"} · updated {fmtDateTime(c.updated_at)}
                  </p>
                </div>
                <Link href={`/messaging/campaigns/${c.id}`} className="inline-flex min-h-11 items-center justify-center rounded-lg bg-brand-500 px-4 text-sm font-semibold text-white hover:bg-brand-600">
                  {canApprove ? "Review" : "View"}
                </Link>
              </li>
            ))}
          </ul>
          <h2 className="mt-4 text-lg font-semibold">Content</h2>
        </section>
      )}
      {items.error && <Alert tone="error">{items.error}</Alert>}
      {!items.data ? (
        <PageSpinner />
      ) : items.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">Nothing is waiting for approval.</p>
      ) : (
        <ul className="flex flex-col gap-4">
          {items.data.map((i) => (
            <li key={i.id} className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-surface p-4">
              <div>
                <Link href={`/content/${i.id}`} className="font-semibold text-brand-300 hover:underline">
                  {i.title}
                </Link>
                <p className="text-xs text-muted">
                  {KIND_LABEL[i.kind]}
                  {i.channel ? ` · ${i.channel}` : ""} · updated {fmtDateTime(i.updated_at)}
                </p>
              </div>
              <p className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-sm">{i.body}</p>
              {canApprove && (
                <div className="flex flex-col gap-2">
                  <label className="sr-only" htmlFor={`c-${i.id}`}>
                    What should change?
                  </label>
                  <input
                    id={`c-${i.id}`}
                    value={comments[i.id] ?? ""}
                    maxLength={2000}
                    onChange={(e) => setComments({ ...comments, [i.id]: e.target.value })}
                    placeholder="What should change? (only needed to request changes)"
                    className="min-h-11 rounded-lg border border-slate-300 px-3 text-base sm:text-sm"
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button loading={busy === i.id + "approve"} disabled={!!busy} onClick={() => decide(i.id, "approve")}>
                      Approve
                    </Button>
                    <Button variant="secondary" loading={busy === i.id + "request_changes"} disabled={!!busy || !(comments[i.id] ?? "").trim()} onClick={() => decide(i.id, "request_changes")}>
                      Request changes
                    </Button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
