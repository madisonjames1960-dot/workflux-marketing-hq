"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, api } from "./api";

/*
 * Pages remember what they last loaded, so going back to a page shows it at once while
 * fresh data loads quietly behind it. The memory belongs to one signed-in user in one
 * organisation and workspace: it is wiped when any of those change or on sign-out, and
 * it lives only in this browser tab (never saved to disk).
 */
const cache = new Map<string, unknown>();
let cacheScope = "";

/** Call when the signed-in user, organisation or workspace changes. */
export function setApiCacheScope(scope: string): void {
  if (scope === cacheScope) return;
  cacheScope = scope;
  cache.clear();
}

export function clearApiCache(): void {
  cache.clear();
}

/** Load JSON from the API, with loading and error states and a reload function. */
export function useApi<T>(path: string | null) {
  const cached = path && cache.has(path) ? (cache.get(path) as T) : null;
  const [data, setDataState] = useState<T | null>(cached);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(Boolean(path) && cached === null);
  const dataRef = useRef<T | null>(cached);
  const pathRef = useRef(path);

  // A new path: show what we remember for it (or nothing) straight away.
  if (pathRef.current !== path) {
    pathRef.current = path;
    const next = path && cache.has(path) ? (cache.get(path) as T) : null;
    dataRef.current = next;
    setDataState(next);
    setError(null);
    setLoading(Boolean(path) && next === null);
  }

  const setData = useCallback(
    (value: T | null | ((prev: T | null) => T | null)) => {
      setDataState((prev) => {
        const next = typeof value === "function" ? (value as (p: T | null) => T | null)(prev) : value;
        dataRef.current = next;
        if (path) {
          if (next === null) cache.delete(path);
          else cache.set(path, next);
        }
        return next;
      });
    },
    [path],
  );

  const load = useCallback(
    async (quiet: boolean) => {
      if (!path) return;
      if (!quiet) setLoading(true);
      try {
        const fresh = await api<T>(path);
        if (pathRef.current !== path) return; // the page moved on
        cache.set(path, fresh);
        dataRef.current = fresh;
        setDataState(fresh);
        setError(null);
      } catch (e) {
        if (pathRef.current !== path) return;
        // Keep showing what we had; only say "could not load" when there is nothing to show.
        if (dataRef.current === null) setError(e instanceof ApiError ? e.message : "Could not load this page.");
      } finally {
        if (pathRef.current === path) setLoading(false);
      }
    },
    [path],
  );

  const reload = useCallback(() => load(false), [load]);

  useEffect(() => {
    void load(dataRef.current !== null);
  }, [load]);

  return { data, setData, error, loading, reload };
}

export function canManageBrand(role: string | undefined): boolean {
  return role === "owner" || role === "admin";
}
