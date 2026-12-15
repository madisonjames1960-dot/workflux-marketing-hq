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

// A hint (not the session itself, which stays in an HttpOnly cookie) that this browser
// was signed in last time. Lets "/" send new visitors to the login page at once, without
// waiting for a sleeping server.
const SIGNED_IN_HINT = "wmhq_signed_in";

function rememberSignedIn(on: boolean) {
  try {
    if (on) localStorage.setItem(SIGNED_IN_HINT, "1");
    else localStorage.removeItem(SIGNED_IN_HINT);
  } catch {
    /* storage blocked (private mode): the app still works, "/" just waits for the server */
  }
}

export function wasSignedIn(): boolean {
  try {
    return localStorage.getItem(SIGNED_IN_HINT) === "1";
  } catch {
    return true; // unknown: safer to check with the server
  }
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSessionState] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  const setSession = useCallback((s: Session | null) => {
    setCsrfToken(s?.csrf_token ?? null);
    rememberSignedIn(s !== null);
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
