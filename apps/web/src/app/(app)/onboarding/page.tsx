"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { ChipPicker, ListEditor, TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { BusinessProfile, Catalog, Competitor, Demographics, Product } from "@/lib/types";
import { canManageBrand, useApi } from "@/lib/useApi";

const STEPS = ["Your business", "Location", "Products", "Customers", "Competitors", "Goals", "Budget", "Finish"];

const AGES = [
  { code: "under_18", label: "Under 18" },
  { code: "18_24", label: "18–24" },
  { code: "25_34", label: "25–34" },
  { code: "35_44", label: "35–44" },
  { code: "45_54", label: "45–54" },
  { code: "55_64", label: "55–64" },
  { code: "65_plus", label: "65+" },
];
const GENDERS = [
  { code: "everyone", label: "Everyone" },
  { code: "women", label: "Mostly women" },
  { code: "men", label: "Mostly men" },
];
const INCOMES = [
  { code: "low", label: "Low income" },
  { code: "middle", label: "Middle income" },
  { code: "high", label: "High income" },
  { code: "business_buyers", label: "Businesses" },
];

type Draft = Omit<BusinessProfile, "checklist" | "progress_percent" | "ready_to_complete" | "onboarding_completed_at">;

/** Only send what each step edits, so steps save independently. */
const STEP_FIELDS: (keyof Draft)[][] = [
  ["business_name", "industry", "description", "website"],
  ["headquarters", "operating_markets"],
  ["products_services"],
  ["target_customers", "customer_demographics"],
  ["competitors"],
  ["marketing_objectives", "marketing_channels"],
  ["monthly_budget", "budget_currency"],
  [],
];

function clean(field: keyof Draft, value: unknown): unknown {
  if (typeof value === "string") return value.trim() === "" ? null : value.trim();
  if (field === "products_services") return (value as Product[]).filter((p) => p.name.trim());
  if (field === "competitors")
    return (value as Competitor[])
      .filter((c) => c.name.trim())
      .map((c) => ({ ...c, website: c.website?.trim() ? c.website.trim() : null }));
  return value;
}

export default function OnboardingPage() {
  const router = useRouter();
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canEdit = canManageBrand(role);
  const catalog = useApi<Catalog>("/api/onboarding/catalog");
  const profile = useApi<BusinessProfile>("/api/business-profile");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [step, setStep] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (profile.data && !draft) {
      setDraft({ ...profile.data, customer_demographics: { age_ranges: [], genders: [], income_levels: [], notes: "", ...profile.data.customer_demographics } });
      setStep(profile.data.onboarding_completed_at ? 0 : Math.min(profile.data.onboarding_step, STEPS.length - 1));
    }
  }, [profile.data, draft]);

  if (catalog.error || profile.error) return <Alert tone="error">{catalog.error ?? profile.error}</Alert>;
  if (!catalog.data || !profile.data || !draft) return <PageSpinner />;
  const cat = catalog.data;
  const industry = cat.industries.find((i) => i.code === draft.industry);

  function set<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((d) => (d ? { ...d, [key]: value } : d));
  }

  async function save(next: number) {
    if (!draft) return;
    if (!canEdit) {
      setStep(next);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const body: Record<string, unknown> = { onboarding_step: Math.max(next, profile.data?.onboarding_step ?? 0) };
      for (const f of STEP_FIELDS[step]) body[f] = clean(f, draft[f]);
      if (step === 6 && !draft.monthly_budget) body.monthly_budget = null;
      const saved = await api<BusinessProfile>("/api/business-profile", { method: "PATCH", body });
      profile.setData(saved);
      setStep(next);
      window.scrollTo({ top: 0 });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not save. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  async function finish() {
    setSaving(true);
    setError(null);
    try {
      await api("/api/business-profile/complete", { method: "POST" });
      router.push("/brand?welcome=1");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not finish. Please try again.");
      setSaving(false);
    }
  }

  const products = draft.products_services.length ? draft.products_services : [{ name: "", description: "", price: "" }];
  const competitors = draft.competitors;
  const demo = draft.customer_demographics as Demographics;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Tell us about your business</h1>
        <p className="mt-1 text-sm text-muted">
          Your AI marketing team uses these answers for every plan and post. Each step saves on its own — you can stop and come back.
        </p>
      </div>

      <nav aria-label="Steps" className="overflow-x-auto">
        <ol className="flex min-w-max gap-2">
          {STEPS.map((label, i) => (
            <li key={label}>
              <button
                type="button"
                onClick={() => setStep(i)}
                aria-current={i === step ? "step" : undefined}
                className={`min-h-9 rounded-full px-3 text-xs font-medium ${
                  i === step ? "bg-brand-500 text-white" : i < step ? "bg-brand-50 text-brand-700" : "bg-slate-100 text-slate-600"
                }`}
              >
                {i + 1}. {label}
              </button>
            </li>
          ))}
        </ol>
      </nav>

      {!canEdit && <Alert tone="info">You can view these answers. Only an owner or admin can change them.</Alert>}
      {error && <Alert tone="error">{error}</Alert>}

      <Card title={`Step ${step + 1} of ${STEPS.length}: ${STEPS[step]}`}>
        <fieldset disabled={!canEdit || saving} className="flex flex-col gap-4">
          {step === 0 && (
            <>
              <TextField label="Business name" required maxLength={200} value={draft.business_name ?? ""} onChange={(e) => set("business_name", e.target.value)} />
              <SelectField
                label="Industry"
                value={draft.industry ?? ""}
                onChange={(e) => set("industry", e.target.value || null)}
                options={[{ value: "", label: "Choose your industry" }, ...cat.industries.map((i) => ({ value: i.code, label: i.label }))]}
              />
              <TextArea
                label="What does your business do?"
                hint="Two or three sentences, in your own words."
                maxLength={4000}
                value={draft.description ?? ""}
                onChange={(e) => set("description", e.target.value)}
              />
              <TextField label="Website (optional)" type="url" placeholder="https://" maxLength={300} value={draft.website ?? ""} onChange={(e) => set("website", e.target.value)} />
            </>
          )}

          {step === 1 && (
            <>
              <TextField label="Where are you based?" placeholder="e.g. Ibadan, Nigeria" maxLength={200} value={draft.headquarters ?? ""} onChange={(e) => set("headquarters", e.target.value)} />
              <ListEditor label="Where do you sell?" placeholder="e.g. Lagos" max={30} maxLength={100} value={draft.operating_markets} onChange={(v) => set("operating_markets", v)} />
            </>
          )}

          {step === 2 && (
            <>
              {products.map((p, i) => (
                <div key={i} className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-[1fr_1fr_140px]">
                  <TextField label={`Product or service ${i + 1}`} maxLength={120} value={p.name} onChange={(e) => set("products_services", products.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                  <TextField label="Short description" maxLength={1000} value={p.description} onChange={(e) => set("products_services", products.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)))} />
                  <TextField label="Price (optional)" maxLength={60} value={p.price} onChange={(e) => set("products_services", products.map((x, j) => (j === i ? { ...x, price: e.target.value } : x)))} />
                  {products.length > 1 && (
                    <Button type="button" variant="ghost" className="sm:col-span-3 sm:justify-self-start" onClick={() => set("products_services", products.filter((_, j) => j !== i))}>
                      Remove
                    </Button>
                  )}
                </div>
              ))}
              {products.length < 50 && (
                <Button type="button" variant="secondary" onClick={() => set("products_services", [...products, { name: "", description: "", price: "" }])}>
                  + Add another
                </Button>
              )}
            </>
          )}

          {step === 3 && (
            <>
              <TextArea label="Who are your customers?" hint="e.g. Office workers in Ibadan who want home-style food at lunch." maxLength={2000} value={draft.target_customers ?? ""} onChange={(e) => set("target_customers", e.target.value)} />
              <ChipPicker label="Age" options={AGES} value={demo.age_ranges ?? []} onChange={(v) => set("customer_demographics", { ...demo, age_ranges: v })} />
              <ChipPicker label="Gender" options={GENDERS} value={demo.genders ?? []} onChange={(v) => set("customer_demographics", { ...demo, genders: v })} />
              <ChipPicker label="Spending power" options={INCOMES} value={demo.income_levels ?? []} onChange={(v) => set("customer_demographics", { ...demo, income_levels: v })} />
            </>
          )}

          {step === 4 && (
            <>
              <p className="text-sm text-muted">Optional. Who else do your customers buy from?</p>
              {competitors.map((c, i) => (
                <div key={i} className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-3">
                  <TextField label="Name" maxLength={120} value={c.name} onChange={(e) => set("competitors", competitors.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                  <TextField label="Website (optional)" type="url" maxLength={300} value={c.website ?? ""} onChange={(e) => set("competitors", competitors.map((x, j) => (j === i ? { ...x, website: e.target.value } : x)))} />
                  <TextField label="Notes" maxLength={500} value={c.notes} onChange={(e) => set("competitors", competitors.map((x, j) => (j === i ? { ...x, notes: e.target.value } : x)))} />
                  <Button type="button" variant="ghost" className="sm:col-span-3 sm:justify-self-start" onClick={() => set("competitors", competitors.filter((_, j) => j !== i))}>
                    Remove
                  </Button>
                </div>
              ))}
              {competitors.length < 20 && (
                <Button type="button" variant="secondary" onClick={() => set("competitors", [...competitors, { name: "", website: "", notes: "" }])}>
                  + Add competitor
                </Button>
              )}
            </>
          )}

          {step === 5 && (
            <>
              <ChipPicker label="What do you want marketing to do?" options={cat.objectives} max={8} suggested={industry?.suggested_objectives} value={draft.marketing_objectives} onChange={(v) => set("marketing_objectives", v)} />
              <ChipPicker label="Where do you want to market?" options={cat.channels} max={14} suggested={industry?.suggested_channels} value={draft.marketing_channels} onChange={(v) => set("marketing_channels", v)} />
            </>
          )}

          {step === 6 && (
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField
                label="Monthly marketing budget (optional)"
                inputMode="decimal"
                placeholder="e.g. 150000"
                value={draft.monthly_budget ?? ""}
                onChange={(e) => set("monthly_budget", e.target.value.replace(/[^0-9.]/g, "") || null)}
              />
              <SelectField
                label="Currency"
                value={draft.budget_currency ?? ""}
                onChange={(e) => set("budget_currency", e.target.value || null)}
                options={[{ value: "", label: "Choose currency" }, ...cat.currencies.map((c) => ({ value: c.code, label: c.label }))]}
              />
            </div>
          )}

          {step === 7 && (
            <div className="flex flex-col gap-3">
              <p className="text-sm">
                Progress: <strong>{profile.data.progress_percent}%</strong>
              </p>
              <ul className="flex flex-col gap-2">
                {profile.data.checklist.map((c) => (
                  <li key={c.key} className="flex items-center gap-2 text-sm">
                    <span aria-hidden className={c.done ? "text-green-600" : "text-slate-400"}>
                      {c.done ? "✓" : "○"}
                    </span>
                    <span className={c.done ? "" : "text-muted"}>
                      {c.label}
                      {c.required ? "" : " (optional)"}
                    </span>
                    <span className="sr-only">{c.done ? "done" : "not done"}</span>
                  </li>
                ))}
              </ul>
              {profile.data.onboarding_completed_at && <Alert tone="success">Onboarding is complete. You can still change any answer.</Alert>}
            </div>
          )}
        </fieldset>

        <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-between">
          <Button type="button" variant="secondary" disabled={step === 0 || saving} onClick={() => setStep(step - 1)}>
            Back
          </Button>
          {step < STEPS.length - 1 ? (
            <Button type="button" loading={saving} onClick={() => save(step + 1)}>
              {canEdit ? "Save and continue" : "Next"}
            </Button>
          ) : profile.data.onboarding_completed_at ? (
            <Link href="/brand" className="inline-flex min-h-11 items-center justify-center rounded-lg bg-brand-500 px-4 text-sm font-semibold text-white">
              Go to Brand Centre
            </Link>
          ) : (
            <Button type="button" loading={saving} disabled={!canEdit || !profile.data.ready_to_complete} onClick={finish}>
              Finish onboarding
            </Button>
          )}
        </div>
      </Card>
    </div>
  );
}
