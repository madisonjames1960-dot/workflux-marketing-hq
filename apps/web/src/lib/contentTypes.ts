export type ContentStatus = "draft" | "in_review" | "changes_requested" | "approved" | "scheduled" | "published" | "archived";
export type ContentItem = {
  id: string;
  campaign_id: string | null;
  kind: string;
  channel: string | null;
  title: string;
  body: string;
  notes: string;
  status: ContentStatus;
  version: number;
  scheduled_for: string | null;
  published_at: string | null;
  source_job_id: string | null;
  publish_account_id: string | null;
  created_at: string;
  updated_at: string;
};
export type Review = { action: string; comment: string; version: number; actor_user_id: string | null; created_at: string };
export type Campaign = {
  id: string;
  name: string;
  objective: string | null;
  description: string;
  start_date: string | null;
  end_date: string | null;
  channels: string[];
  budget: string | null;
  currency: string | null;
  status: "planning" | "active" | "paused" | "completed";
  plan_id: string | null;
  created_at: string;
  content_count?: number;
};
export type Plan = { id: string; title: string; period_start: string | null; summary: string; data: Record<string, unknown>; status: "draft" | "active" | "archived"; source_job_id: string | null; created_at: string };

export const KINDS = [
  { value: "social_post", label: "Social post" },
  { value: "blog_post", label: "Blog post" },
  { value: "email", label: "Email" },
  { value: "whatsapp", label: "WhatsApp message" },
  { value: "ad", label: "Ad" },
  { value: "design_brief", label: "Design brief" },
  { value: "other", label: "Other" },
];
export const KIND_LABEL: Record<string, string> = Object.fromEntries(KINDS.map((k) => [k.value, k.label]));

export const STATUS: Record<ContentStatus, { label: string; tone: "neutral" | "brand" | "green" | "amber" | "red" }> = {
  draft: { label: "Draft", tone: "neutral" },
  in_review: { label: "Waiting for approval", tone: "amber" },
  changes_requested: { label: "Changes requested", tone: "red" },
  approved: { label: "Approved", tone: "green" },
  scheduled: { label: "Scheduled", tone: "brand" },
  published: { label: "Published", tone: "green" },
  archived: { label: "Archived", tone: "neutral" },
};

export const HISTORY_LABEL: Record<string, string> = {
  submitted: "Sent for approval",
  approved: "Approved",
  changes_requested: "Changes requested",
  scheduled: "Scheduled",
  unscheduled: "Unscheduled",
  published: "Marked as published",
  reopened: "Back to draft",
  archived: "Archived",
};

export function useRoles(role: string | undefined) {
  return {
    canCreate: role === "owner" || role === "admin" || role === "member",
    canApprove: role === "owner" || role === "admin",
  };
}

export function fmtDateTime(iso: string | null) {
  return iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
}

/** Value for <input type="datetime-local"> (local time, no seconds). */
export function toLocalInput(d: Date) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export const CAMPAIGN_STATUS = { planning: ["Planning", "neutral"], active: ["Running", "green"], paused: ["Paused", "amber"], completed: ["Finished", "brand"] } as const;
