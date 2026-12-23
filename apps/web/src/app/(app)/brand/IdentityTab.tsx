"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { ChipPicker, ListEditor, TextArea } from "@/components/ui/Inputs";
import { ApiError, api } from "@/lib/api";

import { AiReview } from "./AiReview";
import type { BrandProfile, BrandSuggestions, Catalog, Colour, Font } from "@/lib/types";

type Editable = Omit<BrandProfile, "logo_asset_id" | "logo_url">;

export function IdentityTab({
  brand,
  catalog,
  canEdit,
  onSaved,
}: {
  brand: BrandProfile;
  catalog: Catalog;
  canEdit: boolean;
  onSaved: (b: BrandProfile) => void;
}) {
  const [draft, setDraft] = useState<Editable>(brand);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);

  function set<K extends keyof Editable>(k: K, v: Editable[K]) {
    setDraft((d) => ({ ...d, [k]: v }));
  }

  async function suggest() {
    try {
      const s = await api<BrandSuggestions>("/api/brand-builder/suggestions");
      setDraft((d) => ({
        ...d,
        tone_traits: d.tone_traits.length ? d.tone_traits : s.tone_traits,
        tone_do: d.tone_do.length ? d.tone_do : s.tone_do,
        tone_dont: d.tone_dont.length ? d.tone_dont : s.tone_dont,
        colours: d.colours.length ? d.colours : s.colours,
        fonts: d.fonts.length ? d.fonts : s.fonts,
        values: d.values.length ? d.values : s.values,
        mission: d.mission || s.mission_starter,
      }));
      setMessage({ tone: "info", text: "Suggestions added to empty fields. Review them, then save." });
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Could not load suggestions." });
    }
  }

  async function save() {
    setSaving(true);
    setMessage(null);
    const blank = (s: string | null) => (s && s.trim() ? s.trim() : null);
    try {
      const saved = await api<BrandProfile>("/api/brand-profile", {
        method: "PATCH",
        body: {
          has_guidelines: draft.has_guidelines,
          tagline: blank(draft.tagline),
          mission: blank(draft.mission),
          positioning: blank(draft.positioning),
          values: draft.values,
          tone_traits: draft.tone_traits,
          tone_do: draft.tone_do,
          tone_dont: draft.tone_dont,
          words_to_avoid: draft.words_to_avoid,
          colours: draft.colours.filter((c) => c.name.trim()),
          fonts: draft.fonts.filter((f) => f.name.trim()),
        },
      });
      onSaved(saved);
      setMessage({ tone: "success", text: "Brand saved." });
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Could not save." });
    } finally {
      setSaving(false);
    }
  }

  const setColour = (i: number, c: Partial<Colour>) => set("colours", draft.colours.map((x, j) => (j === i ? { ...x, ...c } : x)));
  const setFont = (i: number, f: Partial<Font>) => set("fonts", draft.fonts.map((x, j) => (j === i ? { ...x, ...f } : x)));

  return (
    <div className="flex flex-col gap-4">
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      {canEdit && (
        <AiReview
          onApply={(field, value) => {
            set(field, value as never);
            setMessage({ tone: "info", text: "Suggestion added below. Press “Save brand” to keep it." });
          }}
        />
      )}
      <fieldset disabled={!canEdit || saving} className="flex flex-col gap-4">
        <Card title="Do you already have brand guidelines?">
          <div className="flex flex-col gap-3 sm:flex-row">
            {[
              { v: true, label: "Yes — I'll upload them in Files" },
              { v: false, label: "No — help me build my brand" },
            ].map((o) => (
              <button
                key={String(o.v)}
                type="button"
                aria-pressed={draft.has_guidelines === o.v}
                onClick={() => set("has_guidelines", o.v)}
                className={`min-h-11 flex-1 rounded-lg border px-4 text-left text-sm ${draft.has_guidelines === o.v ? "border-brand-500 bg-brand-50 font-semibold" : "border-slate-300"}`}
              >
                {o.label}
              </button>
            ))}
          </div>
          {draft.has_guidelines === false && canEdit && (
            <Button type="button" variant="secondary" className="mt-3" onClick={suggest}>
              Fill empty fields with suggestions
            </Button>
          )}
        </Card>

        <Card title="Who you are">
          <div className="flex flex-col gap-4">
            <TextField label="Tagline" maxLength={200} placeholder="e.g. Taste of home" value={draft.tagline ?? ""} onChange={(e) => set("tagline", e.target.value)} />
            <TextArea label="Mission" maxLength={2000} value={draft.mission ?? ""} onChange={(e) => set("mission", e.target.value)} />
            <TextArea label="What makes you different?" maxLength={2000} value={draft.positioning ?? ""} onChange={(e) => set("positioning", e.target.value)} />
            <ListEditor label="Brand values" placeholder="e.g. Honesty" max={12} maxLength={80} value={draft.values} onChange={(v) => set("values", v)} />
          </div>
        </Card>

        <Card title="Tone of voice" description="How your posts and messages should sound.">
          <div className="flex flex-col gap-4">
            <ChipPicker
              label="Your tone"
              max={6}
              options={catalog.tone_traits.map((t) => ({ code: t, label: t[0].toUpperCase() + t.slice(1) }))}
              value={draft.tone_traits}
              onChange={(v) => set("tone_traits", v)}
            />
            <ListEditor label="Always do" max={10} value={draft.tone_do} onChange={(v) => set("tone_do", v)} />
            <ListEditor label="Never do" max={10} value={draft.tone_dont} onChange={(v) => set("tone_dont", v)} />
            <ListEditor label="Words to avoid" max={30} maxLength={60} value={draft.words_to_avoid} onChange={(v) => set("words_to_avoid", v)} />
          </div>
        </Card>

        <Card title="Colours and fonts">
          <div className="flex flex-col gap-4">
            {draft.colours.map((c, i) => (
              <div key={i} className="grid grid-cols-[48px_1fr] items-end gap-3 sm:grid-cols-[48px_1fr_140px_1fr_auto]">
                <input
                  type="color"
                  aria-label={`Pick colour ${i + 1}`}
                  value={/^#[0-9a-fA-F]{6}$/.test(c.hex) ? c.hex : "#000000"}
                  onChange={(e) => setColour(i, { hex: e.target.value.toUpperCase() })}
                  className="h-11 w-12 cursor-pointer rounded border border-slate-300"
                />
                <TextField label="Name" maxLength={40} value={c.name} onChange={(e) => setColour(i, { name: e.target.value })} />
                <TextField label="Code" maxLength={7} value={c.hex} onChange={(e) => setColour(i, { hex: e.target.value })} />
                <TextField label="Used for" maxLength={80} value={c.usage} onChange={(e) => setColour(i, { usage: e.target.value })} />
                <Button type="button" variant="ghost" onClick={() => set("colours", draft.colours.filter((_, j) => j !== i))}>
                  Remove
                </Button>
              </div>
            ))}
            {draft.colours.length < 10 && (
              <Button type="button" variant="secondary" onClick={() => set("colours", [...draft.colours, { name: "", hex: "#4F46E5", usage: "" }])}>
                + Add colour
              </Button>
            )}
            {draft.fonts.map((f, i) => (
              <div key={i} className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
                <TextField label="Font" maxLength={60} value={f.name} onChange={(e) => setFont(i, { name: e.target.value })} />
                <TextField label="Used for" maxLength={80} value={f.usage} onChange={(e) => setFont(i, { usage: e.target.value })} />
                <Button type="button" variant="ghost" onClick={() => set("fonts", draft.fonts.filter((_, j) => j !== i))}>
                  Remove
                </Button>
              </div>
            ))}
            {draft.fonts.length < 4 && (
              <Button type="button" variant="secondary" onClick={() => set("fonts", [...draft.fonts, { name: "", usage: "" }])}>
                + Add font
              </Button>
            )}
          </div>
        </Card>
      </fieldset>
      {canEdit && (
        <div className="sticky bottom-0 -mx-4 border-t border-slate-200 bg-surface/95 px-4 py-3 sm:mx-0 sm:rounded-lg sm:border">
          <Button type="button" full loading={saving} onClick={save}>
            Save brand
          </Button>
        </div>
      )}
    </div>
  );
}
