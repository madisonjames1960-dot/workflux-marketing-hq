"use client";

import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { ChipPicker } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { SOURCES, SOURCE_LABEL, STAGE, STAGES, type Lead } from "@/lib/crmTypes";
import {
  CHANNEL_LABEL,
  describeFilters,
  type Audience,
  type Channel,
  type Filters,
  type MessagingOverview,
  type Reach,
} from "@/lib/messagingTypes";
import { useApi } from "@/lib/useApi";

const EMPTY: Filters = { stages: [], tags: [], sources: [] };
const stageLabel = (s: string) => STAGE[s as Lead["stage"]]?.label ?? s;
const sourceLabel = (s: string) => SOURCE_LABEL[s] ?? s;

/** Live count of who a set of filters reaches, per channel, with who is left out and why. */
export function ReachPanel({ filters }: { filters: Filters }) {
  const [reach, setReach] = useState<Reach | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = JSON.stringify(filters);

  useEffect(() => {
    let stop = false;
    const t = setTimeout(async () => {
      try {
        const r = await api<Reach>("/api/messaging/audiences/preview", { method: "POST", body: JSON.parse(key) });
        if (!stop) {
          setReach(r);
          setError(null);
        }
      } catch (e) {
        if (!stop) setError(e instanceof ApiError ? e.message : "Could not count.");
      }
    }, 300);
    return () => {
      stop = true;
      clearTimeout(t);
    };
  }, [key]);

  if (error) return <Alert tone="error">{error}</Alert>;
  if (!reach) return <p className="text-sm text-muted">Counting…</p>;
  return (
    <div className="grid gap-3 sm:grid-cols-2" aria-live="polite">
      {(["email", "sms"] as Channel[]).map((ch) => {
        const r = reach[ch];
        const left = [
          r.no_consent && `${r.no_consent} have not agreed to messages`,
          r.no_address && `${r.no_address} have no ${ch === "email" ? "email" : "phone number"}`,
          r.do_not_contact && `${r.do_not_contact} on your do-not-contact list`,
          r.duplicates && `${r.duplicates} share an address with someone else`,
        ].filter(Boolean) as string[];
        return (
          <div key={ch} className="rounded-xl border border-slate-200 bg-slate-50 p-4" data-testid={`reach-${ch}`}>
            <p className="text-sm font-medium text-muted">{CHANNEL_LABEL[ch]}</p>
            <p className="text-2xl font-semibold">
              {r.eligible} <span className="text-sm font-normal text-muted">will receive it</span>
            </p>
            {left.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-xs text-muted">
                {left.map((l) => (
                  <li key={l}>Left out: {l}</li>
                ))}
              </ul>
            )}
            {r.sample.length > 0 && (
              <p className="mt-2 truncate text-xs text-slate-600">
                For example: {r.sample.map((s) => s.name).join(", ")}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

function AudienceForm({
  tags,
  start,
  onDone,
  onCancel,
}: {
  tags: string[];
  start?: Audience;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(start?.name ?? "");
  const [description, setDescription] = useState(start?.description ?? "");
  const [filters, setFilters] = useState<Filters>(start?.filters ?? EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = { name: name.trim(), description: description.trim(), filters };
      if (start) await api(`/api/messaging/audiences/${start.id}`, { method: "PATCH", body });
      else await api("/api/messaging/audiences", { method: "POST", body });
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={start ? `Edit “${start.name}”` : "New audience"} description="Choose who should get your messages. Leave a group empty to include everyone.">
      <form onSubmit={save} className="flex flex-col gap-5">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. VIP customers" />
          <TextField label="Note (optional)" maxLength={300} value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <ChipPicker label="Stage" options={STAGES.map((s) => ({ code: s.value, label: s.label }))} value={filters.stages} onChange={(stages) => setFilters({ ...filters, stages })} />
        {tags.length > 0 ? (
          <ChipPicker label="Tags (has any of)" options={tags.map((t) => ({ code: t, label: t }))} value={filters.tags} onChange={(t) => setFilters({ ...filters, tags: t })} max={20} />
        ) : (
          <p className="text-sm text-muted">Tip: add tags to your leads (for example “VIP”) to group them here.</p>
        )}
        <ChipPicker label="Where they came from" options={SOURCES.map((s) => ({ code: s.value, label: s.label }))} value={filters.sources} onChange={(sources) => setFilters({ ...filters, sources })} />
        <ReachPanel filters={filters} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={busy} disabled={!name.trim()}>
            Save audience
          </Button>
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Card>
  );
}

export function Audiences({ canEdit, overview }: { canEdit: boolean; overview: MessagingOverview | null }) {
  const list = useApi<Audience[]>("/api/messaging/audiences");
  const [editing, setEditing] = useState<Audience | "new" | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function remove(a: Audience) {
    try {
      await api(`/api/messaging/audiences/${a.id}`, { method: "DELETE" });
      setConfirm(null);
      setMsg(`Deleted “${a.name}”.`);
      list.reload();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Could not delete.");
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {overview && (
        <Alert tone="info">
          {overview.with_consent} of your {overview.leads} leads agreed to receive messages. Only they can be in a campaign. Record consent on each lead’s page, or add a
          “consent” column when you import a CSV.
        </Alert>
      )}
      {msg && <p className="text-sm text-muted">{msg}</p>}
      {editing ? (
        <AudienceForm
          tags={overview?.tags ?? []}
          start={editing === "new" ? undefined : editing}
          onCancel={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            setMsg("Saved.");
            list.reload();
          }}
        />
      ) : (
        canEdit && (
          <div>
            <Button onClick={() => setEditing("new")}>New audience</Button>
          </div>
        )
      )}
      {list.error && <Alert tone="error">{list.error}</Alert>}
      {!list.data ? (
        <PageSpinner />
      ) : list.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">
          No audiences yet. An audience is a saved group of leads, like “VIP customers” or “Everyone in Lagos”.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {list.data.map((a) => (
            <li key={a.id} className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-surface p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="truncate font-medium">{a.name}</p>
                <p className="text-xs text-muted">{describeFilters(a.filters, stageLabel, sourceLabel)}</p>
                {a.description && <p className="mt-1 text-xs text-slate-600">{a.description}</p>}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm text-muted">
                  Email {a.reach?.email.eligible ?? 0} · SMS {a.reach?.sms.eligible ?? 0}
                </span>
                {canEdit && (
                  <>
                    <Button variant="secondary" onClick={() => setEditing(a)}>
                      Edit
                    </Button>
                    {confirm === a.id ? (
                      <Button variant="danger" onClick={() => remove(a)}>
                        Yes, delete
                      </Button>
                    ) : (
                      <Button variant="ghost" onClick={() => setConfirm(a.id)}>
                        Delete
                      </Button>
                    )}
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
