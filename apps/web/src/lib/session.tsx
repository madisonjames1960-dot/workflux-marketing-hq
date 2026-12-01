"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { ApiError, api, setCsrfToken, type Session } from "./api";

type SessionState = {
  session: Session | null;
  loading: boolean;
  /** Reload from the server (e.g. after switching organisation). */
  refresh: () => Promise<Session | null>;
  /** Store a session returned by login/register/verify. */
  setSession: (s: Session | null) => void;
  logout: () => Promise<void>;
};

const SessionContext = createContext<SessionState | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSessionState] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  const setSession = useCallback((s: Session | null) => {
    setCsrfToken(s?.csrf_token ?? null);
    setSessionState(s);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const s = await api<Session>("/api/auth/me");
      setSession(s);
      return s;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setSession(null);
        return null;
      }
      throw e;
    } finally {
      setLoading(false);
    }
  }, [setSession]);

  const logout = useCallback(async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } finally {
      setSession(null);
    }
  }, [setSession]);

  useEffect(() => {
    refresh().catch(() => setLoading(false));
  }, [refresh]);

  const value = useMemo(
    () => ({ session, loading, refresh, setSession, logout }),
    [session, loading, refresh, setSession, logout],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionState {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside SessionProvider");
  return ctx;
}

/** Where a signed-in user should go next. */
export function homeFor(s: Session): string {
  if (s.mfa_required) return "/login";
  if (!s.current_organization_id) return "/select-organization";
  return "/overview";
}
