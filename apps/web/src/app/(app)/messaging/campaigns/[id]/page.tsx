"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { AiWriter } from "@/components/messaging/AiWriter";
import { ReportCard, SendCard } from "@/components/messaging/SendPanel";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import {
  CAMPAIGN_STATUS,
  CHANNEL_LABEL,
  HISTORY_LABEL,
  MERGE_FIELDS,
  type Audience,
  type Campaign,
  type CampaignCheck,
  type CampaignReport,
  type Channel,
} from "@/lib/messagingTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Draft = { name: string; channel: Channel; audience_id: string | null; subject: string; body: string; sms_opt_out: boolean };
const EDITABLE = ["draft", "changes_requested", "in_review", "approved"];

function draftOf(c: Campaign): Draft {
  return { name: c.name, channel: c.channel, audience_id: c.audience_id, subject: c.subject, body: c.body, sms_opt_out: c.sms_opt_out };
}

/** Live check + preview of the unsaved message, for 3 real people in the audience. */
function usePreview(d: Draft | null) {
  const [check, setCheck] = useState<CampaignCheck | null>(null);
  const key = d ? JSON.stringify({ channel: d.channel, audience_id: d.audience_id, subject: d.subject, body: d.body, sms_opt_out: d.sms_opt_out }) : "";
  useEffect(() => {
    if (!key) return;
    let stop = false;
    const t = setTimeout(async () => {
      try {
        const r = await api<CampaignCheck>("/api/messaging/campaigns/preview", { method: "POST", body: JSON.parse(key) });
        if (!stop) setCheck(r);
      } catch {
        /* the save button shows real errors */
      }
    }, 500);
    return () => {
      stop = true;
      clearTimeout(t);
    };
  }, [key]);
  return check;
}

function Preview({ check, channel }: { check: CampaignCheck | null; channel: Channel }) {
  const [i, setI] = useState(0);
  if (!check) return <p className="text-sm text-muted">Preparing the preview…</p>;
  const s = check.samples[Math.min(i, check.samples.length - 1)];
  return (
    <div className="flex flex-col gap-3" data-testid="preview">
      {check.reach && (
        <p className="text-sm">
          <strong>{check.reach.eligible}</strong> {check.reach.eligible === 1 ? "person" : "people"} will get it.
        </p>
      )}
      {check.samples.length > 1 && (
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Preview as">
          {check.samples.map((x, j) => (
            <button
              key={j}
              type="button"
              role="tab"
              aria-selected={i === j}
              onClick={() => setI(j)}
              className={`min-h-9 rounded-full px-3 text-xs ${i === j ? "bg-brand-500 text-white" : "bg-slate-100"}`}
            >
              {x.name}
            </button>
          ))}
        </div>
      )}
      {s &&
        (channel === "sms" ? (
          <div className="flex flex-col gap-1">
            <div className="max-w-xs self-start whitespace-pre-wrap break-words rounded-2xl rounded-bl-sm bg-slate-100 px-4 py-2 text-sm" data-testid="sms-bubble">
              {s.text}
            </div>
            {s.segments && (
              <p className="text-xs text-muted">
                {s.segments.characters} characters · {s.segments.segments} SMS {s.segments.segments === 1 ? "part" : "parts"} per person ({s.segments.encoding})
              </p>
            )}
          </div>
        ) : (
          <div className="overflow-hidden rounded-xl border border-slate-200">
            <div className="border-b border-slate-200 bg-slate-50 px-3 py-2 text-sm">
              <p className="truncate">
                <span className="text-muted">To:</span> {s.name}
                {s.address ? ` <${s.address}>` : ""}
              </p>
              <p className="truncate font-medium" data-testid="preview-subject">
                {s.subject || <span className="text-muted">(no subject yet)</span>}
              </p>
            </div>
            {/* Shown in a locked frame: no scripts can run in it. */}
            <iframe title={`Email as ${s.name} will see it`} sandbox="" srcDoc={s.html} className="h-80 w-full bg-surface" />
          </div>
        ))}
    </div>
  );
}

export default function CampaignPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canEdit = role === "owner" || role === "admin" || role === "member";
  const canApprove = role === "owner" || role === "admin";
  const data = useApi<Campaign & { check: CampaignCheck; report?: CampaignReport }>(`/api/messaging/campaigns/${id}`);
  const audiences = useApi<Audience[]>("/api/messaging/audiences");
  const [d, setD] = useState<Draft | null>(null);
  const [msg, setMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [testPhone, setTestPhone] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  const check = usePreview(d);

  useEffect(() => {
    if (data.data) setD(draftOf(data.data));
  }, [data.data]);

  if (data.error) return <Alert tone="error">{data.error}</Alert>;
  if (!data.data || !d) return <PageSpinner />;
  const c = data.data;
  const editable = canEdit && EDITABLE.includes(c.status);
  const dirty = JSON.stringify(d) !== JSON.stringify(draftOf(c));
  const issues = check?.issues ?? c.check.issues;
  const notes = check?.notes ?? c.check.notes;

  async function run(label: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(label);
    setMsg(null);
    try {
      const r = await fn();
      if (r && typeof r === "object" && "ok" in r && "message" in r) {
        const t = r as { ok: boolean; message: string };
        setMsg({ tone: t.ok ? "success" : "error", text: t.message });
      } else if (ok) setMsg({ tone: "success", text: ok });
      await data.reload();
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    } finally {
      setBusy(null);
    }
  }

  const save = () => run("save", () => api(`/api/messaging/campaigns/${id}`, { method: "PATCH", body: d }), "Saved.");
  const saveThen = (label: string, fn: () => Promise<unknown>, ok?: string) =>
    run(label, async () => {
      if (dirty) await api(`/api/messaging/campaigns/${id}`, { method: "PATCH", body: d });
      return fn();
    }, ok);
  const action = (a: "submit" | "approve" | "request_changes", ok: string) =>
    saveThen(a, () => api(`/api/messaging/campaigns/${id}/action`, { method: "POST", body: { action: a, note } }), ok);

  function insert(tag: string) {
    const el = bodyRef.current;
    if (!el || !d) return;
    const start = el.selectionStart ?? d.body.length;
    const end = el.selectionEnd ?? d.body.length;
    const body = d.body.slice(0, start) + tag + d.body.slice(end);
    setD({ ...d, body });
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + tag.length, start + tag.length);
    });
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/messaging" className="text-sm text-brand-400 hover:underline">
          ← Email &amp; SMS
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <h1 className="break-words text-2xl font-semibold">{c.name}</h1>
          <Badge tone={CAMPAIGN_STATUS[c.status].tone}>{CAMPAIGN_STATUS[c.status].label}</Badge>
        </div>
        <p className="text-xs text-muted">
          {CHANNEL_LABEL[c.channel]} campaign · {c.audience_name ?? "no audience yet"}
        </p>
      </div>

      {c.status === "changes_requested" && c.review_note && <Alert tone="warning">Changes requested: {c.review_note}</Alert>}
      {c.status === "approved" && (
        <Alert tone="success">Approved.{canApprove ? " Send it now or schedule it below." : " An owner or admin can now send it."} Changing the message will need approval again.</Alert>
      )}
      {c.status === "in_review" && <Alert tone="info">Waiting for approval. If you change the message now, it goes back to draft.</Alert>}
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

      {data.data.report && <ReportCard campaign={c} report={data.data.report} canStop={canApprove} onChange={data.reload} />}
      {canApprove && c.status === "approved" && !dirty && <SendCard
          campaign={c}
          reach={c.check.reach?.eligible ?? 0}
          onDone={() => {
            setMsg(null);
            data.reload();
          }}
        />}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Message">
          <fieldset disabled={!editable} className="flex flex-col gap-4">
            <TextField label="Campaign name" maxLength={100} value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} />
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1 text-sm font-medium">Send by</legend>
              <div className="flex gap-2">
                {(["email", "sms"] as Channel[]).map((ch) => (
                  <button
                    key={ch}
                    type="button"
                    aria-pressed={d.channel === ch}
                    onClick={() => setD({ ...d, channel: ch })}
                    className={`min-h-10 rounded-full border px-4 text-sm ${d.channel === ch ? "border-brand-500 bg-brand-500 text-white" : "border-slate-300 bg-surface"}`}
                  >
                    {CHANNEL_LABEL[ch]}
                  </button>
                ))}
              </div>
            </fieldset>
            <div className="flex flex-col gap-1">
              <SelectField
                label="Who gets it"
                value={d.audience_id ?? ""}
                onChange={(e) => setD({ ...d, audience_id: e.target.value || null })}
                options={[
                  { value: "", label: "Choose an audience" },
                  ...(audiences.data ?? []).map((a) => ({ value: a.id, label: `${a.name} (${a.reach?.[d.channel].eligible ?? 0} can get ${d.channel === "sms" ? "SMS" : "email"})` })),
                ]}
              />
              <Link href="/messaging" className="text-xs text-brand-400 underline">
                Make a new audience
              </Link>
            </div>
            {d.channel === "email" && (
              <TextField label="Subject" maxLength={200} value={d.subject} onChange={(e) => setD({ ...d, subject: e.target.value })} placeholder="e.g. {{first_name|Friend}}, 20% off this weekend" />
            )}
            <div className="flex flex-col gap-2">
              <TextArea
                ref={bodyRef}
                label={d.channel === "sms" ? "SMS text" : "Email text"}
                rows={d.channel === "sms" ? 5 : 10}
                maxLength={d.channel === "sms" ? 1000 : 10000}
                value={d.body}
                onChange={(e) => setD({ ...d, body: e.target.value })}
              />
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-muted">Insert:</span>
                {MERGE_FIELDS.map((f) => (
                  <button key={f.tag} type="button" onClick={() => insert(f.tag)} className="min-h-9 rounded-full border border-slate-300 bg-surface px-3 text-xs hover:border-brand-500">
                    {f.label}
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted">
                {"{{first_name|there}}"} becomes each person’s first name, or “there” if we don’t know it.
                {d.channel === "email" ? " An unsubscribe line is added at the bottom for you." : ""}
              </p>
            </div>
            {d.channel === "sms" && (
              <label className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1 h-4 w-4" checked={d.sms_opt_out} onChange={(e) => setD({ ...d, sms_opt_out: e.target.checked })} />
                <span>Add “Reply STOP to opt out.” at the end (recommended)</span>
              </label>
            )}
          </fieldset>
          {editable && (
            <div className="mt-4 flex flex-col gap-3">
              <AiWriter channel={d.channel} onUse={(p) => setD({ ...d, body: p.body, subject: d.channel === "email" && p.subject ? p.subject : d.subject })} />
              <div>
                <Button onClick={save} loading={busy === "save"} disabled={!dirty || busy !== null}>
                  {dirty ? "Save changes" : "Saved"}
                </Button>
              </div>
            </div>
          )}
        </Card>

        <Card title="Preview" description="Exactly what people will get, filled in for real people in your audience.">
          <div className="flex flex-col gap-3">
            {issues.length > 0 && (
              <Alert tone="error">
                <span className="font-medium">To fix before sending:</span>
                <ul className="mt-1 list-disc pl-5">
                  {issues.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </Alert>
            )}
            {notes.map((x) => (
              <Alert key={x} tone="warning">
                {x}
              </Alert>
            ))}
            <Preview check={check ?? c.check} channel={d.channel} />
          </div>
        </Card>
      </div>

      {canEdit && (
        <Card title="Test and approve">
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
              {d.channel === "sms" && <TextField label="Your phone for the test" type="tel" className="sm:w-64" maxLength={40} value={testPhone} onChange={(e) => setTestPhone(e.target.value)} placeholder="0803 123 4567" />}
              <Button
                variant="secondary"
                loading={busy === "test"}
                disabled={busy !== null || (d.channel === "sms" && !testPhone.trim())}
                onClick={() => saveThen("test", () => api(`/api/messaging/campaigns/${id}/test-send`, { method: "POST", body: d.channel === "sms" ? { to: testPhone } : {} }))}
              >
                {d.channel === "sms" ? "Send me a test SMS" : "Send me a test email"}
              </Button>
            </div>
            {editable && ["draft", "changes_requested"].includes(c.status) && (
              <div className="flex flex-wrap gap-2">
                {canApprove ? (
                  <Button loading={busy === "approve"} disabled={busy !== null || issues.length > 0} onClick={() => action("approve", "Approved.")}>
                    Approve
                  </Button>
                ) : (
                  <Button loading={busy === "submit"} disabled={busy !== null || issues.length > 0} onClick={() => action("submit", "Sent for approval.")}>
                    Send for approval
                  </Button>
                )}
              </div>
            )}
            {canApprove && c.status === "in_review" && (
              <div className="flex flex-col gap-2">
                <TextField label="Note for the writer (needed to request changes)" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <Button loading={busy === "approve"} disabled={busy !== null || issues.length > 0} onClick={() => action("approve", "Approved.")}>
                    Approve
                  </Button>
                  <Button variant="secondary" loading={busy === "request_changes"} disabled={busy !== null || !note.trim()} onClick={() => action("request_changes", "Sent back with your note.")}>
                    Request changes
                  </Button>
                </div>
              </div>
            )}
          </div>
        </Card>
      )}

      <Card title="History">
        <ol className="flex flex-col gap-2">
          {c.history.map((h, i) => (
            <li key={i} className="border-l-2 border-slate-200 pl-3 text-sm">
              <span className="font-medium">{HISTORY_LABEL[h.action] ?? h.action}</span>{" "}
              <span className="text-muted">
                · {h.by} · {new Date(h.at).toLocaleString()}
              </span>
              {h.note && <p className="text-slate-700">“{h.note}”</p>}
            </li>
          ))}
        </ol>
      </Card>

      {canEdit && ["draft", "changes_requested", "in_review", "approved", "cancelled", "failed"].includes(c.status) && (
        <div>
          {confirmDelete ? (
            <Button
              variant="danger"
              onClick={async () => {
                try {
                  await api(`/api/messaging/campaigns/${id}`, { method: "DELETE" });
                  router.push("/messaging");
                } catch (e) {
                  setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not delete." });
                }
              }}
            >
              Yes, delete this campaign
            </Button>
          ) : (
            <Button variant="ghost" onClick={() => setConfirmDelete(true)}>
              Delete campaign
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
