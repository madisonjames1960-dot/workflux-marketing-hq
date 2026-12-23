"use client";

import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Item = { key: string; group: string; label: string; status: "good" | "warn" | "bad" | "unknown"; found: string; fix: string; severity: "high" | "medium" | "low" };
type Result = {
  domain: string;
  checked_at: string | null;
  score?: number | null;
  items?: Item[];
  domain_expires_at?: string | null;
  manual_domain_expiry?: string | null;
  ssl_expires_at?: string | null;
};
type Health = { domains: string[]; results: Result[]; checking: boolean; next_check_at: string | null };

const GROUPS = ["Domain and certificate", "Website security", "Email", "Exposed files", "Software"];
const ICON: Record<Item["status"], string> = { good: "✅", warn: "⚠️", bad: "❌", unknown: "❔" };
const STATUS_WORD: Record<Item["status"], string> = { good: "good", warn: "could be better", bad: "needs fixing", unknown: "could not tell" };

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

function days(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const m = DATE_ONLY.exec(iso);
  if (m) {
    // A typed date: count calendar days from today, whatever the time of day.
    const now = new Date();
    const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((Date.UTC(+m[1], +m[2] - 1, +m[3]) - today) / 86_400_000);
  }
  return Math.ceil((new Date(iso).getTime() - Date.now()) / 86_400_000);
}

function shownDate(iso: string): string {
  const m = DATE_ONLY.exec(iso);
  return (m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(iso)).toLocaleDateString();
}

function ExpiryTile({ label, iso, typed }: { label: string; iso: string | null | undefined; typed?: boolean }) {
  const d = days(iso);
  const tone = d === null ? "text-muted" : d <= 30 ? "text-red-700" : d <= 60 ? "text-amber-800" : "text-green-800";
  return (
    <div className="rounded-xl border border-slate-200 bg-surface p-3">
      <p className="text-xs text-muted">{label}</p>
      {iso ? (
        <>
          <p className={`text-lg font-semibold ${tone}`}>{d !== null && d < 0 ? "Expired" : `${d} days left`}</p>
          <p className="text-xs text-muted">
            {shownDate(iso)}
            {typed ? " (date you entered)" : ""}
          </p>
        </>
      ) : (
        <p className="text-sm text-muted">Not known yet</p>
      )}
    </div>
  );
}

function scoreTone(score: number): "green" | "amber" | "red" {
  return score >= 80 ? "green" : score >= 50 ? "amber" : "red";
}

function DomainResult({ r, canManage, onChange }: { r: Result; canManage: boolean; onChange: () => void }) {
  const [date, setDate] = useState(r.manual_domain_expiry ?? "");
  const [msg, setMsg] = useState<string | null>(null);
  const items = r.items ?? [];
  const needsDate = !r.domain_expires_at && items.some((i) => i.key === "domain_expiry");
  const problems = items.filter((i) => i.status === "bad" || i.status === "warn").length;

  async function saveDate(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/api/brand-protection/health/expiry", { method: "PUT", body: { domain: r.domain, expires_on: date || null } });
      setMsg("Saved. You will be reminded 60, 30 and 7 days before.");
      onChange();
    } catch (err) {
      setMsg(err instanceof ApiError ? err.message : "Could not save.");
    }
  }

  return (
    <Card
      title={r.domain}
      description={r.checked_at ? `Checked ${new Date(r.checked_at).toLocaleString()} · ${problems ? `${problems} thing${problems === 1 ? "" : "s"} to improve` : "all good"}` : "Not checked yet"}
      actions={typeof r.score === "number" ? <Badge tone={scoreTone(r.score)}>{r.score}/100</Badge> : undefined}
    >
      {!r.checked_at ? (
        <p className="text-sm text-muted">The first check has not run yet.</p>
      ) : (
        <div className="flex flex-col gap-5" data-testid={`health-${r.domain}`}>
          <div className="grid grid-cols-2 gap-2">
            <ExpiryTile label="Domain name" iso={r.domain_expires_at ?? r.manual_domain_expiry ?? null} typed={!r.domain_expires_at && !!r.manual_domain_expiry} />
            <ExpiryTile label="Security certificate (SSL)" iso={r.ssl_expires_at} />
          </div>
          {needsDate && canManage && (
            <form onSubmit={saveDate} className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:flex-row sm:items-end">
              <TextField
                label="Domain expiry date (from your registrar)"
                className="flex-1"
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                hint="Your domain registry does not publish this date, so type it once and we will remind you."
              />
              <Button type="submit" variant="secondary">
                Save date
              </Button>
            </form>
          )}
          {msg && <Alert tone="info">{msg}</Alert>}
          {GROUPS.map((g) => {
            const rows = items.filter((i) => i.group === g);
            if (!rows.length) return null;
            return (
              <section key={g} aria-label={g}>
                <h3 className="mb-2 text-sm font-semibold">{g}</h3>
                <ul className="flex flex-col gap-2">
                  {rows.map((i) => (
                    <li key={i.key} className={`rounded-lg border p-3 text-sm ${i.status === "bad" ? "border-red-200 bg-red-50" : "border-slate-200 bg-surface"}`}>
                      <p className="flex items-start gap-2 font-medium">
                        <span aria-hidden>{ICON[i.status]}</span>
                        <span>
                          {i.label} <span className="sr-only">({STATUS_WORD[i.status]})</span>
                        </span>
                      </p>
                      {i.found && <p className="mt-1 text-xs text-muted [overflow-wrap:anywhere]">{i.found}</p>}
                      {i.fix && <p className="mt-1 text-slate-800">{i.fix}</p>}
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </Card>
  );
}

/** Website Health Check: safe, read-only checks of the business's own website and domain. */
export function WebsiteHealth({ canManage, onSetUp }: { canManage: boolean; onSetUp: () => void }) {
  const health = useApi<Health>("/api/brand-protection/health");
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const checking = health.data?.checking;

  useEffect(() => {
    if (!checking) return;
    const t = setInterval(health.reload, 5000);
    return () => clearInterval(t);
  }, [checking, health.reload]);

  async function checkNow() {
    setMsg(null);
    try {
      await api("/api/brand-protection/health/check", { method: "POST" });
      setMsg({ tone: "success", text: "Checking now. This takes about a minute." });
      health.reload();
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not start the check." });
    }
  }

  if (health.error) return <Alert tone="error">{health.error}</Alert>;
  if (!health.data) return <PageSpinner />;
  const h = health.data;
  return (
    <div className="flex flex-col gap-4">
      <Alert tone="info">
        Safe checks only: we look at your website the way any visitor or email server can (domain records, your security certificate, a few page requests). Nothing is
        attacked or changed. Checked every week; owners and admins get reminders 60, 30 and 7 days before your domain or certificate expires, plus a monthly report.
      </Alert>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      {h.domains.length === 0 ? (
        <Card title="Add your website first">
          <p className="text-sm text-muted">Website Health uses the website addresses you save in Brand Protection settings.</p>
          {canManage && (
            <Button className="mt-3" onClick={onSetUp}>
              Add my website address
            </Button>
          )}
        </Card>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            {canManage && (
              <Button variant="secondary" loading={checking} disabled={checking} onClick={checkNow}>
                {checking ? "Checking…" : "Check now"}
              </Button>
            )}
            {h.next_check_at && !checking && <span className="text-xs text-muted">Next automatic check: {new Date(h.next_check_at).toLocaleDateString()}</span>}
          </div>
          {h.results.map((r) => (
            <DomainResult key={r.domain} r={r} canManage={canManage} onChange={health.reload} />
          ))}
        </>
      )}
    </div>
  );
}
