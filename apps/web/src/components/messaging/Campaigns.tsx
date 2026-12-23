"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { CAMPAIGN_STATUS, CHANNEL_LABEL, type Campaign, type Channel } from "@/lib/messagingTypes";
import { useApi } from "@/lib/useApi";

export function Campaigns({ canEdit }: { canEdit: boolean }) {
  const router = useRouter();
  const list = useApi<Campaign[]>("/api/messaging/campaigns");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [channel, setChannel] = useState<Channel>("email");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const c = await api<Campaign>("/api/messaging/campaigns", { method: "POST", body: { name: name.trim(), channel } });
      router.push(`/messaging/campaigns/${c.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create.");
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {canEdit &&
        (creating ? (
          <Card title="New campaign">
            <form onSubmit={create} className="flex flex-col gap-4">
              {error && <Alert tone="error">{error}</Alert>}
              <TextField label="Campaign name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. December jollof offer" />
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-medium">Send by</legend>
                <div className="flex gap-2">
                  {(["email", "sms"] as Channel[]).map((ch) => (
                    <button
                      key={ch}
                      type="button"
                      aria-pressed={channel === ch}
                      onClick={() => setChannel(ch)}
                      className={`min-h-10 rounded-full border px-4 text-sm ${channel === ch ? "border-brand-500 bg-brand-500 text-white" : "border-slate-300 bg-surface"}`}
                    >
                      {CHANNEL_LABEL[ch]}
                    </button>
                  ))}
                </div>
              </fieldset>
              <div className="flex flex-wrap gap-2">
                <Button type="submit" loading={busy} disabled={!name.trim()}>
                  Create and write
                </Button>
                <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          </Card>
        ) : (
          <div>
            <Button onClick={() => setCreating(true)}>New campaign</Button>
          </div>
        ))}
      {list.error && <Alert tone="error">{list.error}</Alert>}
      {!list.data ? (
        <PageSpinner />
      ) : list.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-muted">
          No campaigns yet. A campaign is one email or SMS sent to an audience, after it is approved.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {list.data.map((c) => (
            <li key={c.id}>
              <Link
                href={`/messaging/campaigns/${c.id}`}
                className="flex flex-col gap-1 rounded-xl border border-slate-200 bg-surface p-4 hover:border-brand-500 sm:flex-row sm:items-center sm:justify-between"
              >
                <span className="min-w-0">
                  <span className="block truncate font-medium">{c.name}</span>
                  <span className="block truncate text-xs text-muted">
                    {CHANNEL_LABEL[c.channel]} · {c.audience_name ?? "no audience yet"} · updated {new Date(c.updated_at).toLocaleDateString()}
                  </span>
                </span>
                <Badge tone={CAMPAIGN_STATUS[c.status].tone}>{CAMPAIGN_STATUS[c.status].label}</Badge>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
