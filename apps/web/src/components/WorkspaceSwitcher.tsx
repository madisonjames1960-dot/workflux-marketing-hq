"use client";

import { useEffect, useState } from "react";

import { ApiError, api } from "@/lib/api";
import { clearApiCache } from "@/lib/useApi";
import type { Workspace } from "@/lib/types";

/**
 * Agencies keep one workspace per client. Switching changes which client's profile, brand,
 * files and knowledge you see. `onSwitched` lets the page reload its data.
 */
export function WorkspaceSwitcher({ canManage, onSwitched }: { canManage: boolean; onSwitched: (id: string) => void }) {
  const [list, setList] = useState<Workspace[]>([]);
  const [current, setCurrent] = useState<string>("");
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Workspace[]>("/api/workspaces"), api<Workspace>("/api/workspaces/current")])
      .then(([all, cur]) => {
        setList(all);
        setCurrent(cur.id);
      })
      .catch(() => setError("Could not load clients"));
  }, []);

  async function select(id: string) {
    if (id === "__new") {
      setAdding(true);
      return;
    }
    try {
      await api(`/api/workspaces/${id}/select`, { method: "POST" });
      clearApiCache(); // remembered pages belong to the old client workspace
      setCurrent(id);
      onSwitched(id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not switch");
    }
  }

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const ws = await api<Workspace>("/api/workspaces", { method: "POST", body: { name: name.trim() } });
      setList((l) => [...l, ws]);
      setAdding(false);
      setName("");
      await select(ws.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add client");
    }
  }

  if (!list.length) return null;
  return (
    <div className="flex flex-col gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2 sm:flex-row sm:items-center sm:px-6">
      <label className="flex min-w-0 items-center gap-2 text-sm">
        <span className="shrink-0 font-medium text-muted">Client:</span>
        <select
          value={adding ? "__new" : current}
          onChange={(e) => select(e.target.value)}
          className="min-h-10 min-w-0 max-w-full rounded-lg border border-slate-300 bg-surface px-2 text-sm font-semibold"
        >
          {list.map((w) => (
            <option key={w.id} value={w.id}>
              {w.is_default ? `${w.name} (your agency)` : w.name}
            </option>
          ))}
          {canManage && <option value="__new">+ Add a client…</option>}
        </select>
      </label>
      {adding && (
        <form onSubmit={add} className="flex gap-2">
          <label htmlFor="new-client" className="sr-only">
            Client name
          </label>
          <input
            id="new-client"
            autoFocus
            required
            maxLength={200}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Client name"
            className="min-h-10 min-w-0 flex-1 rounded-lg border border-slate-300 px-2 text-base sm:text-sm"
          />
          <button type="submit" className="min-h-10 rounded-lg bg-brand-500 px-3 text-sm font-semibold text-white">
            Add client
          </button>
          <button type="button" onClick={() => setAdding(false)} className="min-h-10 rounded-lg px-3 text-sm">
            Cancel
          </button>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    </div>
  );
}
