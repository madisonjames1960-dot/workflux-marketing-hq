/** Shapes returned by the backend for Phase 2 (business, brand, files, knowledge). */

export type Option = { code: string; label: string };

export type Catalog = {
  industries: (Option & { suggested_objectives: string[]; suggested_channels: string[] })[];
  objectives: Option[];
  channels: Option[];
  currencies: Option[];
  tone_traits: string[];
};

export type Product = { name: string; description: string; price: string };
export type Competitor = { name: string; website?: string | null; notes: string };
export type Demographics = { age_ranges: string[]; genders: string[]; income_levels: string[]; notes: string };

export type ChecklistItem = { key: string; label: string; required: boolean; done: boolean };

export type BusinessProfile = {
  business_name: string | null;
  industry: string | null;
  description: string | null;
  website: string | null;
  headquarters: string | null;
  operating_markets: string[];
  products_services: Product[];
  target_customers: string | null;
  customer_demographics: Partial<Demographics>;
  competitors: Competitor[];
  marketing_objectives: string[];
  marketing_channels: string[];
  monthly_budget: string | null;
  budget_currency: string | null;
  onboarding_step: number;
  onboarding_completed_at: string | null;
  checklist: ChecklistItem[];
  progress_percent: number;
  ready_to_complete: boolean;
};

export type Colour = { name: string; hex: string; usage: string };
export type Font = { name: string; usage: string };

export type BrandProfile = {
  has_guidelines: boolean | null;
  tagline: string | null;
  mission: string | null;
  positioning: string | null;
  values: string[];
  tone_traits: string[];
  tone_do: string[];
  tone_dont: string[];
  words_to_avoid: string[];
  colours: Colour[];
  fonts: Font[];
  logo_asset_id: string | null;
  logo_url: string | null;
};

export type BrandSuggestions = {
  tone_traits: string[];
  tone_do: string[];
  tone_dont: string[];
  colours: Colour[];
  fonts: Font[];
  values: string[];
  mission_starter: string;
};

export type BrandGuide = {
  workspace: { id: string; name: string };
  business: Omit<BusinessProfile, "checklist" | "progress_percent" | "ready_to_complete" | "onboarding_step">;
  brand: BrandProfile;
  industry_label: string | null;
  objective_labels: string[];
  channel_labels: string[];
  missing: string[];
};

export type Asset = {
  id: string;
  kind: "logo" | "image" | "brand_guidelines" | "other";
  title: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  created_at: string;
};

export type KnowledgeDoc = {
  id: string;
  title: string;
  source: "upload" | "text";
  filename: string | null;
  content_type: string | null;
  size_bytes: number;
  char_count: number;
  status: string;
  approval_status: "pending" | "approved" | "rejected";
  reviewed_at: string | null;
  created_at: string;
};

export type SearchHit = { document_id: string; title: string; position: number; rank: number; snippet: string };

export type Workspace = { id: string; organization_id: string; name: string; slug: string; is_default: boolean };

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
