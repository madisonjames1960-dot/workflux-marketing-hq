"use client";

import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { ApiError, api } from "@/lib/api";
import type { Campaign, CampaignReport, DeliveryRow } from "@/lib/messagingTypes";

/** "2026-12-20T09:30" (the phone's own time) -> ISO with the phone's time zone. */
function toIso(local: string): string | null {
  const d = new Date(local);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

function inputValue(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Send now or schedule an approved campaign (owners and admins). */
export function SendCard({ campaign, reach, onDone }: { campaign: Campaign; reach: number; onDone: () => void }) {
  const [mode, setMode] = useState<"now" | "later">("now");
  const [when, setWhen] = useState(() => inputValue(new Date(Date.now() + 60 * 60 * 1000)));
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const what = campaign.channel === "sms" ? "SMS" : "email";

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const at = mode === "later" ? toIso(when) : null;
      if (mode === "later" && !at) throw new Error("Pick a date and time");
      await api(`/api/messaging/campaigns/${campaign.id}/send`, { method: "POST", body: at ? { at } : {} });
      setConfirm(false);
      onDone();
    } catch (e) {
      setError(e instanceof ApiError || e instanceof Error ? e.message : "Could not send.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Send" description={`Goes to ${reach} ${reach === 1 ? "person" : "people"} right now in this audience. Anyone who opts out before their turn is skipped.`}>
      <div className="flex flex-col gap-4">
        {error && <Alert tone="error">{error}</Alert>}
        <fieldset className="flex flex-col gap-2">
          <legend className="sr-only">When</legend>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="when" checked={mode === "now"} onChange={() => setMode("now")} /> Send now
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="when" checked={mode === "later"} onChange={() => setMode("later")} /> Schedule for later
          </label>
        </fieldset>
        {mode === "later" && <TextField label="Date and time (your time)" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />}
        {confirm ? (
          <div className="flex flex-col gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <p className="text-sm">
              {mode === "now" ? `Send this ${what} to ${reach} people now?` : `Schedule this ${what} for ${new Date(when).toLocaleString()}?`} It cannot be unsent.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button loading={busy} onClick={send}>
                {mode === "now" ? "Yes, send now" : "Yes, schedule it"}
              </Button>
              <Button variant="ghost" onClick={() => setConfirm(false)}>
                Not yet
              </Button>
            </div>
          </div>
        ) : (
          <div>
            <Button onClick={() => setConfirm(true)} disabled={reach === 0}>
              {mode === "now" ? "Send now…" : "Schedule…"}
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}

function Stat({ label, value, hint }: { label: string; value: number | string; hint?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface p-3">
      <p className="text-xl font-semibold">{value}</p>
      <p className="text-xs text-muted">{label}</p>
      {hint && <p className="mt-0.5 text-[11px] text-muted">{hint}</p>}
    </div>
  );
}

const pct = (n: number, of: number) => (of ? `${Math.round((n / of) * 100)}%` : "–");

/** What happened, updating every few seconds while it sends. */
export function ReportCard({ campaign, report, canStop, onChange }: { campaign: Campaign; report: CampaignReport; canStop: boolean; onChange: () => void }) {
  const [show, setShow] = useState<"failed" | "skipped" | null>(null);
  const [rows, setRows] = useState<DeliveryRow[] | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = campaign.status === "sending" || campaign.status === "scheduled";
  const done = report.sent + report.failed + report.skipped;

  useEffect(() => {
    if (!active) return;
    const t = setInterval(onChange, 10_000);
    return () => clearInterval(t);
  }, [active, onChange]);

  useEffect(() => {
    if (!show) return;
    api<DeliveryRow[]>(`/api/messaging/campaigns/${campaign.id}/deliveries?show=${show}`)
      .then(setRows)
      .catch(() => setRows([]));
  }, [show, campaign.id, report.failed, report.skipped]);

  async function stop() {
    try {
      await api(`/api/messaging/campaigns/${campaign.id}/cancel`, { method: "POST" });
      setConfirm(false);
      onChange();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not stop.");
    }
  }

  const email = campaign.channel === "email";
  return (
    <Card title="Results" description={campaign.started_at ? `Started ${new Date(campaign.started_at).toLocaleString()}${campaign.finished_at ? ` · finished ${new Date(campaign.finished_at).toLocaleString()}` : ""}` : undefined}>
      <div className="flex flex-col gap-4" data-testid="report">
        {error && <Alert tone="error">{error}</Alert>}
        {campaign.status === "scheduled" && !campaign.started_at && campaign.scheduled_at && (
          <Alert tone="info">Scheduled for {new Date(campaign.scheduled_at).toLocaleString()}. It starts by itself (when the server is awake).</Alert>
        )}
        {campaign.send_note && <Alert tone={campaign.status === "failed" ? "error" : "warning"}>{campaign.send_note}</Alert>}
        {report.total > 0 && (
          <div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuemin={0} aria-valuemax={report.total} aria-valuenow={done} aria-label="Sending progress">
              <div className="h-full bg-brand-500 transition-all" style={{ width: pct(done, report.total) }} />
            </div>
            <p className="mt-1 text-xs text-muted">
              {done} of {report.total} done{report.queued ? ` · ${report.queued} still to send` : ""}
              {report.retrying ? ` (${report.retrying} will be tried again)` : ""}
            </p>
          </div>
        )}
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label="Sent" value={report.sent} />
          {email ? (
            <>
              <Stat label="Opened" value={report.opened} hint={report.sent ? `${pct(report.opened, report.sent)} · approximate` : undefined} />
              <Stat label="Clicked" value={report.clicked} hint={report.sent ? pct(report.clicked, report.sent) : undefined} />
            </>
          ) : (
            <Stat label="Delivered" value={report.delivered} hint="Twilio reports this" />
          )}
          <Stat label="Unsubscribed" value={report.unsubscribed} />
          <Stat label="Failed" value={report.failed} />
          <Stat label="Skipped" value={report.skipped} hint="opted out or changed" />
          {report.via_backup > 0 && <Stat label="Sent by backup" value={report.via_backup} />}
        </div>
        <div className="flex flex-wrap gap-2">
          {report.failed > 0 && (
            <Button variant="secondary" onClick={() => setShow(show === "failed" ? null : "failed")}>
              {show === "failed" ? "Hide" : "See"} failed
            </Button>
          )}
          {report.skipped > 0 && (
            <Button variant="secondary" onClick={() => setShow(show === "skipped" ? null : "skipped")}>
              {show === "skipped" ? "Hide" : "See"} skipped
            </Button>
          )}
          {canStop &&
            active &&
            (confirm ? (
              <Button variant="danger" onClick={stop}>
                {campaign.started_at ? "Yes, stop sending" : "Yes, remove the schedule"}
              </Button>
            ) : (
              <Button variant="ghost" onClick={() => setConfirm(true)}>
                {campaign.started_at ? "Stop sending" : "Remove schedule"}
              </Button>
            ))}
        </div>
        {show && rows && (
          <ul className="flex flex-col gap-2" data-testid={`rows-${show}`}>
            {rows.map((r, i) => (
              <li key={i} className="rounded-lg border border-slate-200 p-3 text-sm">
                <p className="font-medium [overflow-wrap:anywhere]">
                  {r.name} <span className="font-normal text-muted">· {r.address}</span>
                </p>
                {r.error && <p className="text-slate-700">{r.error}</p>}
              </li>
            ))}
            {rows.length === 0 && <li className="text-sm text-muted">None.</li>}
          </ul>
        )}
      </div>
    </Card>
  );
}
