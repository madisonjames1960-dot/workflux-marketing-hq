"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { safeLinkedIn } from "@/components/crm/LeadFinder";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { CONSENT_SOURCE_LABEL } from "@/lib/messagingTypes";
import { STAGE, STAGES, SOURCE_LABEL, type Activity, type Lead } from "@/lib/crmTypes";
import { useSession } from "@/lib/session";
import type { Catalog } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const KIND_LABEL: Record<string, string> = { note: "Note", call: "Call", message: "Message", email: "Email", meeting: "Meeting", stage_change: "Stage changed", form: "Website form", consent: "Marketing consent" };

export default function LeadPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canEdit = role === "owner" || role === "admin" || role === "member";
  const canDelete = role === "owner" || role === "admin";
  const data = useApi<{ lead: Lead; activities: Activity[]; do_not_contact?: { email: boolean; sms: boolean } }>(`/api/leads/${id}`);
  const catalog = useApi<Catalog>("/api/onboarding/catalog");
  const [draft, setDraft] = useState<Lead | null>(null);
  const [note, setNote] = useState({ kind: "note", body: "" });
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [tagText, setTagText] = useState("");
  const [consentCheck, setConsentCheck] = useState(false);

  useEffect(() => {
    if (data.data) {
      setDraft(data.data.lead);
      setTagText(data.data.lead.tags.join(", "));
    }
  }, [data.data]);

  if (data.error) return <Alert tone="error">{data.error}</Alert>;
  if (!data.data || !draft) return <PageSpinner />;
  const lead = data.data.lead;

  async function run(fn: () => Promise<unknown>, ok: string) {
    setMsg(null);
    try {
      await fn();
      await data.reload();
      setMsg({ tone: "success", text: ok });
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    }
  }

  const save = () =>
    run(
      () =>
        api(`/api/leads/${id}`, {
          method: "PATCH",
          body: {
            name: draft.name,
            phone: draft.phone?.trim() || null,
            email: draft.email?.trim() || null,
            company: draft.company?.trim() || null,
            job_title: draft.job_title?.trim() || null,
            linkedin_url: draft.linkedin_url?.trim() || null,
            stage: draft.stage,
            interest: draft.interest,
            value: draft.value ? String(draft.value) : null,
            currency: draft.currency || null,
            next_follow_up: draft.next_follow_up || null,
            lost_reason: draft.stage === "lost" ? draft.lost_reason || null : null,
            tags: tagText
              .split(",")
              .map((t) => t.trim())
              .filter(Boolean)
              .filter((t, i, all) => all.indexOf(t) === i),
          },
        }),
      "Saved.",
    );

  async function aiFollowUp() {
    setMsg(null);
    try {
      await api(`/api/leads/${id}/ai-follow-up`, { method: "POST" });
      setMsg({ tone: "success", text: "Ngozi (Lead & CRM Assistant) is writing follow-ups. Find them in Tasks." });
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not start." });
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/leads" className="text-sm text-brand-600 hover:underline">
          ← Leads
        </Link>
        <h1 className="mt-2 break-words text-2xl font-semibold">{lead.name}</h1>
        <p className="text-xs text-muted">
          {SOURCE_LABEL[lead.source]} · added {new Date(lead.created_at).toLocaleDateString()} · {lead.marketing_consent ? "agreed to marketing messages" : "no marketing consent"}
        </p>
        {safeLinkedIn(lead.linkedin_url) && (
          <a href={safeLinkedIn(lead.linkedin_url)!} target="_blank" rel="noopener noreferrer" className="text-sm text-brand-600 underline">
            LinkedIn profile
          </a>
        )}
      </div>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

      <Card title="Details">
        <fieldset disabled={!canEdit} className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Name" maxLength={200} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
            <SelectField label="Stage" value={draft.stage} onChange={(e) => setDraft({ ...draft, stage: e.target.value as Lead["stage"] })} options={STAGES.map((s) => ({ value: s.value, label: s.label }))} />
            <TextField label="Phone" type="tel" maxLength={40} value={draft.phone ?? ""} onChange={(e) => setDraft({ ...draft, phone: e.target.value })} />
            <TextField label="Email" type="email" maxLength={320} value={draft.email ?? ""} onChange={(e) => setDraft({ ...draft, email: e.target.value })} />
            <TextField label="Company (optional)" maxLength={200} value={draft.company ?? ""} onChange={(e) => setDraft({ ...draft, company: e.target.value })} />
            <TextField label="Job title (optional)" maxLength={200} value={draft.job_title ?? ""} onChange={(e) => setDraft({ ...draft, job_title: e.target.value })} />
            <TextField label="LinkedIn link (optional)" maxLength={300} value={draft.linkedin_url ?? ""} onChange={(e) => setDraft({ ...draft, linkedin_url: e.target.value })} />
            <TextField label="Next follow-up" type="date" value={draft.next_follow_up ?? ""} onChange={(e) => setDraft({ ...draft, next_follow_up: e.target.value })} />
            <TextField label="Deal value (optional)" inputMode="decimal" value={draft.value ?? ""} onChange={(e) => setDraft({ ...draft, value: e.target.value.replace(/[^0-9.]/g, "") })} />
            <SelectField
              label="Currency"
              value={draft.currency ?? ""}
              onChange={(e) => setDraft({ ...draft, currency: e.target.value })}
              options={[{ value: "", label: "Choose currency" }, ...(catalog.data?.currencies ?? []).map((c) => ({ value: c.code, label: c.label }))]}
            />
          </div>
          {draft.stage === "lost" && <TextField label="Why was it lost? (optional)" maxLength={300} value={draft.lost_reason ?? ""} onChange={(e) => setDraft({ ...draft, lost_reason: e.target.value })} />}
          <TextField label="Tags (optional)" hint="Separate with commas, e.g. VIP, Lagos. Use tags to group people for Email & SMS." maxLength={450} value={tagText} onChange={(e) => setTagText(e.target.value)} />
          <TextArea label="What do they want?" rows={3} maxLength={4000} value={draft.interest} onChange={(e) => setDraft({ ...draft, interest: e.target.value })} />
        </fieldset>
        {canEdit && (
          <div className="mt-4 flex flex-wrap gap-2">
            <Button onClick={save}>Save</Button>
            <Button variant="secondary" onClick={aiFollowUp}>
              Write follow-ups with AI
            </Button>
          </div>
        )}
      </Card>

      <Card title="Marketing messages" description="Only people who agreed can get your email and SMS campaigns.">
        <div className="flex flex-col gap-3 text-sm">
          {lead.marketing_consent ? (
            <p>
              <strong>Agreed</strong>
              {lead.consent_at ? ` on ${new Date(lead.consent_at).toLocaleDateString()}` : ""}
              {lead.consent_source ? ` ${CONSENT_SOURCE_LABEL[lead.consent_source] ?? ""}` : ""}.
            </p>
          ) : (
            <p>
              <strong>Has not agreed</strong> to marketing messages yet.
            </p>
          )}
          {(data.data.do_not_contact?.email || data.data.do_not_contact?.sms) && (
            <Alert tone="warning">
              On your do-not-contact list for {[data.data.do_not_contact.email && "email", data.data.do_not_contact.sms && "SMS"].filter(Boolean).join(" and ")}. They will not get
              campaigns there.
            </Alert>
          )}
          {canEdit &&
            (lead.marketing_consent ? (
              <div>
                <Button variant="secondary" onClick={() => run(() => api(`/api/leads/${id}`, { method: "PATCH", body: { marketing_consent: false } }), "Consent removed.")}>
                  Remove consent
                </Button>
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                <label className="flex items-start gap-2">
                  <input type="checkbox" className="mt-1 h-4 w-4" checked={consentCheck} onChange={(e) => setConsentCheck(e.target.checked)} />
                  <span>This person told us they want to receive our messages.</span>
                </label>
                <div>
                  <Button
                    variant="secondary"
                    disabled={!consentCheck}
                    onClick={() =>
                      run(() => api(`/api/leads/${id}`, { method: "PATCH", body: { marketing_consent: true } }), "Consent recorded.").then(() => setConsentCheck(false))
                    }
                  >
                    Record consent
                  </Button>
                </div>
              </div>
            ))}
        </div>
      </Card>

      <Card title="Activity">
        {canEdit && (
          <form
            className="mb-4 flex flex-col gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => api(`/api/leads/${id}/activities`, { method: "POST", body: note }), "Added.").then(() => setNote({ ...note, body: "" }));
            }}
          >
            <div className="flex flex-col gap-2 sm:flex-row">
              <SelectField label="Type" className="sm:w-40" value={note.kind} onChange={(e) => setNote({ ...note, kind: e.target.value })} options={["note", "call", "message", "email", "meeting"].map((k) => ({ value: k, label: KIND_LABEL[k] }))} />
              <TextField label="What happened?" className="flex-1" required maxLength={4000} value={note.body} onChange={(e) => setNote({ ...note, body: e.target.value })} />
            </div>
            <Button type="submit" variant="secondary" disabled={!note.body.trim()}>
              Add to activity
            </Button>
          </form>
        )}
        <ol className="flex flex-col gap-3">
          {data.data.activities.map((a, i) => (
            <li key={i} className="border-l-2 border-slate-200 pl-3 text-sm">
              <p className="font-medium">
                {KIND_LABEL[a.kind] ?? a.kind} <span className="font-normal text-muted">· {new Date(a.created_at).toLocaleString()}</span>
              </p>
              {a.kind === "stage_change" ? (
                <p className="text-slate-700">
                  {STAGE[a.details.from as Lead["stage"]]?.label} → {STAGE[a.details.to as Lead["stage"]]?.label}
                </p>
              ) : (
                a.body && <p className="whitespace-pre-wrap break-words text-slate-700">{a.body}</p>
              )}
            </li>
          ))}
          {data.data.activities.length === 0 && <li className="text-sm text-muted">Nothing yet.</li>}
        </ol>
      </Card>

      {canDelete && (
        <Card title="Delete this lead" description="Removes their details and activity for good (for example, when they ask you to).">
          {confirmDelete ? (
            <Button variant="danger" onClick={() => run(() => api(`/api/leads/${id}`, { method: "DELETE" }), "Deleted.").then(() => router.push("/leads"))}>
              Yes, delete for good
            </Button>
          ) : (
            <Button variant="ghost" onClick={() => setConfirmDelete(true)}>
              Delete lead
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
