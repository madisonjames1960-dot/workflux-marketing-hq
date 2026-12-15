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
