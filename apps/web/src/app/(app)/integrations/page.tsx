"use client";

import { useEffect, useState } from "react";

import { SocialProfiles } from "@/components/social/SocialProfiles";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

export type Account = { id: string; provider: string; name: string; status: "active" | "error" | "disabled"; last_error: string | null; target: string | null; created_at: string };
type Overview = { accounts: Account[]; lead_finder: Account | null; available: { provider: string; label: string; ready: boolean; note?: string }[] };

const STATUS = { active: ["Working", "green"], error: ["Problem", "red"], disabled: ["Switched off", "neutral"] } as const;

export default function IntegrationsPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canManage = role === "owner" || role === "admin";
  const data = useApi<Overview>("/api/integrations");
  const [hook, setHook] = useState({ name: "Zapier", url: "" });
  const [secret, setSecret] = useState<string | null>(null);
  const [monidKey, setMonidKey] = useState("");
  const [msg, setMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);

  useEffect(() => {
    const p = new URLSearchParams(window.location.search).get("facebook");
    if (p === "connected") setMsg({ tone: "success", text: "Facebook Page connected." });
    if (p === "cancelled") setMsg({ tone: "info", text: "Facebook connection was cancelled." });
    if (p === "failed") setMsg({ tone: "error", text: "Facebook connection failed. Please try again." });
  }, []);

  async function run(fn: () => Promise<unknown>, ok?: string) {
    setMsg(null);
    try {
      await fn();
      if (ok) setMsg({ tone: "success", text: ok });
      data.reload();
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    }
  }

  if (data.error) return <Alert tone="error">{data.error}</Alert>;
  if (!data.data) return <PageSpinner />;
  const fb = data.data.available.find((a) => a.provider === "facebook_page");

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Integrations</h1>
        <p className="mt-1 text-sm text-muted">Connect where your approved content is posted automatically.</p>
      </div>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      <SocialProfiles canManage={canManage} />
      {!canManage && <Alert tone="info">Only owners and admins can change connections.</Alert>}

      <Card title="Your connections">
        {data.data.accounts.length === 0 ? (
          <p className="text-sm text-muted">Nothing connected yet.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {data.data.accounts.map((a) => {
              const [label, tone] = STATUS[a.status];
              return (
                <li key={a.id} className="flex flex-col gap-2 rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="min-w-0">
                      <span className="block font-medium">{a.name}</span>
                      <span className="block text-xs text-muted">
                        {a.provider === "webhook" ? "Webhook" : "Facebook Page"} · {a.target}
                      </span>
                    </span>
                    <Badge tone={tone}>{label}</Badge>
                  </div>
                  {a.last_error && <p className="text-xs text-red-700">{a.last_error}</p>}
                  {canManage && (
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" onClick={() => run(async () => {
                        const r = await api<{ ok: boolean; message: string }>(`/api/integrations/${a.id}/test`, { method: "POST" });
                        setTimeout(() => setMsg({ tone: r.ok ? "success" : "error", text: r.message }), 0);
                      })}>
                        Test
                      </Button>
                      <Button variant="ghost" onClick={() => run(() => api(`/api/integrations/${a.id}`, { method: "PATCH", body: { status: a.status === "disabled" ? "active" : "disabled" } }), "Saved.")}>
                        {a.status === "disabled" ? "Switch on" : "Switch off"}
                      </Button>
                      <Button variant="ghost" onClick={() => run(() => api(`/api/integrations/${a.id}`, { method: "DELETE" }), "Removed.")}>
                        Remove
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      {canManage && (
        <Card title="Monid (find new leads)" description="Your own Monid key lets Ngozi find people for you on the Leads page. Each business uses its own key and free searches.">
          {data.data.lead_finder ? (
            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm">Connected · {data.data.lead_finder.target}</span>
                <Badge tone={STATUS[data.data.lead_finder.status][1]}>{STATUS[data.data.lead_finder.status][0]}</Badge>
              </div>
              {data.data.lead_finder.last_error && <p className="text-xs text-red-700">{data.data.lead_finder.last_error}</p>}
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" onClick={() => run(async () => {
                  const r = await api<{ ok: boolean; message: string }>(`/api/integrations/${data.data!.lead_finder!.id}/test`, { method: "POST" });
                  setTimeout(() => setMsg({ tone: r.ok ? "success" : "error", text: r.message }), 0);
                })}>
                  Test
                </Button>
                <Button variant="ghost" onClick={() => run(() => api(`/api/integrations/${data.data!.lead_finder!.id}`, { method: "DELETE" }), "Monid key removed.")}>
                  Remove
                </Button>
              </div>
            </div>
          ) : (
            <p className="text-sm text-muted">
              Not connected. Create a free key at{" "}
              <a href="https://app.monid.ai" target="_blank" rel="noopener noreferrer" className="font-semibold underline">
                app.monid.ai
              </a>
              , then paste it here.
            </p>
          )}
          <form
            className="mt-4 flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await api("/api/integrations/monid", { method: "PUT", body: { api_key: monidKey.trim() } });
                setMonidKey("");
              }, "Monid key checked and saved.");
            }}
          >
            <TextField
              label={data.data.lead_finder ? "Replace the key" : "Monid key"}
              hint="Starts with monid_live_. It is stored encrypted and never shown again."
              type="password"
              autoComplete="off"
              spellCheck={false}
              required
              minLength={10}
              maxLength={300}
              value={monidKey}
              onChange={(e) => setMonidKey(e.target.value)}
            />
            <Button type="submit">{data.data.lead_finder ? "Save new key" : "Connect Monid"}</Button>
          </form>
        </Card>
      )}

      {canManage && (
        <Card title="Facebook Page" description="Post approved content straight to your Facebook Page.">
          {fb?.ready ? (
            <Button onClick={() => run(async () => {
              const r = await api<{ url: string }>("/api/integrations/facebook/start", { method: "POST" });
              window.location.href = r.url;
            })}>
              Connect Facebook Page
            </Button>
          ) : (
            <Alert tone="info">Not available yet: the platform owner must add the Meta app keys first.</Alert>
          )}
        </Card>
      )}

      {canManage && (
        <Card title="Webhook (Zapier, Make, n8n or your own server)" description="We send each post to this address, signed, when it goes out. Use it to post to Instagram, LinkedIn, X, TikTok and more through Zapier or Make.">
          {secret && (
            <Alert tone="success">
              Connected. Your signing secret (copy it now, it is shown only once): <code className="break-all font-mono text-xs">{secret}</code>
            </Alert>
          )}
          <form
            className="mt-2 flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                const r = await api<{ signing_secret: string }>("/api/integrations/webhook", { method: "POST", body: hook });
                setSecret(r.signing_secret);
                setHook({ name: "Zapier", url: "" });
              });
            }}
          >
            <TextField label="Name" required maxLength={200} value={hook.name} onChange={(e) => setHook({ ...hook, name: e.target.value })} />
            <TextField label="Webhook address (https://…)" required type="url" maxLength={500} value={hook.url} onChange={(e) => setHook({ ...hook, url: e.target.value })} />
            <Button type="submit">Connect webhook</Button>
          </form>
        </Card>
      )}

      <Card title="Coming next">
        <ul className="flex flex-col gap-1 text-sm">
          {data.data.available
            .filter((a) => !["webhook", "facebook_page"].includes(a.provider))
            .map((a) => (
              <li key={a.provider}>
                <strong>{a.label}</strong>
                {a.note ? ` — ${a.note}` : ""}
              </li>
            ))}
        </ul>
      </Card>
    </div>
  );
}
