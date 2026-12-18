"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/Button";

import { api, setCsrfToken, type Session } from "./api";
import { loadSessionWithRetry } from "./sessionLoad";
import { setApiCacheScope } from "./useApi";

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
  // The server could not be reached after several tries. Not the same as "signed out".
  const [unreachable, setUnreachable] = useState(false);

  const setSession = useCallback((s: Session | null) => {
    setCsrfToken(s?.csrf_token ?? null);
    // Remembered page data belongs to one user in one organisation.
    setApiCacheScope(s ? `${s.user.id}:${s.current_organization_id ?? ""}` : "");
    rememberSignedIn(s !== null);
    setSessionState(s);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const s = await loadSessionWithRetry(() => api<Session>("/api/auth/me"));
      setSession(s);
      setUnreachable(false);
      return s;
    } catch (e) {
      setUnreachable(true);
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
  if (unreachable && !session) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-4 px-6 text-center" role="alert">
        <h1 className="text-lg font-semibold">Can&apos;t reach Marketing HQ right now</h1>
        <p className="max-w-sm text-sm text-muted">Check your internet connection, then try again.</p>
        <Button
          loading={loading}
          onClick={() => {
            setLoading(true);
            refresh().catch(() => setLoading(false));
          }}
        >
          Try again
        </Button>
      </main>
    );
  }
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
