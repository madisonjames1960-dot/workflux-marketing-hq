"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ApiError, api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Profile = { id: string; platform: string; platform_label: string; username: string; url: string };
type Data = { profiles: Profile[]; platforms: { code: string; label: string; hint: string }[] };

function shown(p: Profile) {
  if (p.platform === "whatsapp") return `+${p.username}`;
  if (p.platform === "linkedin") return p.username;
  return `@${p.username}`;
}

/** Add social accounts by typing the username (or pasting the profile link). */
export function SocialProfiles({ canManage }: { canManage: boolean }) {
  const { data, setData, error } = useApi<Data>("/api/integrations/profiles");
  const [platform, setPlatform] = useState("instagram");
  const [username, setUsername] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!username.trim() || !data) return;
    setBusy(true);
    setMsg(null);
    try {
      const p = await api<Profile>("/api/integrations/profiles", { method: "POST", body: { platform, username } });
      setData({ ...data, profiles: [...data.profiles, p] });
      setUsername("");
      setMsg({ tone: "success", text: `${p.platform_label} ${shown(p)} added.` });
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not add it." });
    } finally {
      setBusy(false);
    }
  }

  async function remove(p: Profile) {
    if (!data) return;
    try {
      await api(`/api/integrations/profiles/${p.id}`, { method: "DELETE" });
      setData({ ...data, profiles: data.profiles.filter((x) => x.id !== p.id) });
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Could not remove it." });
    }
  }

  const hint = data?.platforms.find((x) => x.code === platform)?.hint;
  return (
    <Card
      title="Your social accounts"
      description="Add them by username. Your AI team uses your handles, and you get one-tap buttons to post drafts yourself."
    >
      {error && <Alert tone="error">{error}</Alert>}
      {data && (
        <div className="flex flex-col gap-4">
          {data.profiles.length === 0 ? (
            <p className="text-sm text-muted">No accounts added yet.</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {data.profiles.map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 text-sm">
                  <span className="min-w-0">
                    <span className="block font-medium">{p.platform_label}</span>
                    <a href={p.url} target="_blank" rel="noopener noreferrer" className="block truncate text-brand-400 underline">
                      {shown(p)}
                    </a>
                  </span>
                  {canManage && (
                    <button type="button" onClick={() => remove(p)} className="text-xs font-semibold text-red-700 underline">
                      Remove
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {canManage && (
            <form onSubmit={add} className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <label className="flex flex-col gap-1 text-sm">
                <span className="font-medium">Platform</span>
                <select
                  value={platform}
                  onChange={(e) => setPlatform(e.target.value)}
                  className="min-h-11 rounded-lg border border-slate-300 bg-surface px-3"
                >
                  {data.platforms.map((x) => (
                    <option key={x.code} value={x.code}>
                      {x.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-1 flex-col gap-1 text-sm">
                <span className="font-medium">{platform === "whatsapp" ? "Phone number" : "Username or profile link"}</span>
                <input
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder={platform === "whatsapp" ? "0814 468 8722" : "@yourbusiness"}
                  autoCapitalize="none"
                  autoCorrect="off"
                  className="min-h-11 rounded-lg border border-slate-300 px-3 text-base sm:text-sm"
                />
              </label>
              <Button type="submit" loading={busy} disabled={!username.trim()}>
                Add account
              </Button>
            </form>
          )}
          {canManage && hint && <p className="-mt-2 text-xs text-muted">{hint}</p>}
          {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
          <p className="text-xs text-muted">
            A username lets your team link and mention the account. To post automatically, connect the account below with
            the platform&apos;s own login.
          </p>
        </div>
      )}
    </Card>
  );
}
