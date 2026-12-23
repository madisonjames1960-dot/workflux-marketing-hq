"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { CHANNEL_LABEL, REASON_LABEL, type Channel, type DoNotContactItem } from "@/lib/messagingTypes";
import { useApi } from "@/lib/useApi";

const PAGE = 50;

export function DoNotContact({ canAdd, canRemove, onChange }: { canAdd: boolean; canRemove: boolean; onChange?: () => void }) {
  const [channel, setChannel] = useState<"" | Channel>("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const params = new URLSearchParams({ limit: String(limit) });
  if (channel) params.set("channel", channel);
  if (search) params.set("q", search);
  const list = useApi<{ total: number; items: DoNotContactItem[] }>(`/api/messaging/do-not-contact?${params}`);

  const [add, setAdd] = useState<{ channel: Channel; values: string; note: string }>({ channel: "email", values: "", note: "" });
  const [msg, setMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<string | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const r = await api<{ added: number; already_listed: number; invalid: string[] }>("/api/messaging/do-not-contact", { method: "POST", body: add });
      const parts = [`Added ${r.added}.`];
      if (r.already_listed) parts.push(`${r.already_listed} already on the list.`);
      if (r.invalid.length) parts.push(`Not understood: ${r.invalid.join(", ")}`);
      setMsg({ tone: r.invalid.length ? "info" : "success", text: parts.join(" ") });
      setAdd({ ...add, values: "", note: "" });
      list.reload();
      onChange?.();
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not add." });
    } finally {
      setBusy(false);
    }
  }

  async function remove(item: DoNotContactItem) {
    try {
      await api(`/api/messaging/do-not-contact/${item.id}`, { method: "DELETE" });
      setConfirm(null);
      setMsg({ tone: "success", text: `Removed ${item.value}.` });
      list.reload();
      onChange?.();
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not remove." });
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <Alert tone="info">
        Nobody on this list gets your campaigns, even if they are in an audience. People who unsubscribe or reply STOP are added for you and cannot be removed by your team.
      </Alert>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

      {canAdd && (
        <Card title="Add to the list" description="One email or phone number per line (up to 500 at once).">
          <form onSubmit={save} className="flex flex-col gap-4">
            <SelectField
              label="Type"
              value={add.channel}
              onChange={(e) => setAdd({ ...add, channel: e.target.value as Channel })}
              options={[
                { value: "email", label: "Email addresses" },
                { value: "sms", label: "Phone numbers (SMS)" },
              ]}
            />
            <TextArea
              label={add.channel === "email" ? "Email addresses" : "Phone numbers"}
              rows={4}
              maxLength={40000}
              value={add.values}
              onChange={(e) => setAdd({ ...add, values: e.target.value })}
              placeholder={add.channel === "email" ? "name@example.com" : "0803 123 4567"}
            />
            <TextField label="Reason (optional)" maxLength={300} value={add.note} onChange={(e) => setAdd({ ...add, note: e.target.value })} placeholder="e.g. asked by phone not to be messaged" />
            <div>
              <Button type="submit" loading={busy} disabled={!add.values.trim()}>
                Add to do-not-contact list
              </Button>
            </div>
          </form>
        </Card>
      )}

      <form
        role="search"
        className="flex flex-col gap-2 sm:flex-row sm:items-end"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(q.trim());
          setLimit(PAGE);
        }}
      >
        <SelectField
          label="Show"
          className="sm:w-48"
          value={channel}
          onChange={(e) => {
            setChannel(e.target.value as "" | Channel);
            setLimit(PAGE);
          }}
          options={[
            { value: "", label: "Email and SMS" },
            { value: "email", label: "Email only" },
            { value: "sms", label: "SMS only" },
          ]}
        />
        <TextField label="Search" className="flex-1" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Part of an email or number" />
        <Button type="submit" variant="secondary">
          Search
        </Button>
      </form>

      {list.error && <Alert tone="error">{list.error}</Alert>}
      {!list.data ? (
        <PageSpinner />
      ) : list.data.items.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">Nobody on the list{search ? " matches your search" : " yet"}.</p>
      ) : (
        <>
          <p className="text-sm text-muted">{list.data.total} on the list</p>
          <ul className="flex flex-col gap-2">
            {list.data.items.map((item) => (
              <li key={item.id} className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-surface p-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="break-all text-sm font-medium">{item.value}</p>
                  <p className="text-xs text-muted">
                    {CHANNEL_LABEL[item.channel]} · {new Date(item.created_at).toLocaleDateString()}
                    {item.note ? ` · ${item.note}` : ""}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={item.removable ? "neutral" : "red"}>{REASON_LABEL[item.reason]}</Badge>
                  {canRemove &&
                    item.removable &&
                    (confirm === item.id ? (
                      <Button variant="danger" onClick={() => remove(item)}>
                        Yes, remove
                      </Button>
                    ) : (
                      <Button variant="ghost" onClick={() => setConfirm(item.id)}>
                        Remove
                      </Button>
                    ))}
                </div>
              </li>
            ))}
          </ul>
          {list.data.total > list.data.items.length && (
            <Button variant="secondary" onClick={() => setLimit(limit + PAGE)}>
              Show more
            </Button>
          )}
        </>
      )}
    </div>
  );
}
