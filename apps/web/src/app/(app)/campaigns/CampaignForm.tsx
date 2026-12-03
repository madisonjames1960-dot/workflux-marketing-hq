"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { SelectField, TextField } from "@/components/ui/Field";
import { ChipPicker, TextArea } from "@/components/ui/Inputs";
import { ApiError, api } from "@/lib/api";
import type { Campaign } from "@/lib/contentTypes";
import type { Catalog } from "@/lib/types";

const STATUSES = [
  { value: "planning", label: "Planning" },
  { value: "active", label: "Running" },
  { value: "paused", label: "Paused" },
  { value: "completed", label: "Finished" },
];

export function CampaignForm({ catalog, campaign, onSaved, onCancel }: { catalog: Catalog; campaign?: Campaign; onSaved: (c: Campaign) => void; onCancel?: () => void }) {
  const [f, setF] = useState({
    name: campaign?.name ?? "",
    objective: campaign?.objective ?? "",
    description: campaign?.description ?? "",
    start_date: campaign?.start_date ?? "",
    end_date: campaign?.end_date ?? "",
    channels: campaign?.channels ?? [],
    budget: campaign?.budget ?? "",
    currency: campaign?.currency ?? "",
    status: campaign?.status ?? "planning",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      ...f,
      objective: f.objective || null,
      start_date: f.start_date || null,
      end_date: f.end_date || null,
      budget: f.budget ? String(f.budget) : null,
      currency: f.currency || null,
    };
    try {
      const c = await api<Campaign>(campaign ? `/api/campaigns/${campaign.id}` : "/api/campaigns", { method: campaign ? "PATCH" : "POST", body });
      onSaved(c);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4">
      {error && <Alert tone="error">{error}</Alert>}
      <TextField label="Campaign name" required maxLength={200} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField label="Goal" value={f.objective} onChange={(e) => setF({ ...f, objective: e.target.value })} options={[{ value: "", label: "Choose a goal" }, ...catalog.objectives.map((o) => ({ value: o.code, label: o.label }))]} />
        <SelectField label="Status" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as Campaign["status"] })} options={STATUSES} />
        <TextField label="Starts" type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
        <TextField label="Ends" type="date" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} />
        <TextField label="Budget (optional)" inputMode="decimal" value={f.budget} onChange={(e) => setF({ ...f, budget: e.target.value.replace(/[^0-9.]/g, "") })} />
        <SelectField label="Currency" value={f.currency} onChange={(e) => setF({ ...f, currency: e.target.value })} options={[{ value: "", label: "Choose currency" }, ...catalog.currencies.map((c) => ({ value: c.code, label: c.label }))]} />
      </div>
      <ChipPicker label="Channels" options={catalog.channels} value={f.channels} max={14} onChange={(v) => setF({ ...f, channels: v })} />
      <TextArea label="What is this campaign about?" rows={3} maxLength={4000} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
      <div className="flex gap-2">
        <Button type="submit" loading={busy}>
          {campaign ? "Save campaign" : "Create campaign"}
        </Button>
        {onCancel && (
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}
