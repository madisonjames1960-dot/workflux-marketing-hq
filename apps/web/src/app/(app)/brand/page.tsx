"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { PageSpinner } from "@/components/ui/Spinner";
import { useSession } from "@/lib/session";
import type { Asset, BrandGuide, BrandProfile, Catalog, KnowledgeDoc } from "@/lib/types";
import { canManageBrand, useApi } from "@/lib/useApi";

import { FilesTab } from "./FilesTab";
import { IdentityTab } from "./IdentityTab";
import { KnowledgeTab } from "./KnowledgeTab";

const TABS = [
  { key: "identity", label: "Brand identity" },
  { key: "files", label: "Files" },
  { key: "knowledge", label: "Knowledge" },
  { key: "guide", label: "Brand guide" },
] as const;
type Tab = (typeof TABS)[number]["key"];

function GuideTab({ guide }: { guide: BrandGuide }) {
  const { business: b, brand } = guide;
  const row = (label: string, value: React.ReactNode) =>
    value && (!Array.isArray(value) || value.length) ? (
      <div className="grid gap-1 border-b border-slate-100 py-3 sm:grid-cols-[200px_1fr]">
        <dt className="text-sm font-medium text-muted">{label}</dt>
        <dd className="text-sm">{Array.isArray(value) ? value.join(", ") : value}</dd>
      </div>
    ) : null;
  return (
    <div className="flex flex-col gap-4">
      {guide.missing.length > 0 && <Alert tone="warning">Still missing: {guide.missing.join(", ")}.</Alert>}
      <Card
        title={b.business_name ?? guide.workspace.name}
        description={brand.tagline ?? undefined}
        actions={
          <button onClick={() => window.print()} className="min-h-10 rounded-lg border border-slate-300 px-3 text-sm font-medium print:hidden">
            Print or save as PDF
          </button>
        }
      >
        {brand.logo_url && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={brand.logo_url} alt="Logo" className="mb-4 max-h-24 max-w-[200px] object-contain" />
        )}
        <dl>
          {row("Industry", guide.industry_label)}
          {row("What we do", b.description)}
          {row("Mission", brand.mission)}
          {row("What makes us different", brand.positioning)}
          {row("Values", brand.values)}
          {row("Customers", b.target_customers)}
          {row("Products and services", b.products_services.map((p) => p.name))}
          {row("Goals", guide.objective_labels)}
          {row("Channels", guide.channel_labels)}
          {row("Tone", brand.tone_traits)}
          {row("Always", brand.tone_do)}
          {row("Never", brand.tone_dont)}
          {row("Words to avoid", brand.words_to_avoid)}
          {row(
            "Colours",
            brand.colours.length ? (
              <ul className="flex flex-wrap gap-3">
                {brand.colours.map((c) => (
                  <li key={c.hex + c.name} className="flex items-center gap-2">
                    <span className="h-6 w-6 rounded border border-slate-200" style={{ background: c.hex }} aria-hidden />
                    {c.name} <span className="text-muted">{c.hex}</span>
                  </li>
                ))}
              </ul>
            ) : null,
          )}
          {row("Fonts", brand.fonts.map((f) => (f.usage ? `${f.name} (${f.usage})` : f.name)))}
        </dl>
      </Card>
    </div>
  );
}

export default function BrandCentrePage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canEdit = canManageBrand(role);
  const [tab, setTab] = useState<Tab>("identity");
  const [welcome, setWelcome] = useState(false);
  const catalog = useApi<Catalog>("/api/onboarding/catalog");
  const brand = useApi<BrandProfile>("/api/brand-profile");
  const assets = useApi<Asset[]>("/api/brand-assets");
  const docs = useApi<KnowledgeDoc[]>("/api/knowledge");
  const guide = useApi<BrandGuide>(tab === "guide" ? "/api/brand-guide" : null);
  const profile = useApi<{ onboarding_completed_at: string | null; progress_percent: number }>("/api/business-profile");

  useEffect(() => {
    setWelcome(new URLSearchParams(window.location.search).get("welcome") === "1");
  }, []);

  const error = catalog.error ?? brand.error ?? assets.error ?? docs.error;
  if (error) return <Alert tone="error">{error}</Alert>;
  if (!catalog.data || !brand.data || !assets.data || !docs.data) return <PageSpinner />;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Brand Centre</h1>
        <p className="mt-1 text-sm text-muted">Everything your AI marketing team needs to stay on-brand.</p>
      </div>
      {welcome && <Alert tone="success">Onboarding complete. Now set up your brand, then add your logo and knowledge.</Alert>}
      {profile.data && !profile.data.onboarding_completed_at && (
        <Alert tone="warning">
          Your business profile is {profile.data.progress_percent}% done.{" "}
          <Link href="/onboarding" className="font-semibold underline">
            Finish it
          </Link>
        </Alert>
      )}

      <div role="tablist" aria-label="Brand Centre" className="flex gap-1 overflow-x-auto border-b border-slate-200">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            id={`tab-${t.key}`}
            aria-selected={tab === t.key}
            aria-controls={`panel-${t.key}`}
            onClick={() => setTab(t.key)}
            className={`min-h-11 whitespace-nowrap border-b-2 px-3 text-sm font-medium ${tab === t.key ? "border-brand-500 text-brand-300" : "border-transparent text-slate-600 hover:text-ink"}`}
          >
            {t.label}
            {t.key === "files" && ` (${assets.data!.length})`}
            {t.key === "knowledge" && ` (${docs.data!.length})`}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "identity" && <IdentityTab brand={brand.data} catalog={catalog.data} canEdit={canEdit} onSaved={brand.setData} />}
        {tab === "files" && (
          <FilesTab
            assets={assets.data}
            brand={brand.data}
            canEdit={canEdit}
            onChanged={() => {
              assets.reload();
              brand.reload();
            }}
          />
        )}
        {tab === "knowledge" && <KnowledgeTab docs={docs.data} canEdit={canEdit} onChanged={docs.reload} />}
        {tab === "guide" && (guide.data ? <GuideTab guide={guide.data} /> : guide.error ? <Alert tone="error">{guide.error}</Alert> : <PageSpinner />)}
      </div>
    </div>
  );
}
