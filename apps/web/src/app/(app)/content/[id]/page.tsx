"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { StatusBadge } from "@/components/content/StatusBadge";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { HISTORY_LABEL, KINDS, fmtDateTime, toLocalInput, useRoles, type Campaign, type ContentItem, type Review } from "@/lib/contentTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Detail = { item: ContentItem; history: Review[] };

export default function ContentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { session } = useSession();
  const { canCreate, canApprove } = useRoles(session?.organizations.find((o) => o.id === session.current_organization_id)?.role);
  const detail = useApi<Detail>(`/api/content/${id}`);
  const campaigns = useApi<Campaign[]>("/api/campaigns");
  const integrations = useApi<{ accounts: { id: string; name: string; status: string; provider: string }[] }>("/api/integrations");
  const [draft, setDraft] = useState<ContentItem | null>(null);
  const [comment, setComment] = useState("");
  const [when, setWhen] = useState(toLocalInput(new Date(Date.now() + 86400000)));
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);

  useEffect(() => {
    if (detail.data) setDraft(detail.data.item);
  }, [detail.data]);

  if (detail.error) return <Alert tone="error">{detail.error}</Alert>;
  if (!detail.data || !draft) return <PageSpinner />;
  const item = detail.data.item;
  const editable = canCreate && !["published", "archived"].includes(item.status);
  const dirty = draft.title !== item.title || draft.body !== item.body || draft.notes !== item.notes || draft.kind !== item.kind || (draft.channel ?? "") !== (item.channel ?? "") || (draft.campaign_id ?? "") !== (item.campaign_id ?? "") || (draft.publish_account_id ?? "") !== (item.publish_account_id ?? "");
  const wordsChanged = draft.title !== item.title || draft.body !== item.body || draft.kind !== item.kind || (draft.channel ?? "") !== (item.channel ?? "");

  async function run(label: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(label);
    setMessage(null);
    try {
      await fn();
      await detail.reload();
      setMessage({ tone: "success", text: ok });
      setComment("");
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    } finally {
      setBusy(null);
    }
  }

  const save = () =>
    run(
      "save",
      () =>
        api(`/api/content/${id}`, {
          method: "PATCH",
          body: { title: draft.title, body: draft.body, notes: draft.notes, kind: draft.kind, channel: draft.channel?.trim() || null, campaign_id: draft.campaign_id || null, publish_account_id: draft.publish_account_id || null },
        }),
      "Saved.",
    );
  const act = (action: string, extra: Record<string, unknown> = {}, ok = "Done.") =>
    run(action, () => api(`/api/content/${id}/action`, { method: "POST", body: { action, ...extra } }), ok);

  const A = ({ action, label, variant = "secondary", extra, ok }: { action: string; label: string; variant?: "primary" | "secondary" | "ghost" | "danger"; extra?: Record<string, unknown>; ok?: string }) => (
    <Button variant={variant} loading={busy === action} disabled={!!busy || dirty} onClick={() => act(action, extra, ok)}>
      {label}
    </Button>
  );

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/content" className="text-sm text-brand-600 hover:underline">
          ← Content Studio
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="min-w-0 break-words text-2xl font-semibold">{item.title}</h1>
          <StatusBadge status={item.status} />
        </div>
        <p className="mt-1 text-xs text-muted">
          Version {item.version}
          {item.scheduled_for ? ` · scheduled for ${fmtDateTime(item.scheduled_for)}` : ""}
          {item.published_at ? ` · published ${fmtDateTime(item.published_at)}` : ""}
          {item.source_job_id ? " · drafted by your AI team" : ""}
        </p>
      </div>
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      {item.status === "changes_requested" && (
        <Alert tone="warning">Changes requested: {[...detail.data.history].reverse().find((h) => h.action === "changes_requested")?.comment}</Alert>
      )}

      <Card title="Content">
        <fieldset disabled={!editable || !!busy} className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField label="Type" value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })} options={KINDS} />
            <TextField label="Channel" maxLength={40} value={draft.channel ?? ""} onChange={(e) => setDraft({ ...draft, channel: e.target.value })} />
          </div>
          <TextField label="Title" maxLength={200} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
          <TextArea label="Text" rows={10} maxLength={20000} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
          <TextArea label="Notes for the team (not published)" rows={3} maxLength={4000} value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} />
          {campaigns.data && campaigns.data.length > 0 && (
            <SelectField
              label="Campaign"
              value={draft.campaign_id ?? ""}
              onChange={(e) => setDraft({ ...draft, campaign_id: e.target.value || null })}
              options={[{ value: "", label: "No campaign" }, ...campaigns.data.map((c) => ({ value: c.id, label: c.name }))]}
            />
          )}
          {integrations.data && integrations.data.accounts.length > 0 && (
            <SelectField
              label="Where to post it automatically"
              value={draft.publish_account_id ?? ""}
              onChange={(e) => setDraft({ ...draft, publish_account_id: e.target.value || null })}
              options={[
                { value: "", label: "Nowhere — I will post it myself" },
                ...integrations.data.accounts.filter((a) => a.status !== "disabled").map((a) => ({ value: a.id, label: `${a.name} (${a.provider === "webhook" ? "webhook" : "Facebook Page"})` })),
              ]}
            />
          )}
        </fieldset>
        {editable && dirty && (
          <div className="mt-4 flex flex-col gap-2">
            {wordsChanged && ["in_review", "approved", "scheduled"].includes(item.status) && (
              <Alert tone="warning">Saving changed words sends this back to draft. It will need approval again.</Alert>
            )}
            <div className="flex gap-2">
              <Button loading={busy === "save"} onClick={save}>
                Save changes
              </Button>
              <Button variant="ghost" onClick={() => setDraft(item)}>
                Undo
              </Button>
            </div>
          </div>
        )}
      </Card>

      {(canCreate || canApprove) && (
        <Card title="Next step" description={dirty ? "Save your changes first." : undefined}>
          <div className="flex flex-col gap-4">
            {(item.status === "draft" || item.status === "changes_requested") && canCreate && <A action="submit" label="Send for approval" variant="primary" ok="Sent for approval." />}
            {item.status === "in_review" && !canApprove && <p className="text-sm text-muted">Waiting for an owner or admin to approve.</p>}
            {item.status === "in_review" && canApprove && (
              <div className="flex flex-col gap-3">
                <A action="approve" label="Approve" variant="primary" ok="Approved." />
                <TextArea label="Or ask for changes (say what to change)" rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
                <Button variant="secondary" disabled={!comment.trim() || !!busy} loading={busy === "request_changes"} onClick={() => act("request_changes", { comment }, "Changes requested.")}>
                  Request changes
                </Button>
              </div>
            )}
            {item.status === "approved" && canApprove && (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                <TextField label="Publish on" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
                <Button
                  disabled={!!busy || dirty || !when}
                  loading={busy === "schedule"}
                  onClick={() => act("schedule", { scheduled_for: new Date(when).toISOString() }, "Scheduled.")}
                >
                  Schedule
                </Button>
                {item.publish_account_id ? (
                  <A action="publish_now" label="Post now" ok="Posting now. It will show as published once it went out." />
                ) : (
                  <A action="publish" label="Mark as published now" ok="Marked as published." />
                )}
              </div>
            )}
            {item.status === "scheduled" && canApprove && (
              <div className="flex flex-wrap gap-2">
                <A action="publish" label="Mark as published" variant="primary" ok="Marked as published." />
                <A action="unschedule" label="Unschedule" ok="Unscheduled." />
              </div>
            )}
            {(item.status === "approved" || item.status === "scheduled") && (
              <p className="text-xs text-muted">
                {item.publish_account_id
                  ? "It will be posted automatically at the scheduled time, exactly as approved."
                  : "Not connected to an account: post it yourself, then mark it as published. Connect accounts in Integrations."}
              </p>
            )}
            {(item.status === "published" || item.status === "archived") && canCreate && <A action="reopen" label="Reopen as draft" ok="Back to draft." />}
            {item.status !== "archived" && canCreate && <A action="archive" label="Archive" variant="ghost" ok="Archived." />}
          </div>
        </Card>
      )}

      <Card title="History">
        {detail.data.history.length === 0 ? (
          <p className="text-sm text-muted">No steps yet.</p>
        ) : (
          <ol className="flex flex-col gap-3">
            {detail.data.history.map((h, i) => (
              <li key={i} className="border-l-2 border-slate-200 pl-3 text-sm">
                <p className="font-medium">
                  {HISTORY_LABEL[h.action] ?? h.action} <span className="font-normal text-muted">· v{h.version} · {fmtDateTime(h.created_at)}</span>
                </p>
                {h.comment && <p className="whitespace-pre-wrap text-slate-700">{h.comment}</p>}
              </li>
            ))}
          </ol>
        )}
      </Card>
    </div>
  );
}
