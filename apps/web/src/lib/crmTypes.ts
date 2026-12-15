export type Lead = {
  id: string;
  name: string;
  email: string | null;
  phone: string | null;
  company: string | null;
  job_title: string | null;
  linkedin_url: string | null;
  source: string;
  stage: "new" | "contacted" | "qualified" | "proposal" | "won" | "lost";
  interest: string;
  value: string | null;
  currency: string | null;
  tags: string[];
  next_follow_up: string | null;
  campaign_id: string | null;
  marketing_consent: boolean;
  consent_at?: string | null;
  consent_source?: string | null;
  won_at: string | null;
  lost_reason: string | null;
  created_at: string;
  updated_at: string;
};
export type Activity = { kind: string; body: string; details: Record<string, unknown>; actor_user_id: string | null; created_at: string };

export const STAGES = [
  { value: "new", label: "New", tone: "brand" },
  { value: "contacted", label: "Contacted", tone: "neutral" },
  { value: "qualified", label: "Qualified", tone: "amber" },
  { value: "proposal", label: "Quote sent", tone: "amber" },
  { value: "won", label: "Won", tone: "green" },
  { value: "lost", label: "Lost", tone: "red" },
] as const;
export const STAGE = Object.fromEntries(STAGES.map((s) => [s.value, s])) as Record<Lead["stage"], (typeof STAGES)[number]>;

export const SOURCES = [
  ["manual", "Added by hand"],
  ["web_form", "Website form"],
  ["whatsapp", "WhatsApp"],
  ["instagram", "Instagram"],
  ["facebook", "Facebook"],
  ["referral", "Referral"],
  ["walk_in", "Walk-in"],
  ["phone", "Phone call"],
  ["email", "Email"],
  ["ads", "Ads"],
  ["import", "Imported"],
  ["other", "Other"],
  ["found_by_ai", "Found with Monid"],
].map(([value, label]) => ({ value, label }));
export const SOURCE_LABEL: Record<string, string> = Object.fromEntries(SOURCES.map((s) => [s.value, s.label]));
