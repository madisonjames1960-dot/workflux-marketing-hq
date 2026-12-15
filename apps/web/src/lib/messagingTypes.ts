export type Channel = "email" | "sms";

export type Filters = { stages: string[]; tags: string[]; sources: string[] };

export type ChannelReach = {
  matched: number;
  eligible: number;
  no_consent: number;
  no_address: number;
  do_not_contact: number;
  duplicates: number;
  sample: { name: string; address: string }[];
};

export type Reach = Record<Channel, ChannelReach>;

export type Audience = {
  id: string;
  name: string;
  description: string;
  filters: Filters;
  created_at: string;
  updated_at: string;
  reach?: Record<Channel, Partial<ChannelReach> & { eligible: number }>;
};

export type MessagingOverview = {
  leads: number;
  with_consent: number;
  tags: string[];
  stages: string[];
  sources: string[];
  do_not_contact: Record<Channel, number>;
};

export type DoNotContactItem = {
  id: string;
  channel: Channel;
  value: string;
  reason: "unsubscribed" | "stop_reply" | "complained" | "bounced" | "manual";
  note: string;
  removable: boolean;
  created_at: string;
};

export const CHANNEL_LABEL: Record<Channel, string> = { email: "Email", sms: "SMS" };

export const REASON_LABEL: Record<DoNotContactItem["reason"], string> = {
  unsubscribed: "Unsubscribed",
  stop_reply: "Replied STOP",
  complained: "Reported as spam",
  bounced: "Address does not work",
  manual: "Added by your team",
};

export const CONSENT_SOURCE_LABEL: Record<string, string> = {
  web_form: "on your website form",
  import: "in an imported list",
  manual: "recorded by your team",
};

/** "Stage: Won · Tags: VIP" — plain summary of an audience's filters. */
export function describeFilters(f: Filters, stageLabel: (s: string) => string, sourceLabel: (s: string) => string): string {
  const parts = [
    f.stages.length ? `Stage: ${f.stages.map(stageLabel).join(", ")}` : "",
    f.tags.length ? `Tags: ${f.tags.join(", ")}` : "",
    f.sources.length ? `From: ${f.sources.map(sourceLabel).join(", ")}` : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "Everyone in your leads";
}

export type CampaignStatus = "draft" | "in_review" | "changes_requested" | "approved" | "scheduled" | "sending" | "sent" | "cancelled" | "failed";

export type Campaign = {
  id: string;
  name: string;
  channel: Channel;
  audience_id: string | null;
  audience_name: string | null;
  subject: string;
  body: string;
  sms_opt_out: boolean;
  status: CampaignStatus;
  review_note: string;
  history: { action: string; by: string; at: string; note: string }[];
  approved_at: string | null;
  scheduled_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  send_note?: string;
  created_at: string;
  updated_at: string;
};

export type CampaignReport = {
  total: number;
  queued: number;
  sent: number;
  delivered: number;
  failed: number;
  skipped: number;
  opened: number;
  clicked: number;
  unsubscribed: number;
  via_backup: number;
  retrying: number;
};

export type DeliveryRow = { name: string; address: string; status: string; error: string | null; attempts: number; via: string | null; sent_at: string | null; lead_id: string | null };

export type Sample = {
  name: string;
  address: string;
  subject?: string;
  text: string;
  html?: string;
  segments?: { encoding: string; characters: number; segments: number; per_segment: number; unicode_characters: string[] };
};

export type CampaignCheck = { issues: string[]; notes: string[]; reach: ChannelReach | null; samples: Sample[] };

export const CAMPAIGN_STATUS: Record<CampaignStatus, { label: string; tone: "neutral" | "brand" | "green" | "amber" | "red" }> = {
  draft: { label: "Draft", tone: "neutral" },
  in_review: { label: "Waiting for approval", tone: "amber" },
  changes_requested: { label: "Changes requested", tone: "red" },
  approved: { label: "Approved", tone: "green" },
  scheduled: { label: "Scheduled", tone: "brand" },
  sending: { label: "Sending", tone: "brand" },
  sent: { label: "Sent", tone: "green" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  failed: { label: "Failed", tone: "red" },
};

export const HISTORY_LABEL: Record<string, string> = {
  created: "Created",
  submit: "Sent for approval",
  approve: "Approved",
  request_changes: "Changes requested",
  edited_after_review: "Edited after review (needs approval again)",
  test_sent: "Test sent",
  send_now: "Sending started",
  scheduled: "Scheduled",
  unscheduled: "Schedule removed",
  cancelled: "Stopped",
};

/** Auto-fill fields, with the fallback inserted by the buttons. */
export const MERGE_FIELDS: { label: string; tag: string }[] = [
  { label: "First name", tag: "{{first_name|there}}" },
  { label: "Full name", tag: "{{name}}" },
  { label: "Company", tag: "{{company}}" },
  { label: "Your business name", tag: "{{business_name}}" },
];
