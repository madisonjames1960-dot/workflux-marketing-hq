"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

export type FoundPerson = {
  index: number;
  name: string;
  title: string | null;
  company: string | null;
  location: string | null;
  linkedin_url: string | null;
  already_saved: boolean;
  lead_id: string | null;
};
export type Search = {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  error: string | null;
  description: string;
  saved: boolean;
  created_at: string;
  people: FoundPerson[];
};
type Overview = {
  connected: boolean;
  key_status: string | null;
  key_error: string | null;
  searches: { id: string; status: Search["status"]; description: string; found: number | null; saved: boolean; created_at: string }[];
};

const POLL_MS = 4000;
const LIMITS = ["10", "5", "3"].map((v) => ({ value: v, label: `Up to ${v} people` }));

/** Only real LinkedIn addresses become links (the server already checks this too). */
export function safeLinkedIn(url: string | null): string | null {
  return url && url.startsWith("https://www.linkedin.com/") ? url : null;
}

/** "Find new leads": the owner describes who they want, Monid finds people, the owner ticks
 *  who to keep. Nothing is sent to anyone. */
export function LeadFinder({ onSaved }: { onSaved: () => void }) {
  const overview = useApi<Overview>("/api/lead-finder");
  const [description, setDescription] = useState("");
  const [limit, setLimit] = useState("10");
  const [current, setCurrent] = useState<Search | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reloadOverview = overview.reload;

  const open = useCallback(
    async (id: string) => {
      if (timer.current) clearTimeout(timer.current);
      try {
        const s = await api<Search>(`/api/lead-finder/searches/${id}`);
        setCurrent(s);
        if (s.status === "queued" || s.status === "running") {
          timer.current = setTimeout(() => open(id), POLL_MS);
        } else {
          setPicked(new Set(s.saved ? [] : s.people.filter((p) => !p.already_saved).map((p) => p.index)));
          reloadOverview();
        }
      } catch (e) {
        setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not load the search." });
      }
    },
    [reloadOverview],
  );

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    setBusy(true);
    if (timer.current) clearTimeout(timer.current);
    try {
      const s = await api<Search>("/api/lead-finder/searches", { method: "POST", body: { description: description.trim(), limit: Number(limit) } });
      setCurrent(s);
      setPicked(new Set());
      timer.current = setTimeout(() => open(s.id), POLL_MS);
      overview.reload();
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not start the search." });
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!current) return;
    setMsg(null);
    setBusy(true);
    try {
      const r = await api<{ created: number; skipped: number }>(`/api/lead-finder/searches/${current.id}/save`, { method: "POST", body: { picks: [...picked] } });
      setMsg({
        tone: "success",
        text: `Saved ${r.created} new lead${r.created === 1 ? "" : "s"}.${r.skipped ? ` Skipped ${r.skipped} already in your leads.` : ""} They have no marketing consent, so they will not get broadcasts.`,
      });
      onSaved();
      open(current.id);
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not save." });
    } finally {
      setBusy(false);
    }
  }

  function toggle(i: number) {
    const next = new Set(picked);
    if (next.has(i)) next.delete(i);
    else next.add(i);
    setPicked(next);
  }

  if (overview.error) return <Alert tone="error">{overview.error}</Alert>;
  if (!overview.data) return <PageSpinner />;
  const o = overview.data;
  if (!o.connected)
    return (
      <Alert tone="info">
        To find new leads, connect your own Monid key first.{" "}
        <Link href="/integrations" className="font-semibold underline">
          Go to Integrations
        </Link>
      </Alert>
    );

  const running = current && (current.status === "queued" || current.status === "running");
  return (
    <div className="flex flex-col gap-6">
      {o.key_status !== "active" && (
        <Alert tone="warning">
          Your Monid key needs checking{o.key_error ? `: ${o.key_error}` : "."}{" "}
          <Link href="/integrations" className="font-semibold underline">
            Go to Integrations
          </Link>
        </Alert>
      )}
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

      <Card title="Find new leads" description="Ngozi, your Lead & CRM Assistant, searches with your Monid key. You choose who to save. Nothing is sent to anyone.">
        <form onSubmit={start} className="flex flex-col gap-4">
          <TextArea
            label="Who are you looking for?"
            hint="For example: marketing managers at restaurant companies in Lagos. Each search takes about a minute and gives names, jobs, companies and LinkedIn links, but no emails or phone numbers."
            required
            minLength={3}
            maxLength={500}
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value.replace(/[\r\n]+/g, " "))}
          />
          <SelectField label="How many" className="sm:w-56" value={limit} onChange={(e) => setLimit(e.target.value)} options={LIMITS} />
          <Button type="submit" loading={busy && !current} disabled={Boolean(running) || o.key_status !== "active"}>
            Search
          </Button>
        </form>
      </Card>

      {current && (
        <Card title={current.saved ? "Saved from this search" : "Results"} description={current.description}>
          {running ? (
            <p className="text-sm text-muted" role="status">
              Searching… this takes about a minute. You can leave this page and come back.
            </p>
          ) : current.status === "failed" || current.status === "cancelled" ? (
            <Alert tone="error">{current.error ?? "This search did not finish."}</Alert>
          ) : current.people.length === 0 ? (
            <p className="text-sm text-muted">No one matched. Try describing the people differently.</p>
          ) : (
            <div className="flex flex-col gap-4">
              <ul className="flex flex-col gap-2">
                {current.people.map((p) => {
                  const link = safeLinkedIn(p.linkedin_url);
                  const canPick = !current.saved && !p.already_saved;
                  return (
                    <li key={p.index} className="flex items-start gap-3 rounded-lg border border-slate-200 p-3">
                      {canPick && (
                        <input
                          type="checkbox"
                          className="mt-1 h-5 w-5 shrink-0"
                          checked={picked.has(p.index)}
                          onChange={() => toggle(p.index)}
                          aria-label={`Save ${p.name}`}
                        />
                      )}
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium">{p.name}</span>
                        <span className="block text-sm text-muted">{[p.title, p.company].filter(Boolean).join(" · ") || "No job details"}</span>
                        {p.location && <span className="block text-xs text-muted">{p.location}</span>}
                        {link && (
                          <a href={link} target="_blank" rel="noopener noreferrer" className="text-xs text-brand-600 underline">
                            LinkedIn profile
                          </a>
                        )}
                      </span>
                      {p.lead_id ? (
                        <Link href={`/leads/${p.lead_id}`}>
                          <Badge tone="green">{current.saved ? "Saved" : "Already in your leads"}</Badge>
                        </Link>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
              {!current.saved && (
                <Button onClick={save} loading={busy} disabled={picked.size === 0}>
                  {`Save ${picked.size} as lead${picked.size === 1 ? "" : "s"}`}
                </Button>
              )}
            </div>
          )}
        </Card>
      )}

      {o.searches.length > 0 && (
        <Card title="Recent searches">
          <ul className="flex flex-col gap-2">
            {o.searches.map((s) => (
              <li key={s.id}>
                <button type="button" onClick={() => open(s.id)} className="flex w-full flex-col gap-1 rounded-lg border border-slate-200 p-3 text-left hover:border-brand-500 sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">{s.description}</span>
                    <span className="block text-xs text-muted">{new Date(s.created_at).toLocaleString()}</span>
                  </span>
                  <Badge tone={s.status === "failed" ? "red" : s.saved ? "green" : s.status === "succeeded" ? "brand" : "neutral"}>
                    {s.status === "succeeded" ? (s.saved ? "Saved" : `${s.found ?? 0} found`) : s.status === "failed" ? "Failed" : "Searching"}
                  </Badge>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
