"use client";

import { useState } from "react";

import { Audiences } from "@/components/messaging/Audiences";
import { Campaigns } from "@/components/messaging/Campaigns";
import { DoNotContact } from "@/components/messaging/DoNotContact";
import { SendingAccounts } from "@/components/messaging/SendingAccounts";
import type { MessagingOverview } from "@/lib/messagingTypes";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

const TABS = [
  ["campaigns", "Campaigns"],
  ["audiences", "Audiences"],
  ["do-not-contact", "Do-not-contact list"],
  ["accounts", "Sending accounts"],
] as const;

export default function MessagingPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canEdit = role === "owner" || role === "admin" || role === "member";
  const canManage = role === "owner" || role === "admin";
  const overview = useApi<MessagingOverview>("/api/messaging/overview");
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("campaigns");

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Email &amp; SMS</h1>
        <p className="mt-1 text-sm text-muted">Send emails and text messages to customers who agreed to hear from you.</p>
      </div>
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Email and SMS sections">
        {TABS.map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={tab === value}
            onClick={() => setTab(value)}
            className={`min-h-10 rounded-full px-4 text-sm ${tab === value ? "bg-brand-500 text-white" : "bg-slate-100"}`}
          >
            {label}
            {value === "do-not-contact" && overview.data && (
              <span className="ml-1 opacity-80">({overview.data.do_not_contact.email + overview.data.do_not_contact.sms})</span>
            )}
          </button>
        ))}
      </div>
      {tab === "campaigns" && <Campaigns canEdit={canEdit} />}
      {tab === "audiences" && <Audiences canEdit={canEdit} overview={overview.data} />}
      {tab === "do-not-contact" && <DoNotContact canAdd={canEdit} canRemove={canManage} onChange={overview.reload} />}
      {tab === "accounts" && <SendingAccounts canManage={canManage} />}
    </div>
  );
}
