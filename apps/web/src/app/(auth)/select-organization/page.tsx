"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api, type Session } from "@/lib/api";
import { useSession } from "@/lib/session";

export default function SelectOrganizationPage() {
  const router = useRouter();
  const { session, loading, setSession, logout } = useSession();
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && !session) router.replace("/login");
  }, [loading, session, router]);

  if (loading || !session) return <PageSpinner />;

  async function choose(id: string) {
    setBusyId(id);
    setError(null);
    try {
      const s = await api<Session>("/api/auth/switch-organization", {
        method: "POST",
        body: { organization_id: id },
      });
      setSession(s);
      router.replace("/overview");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not open this organisation");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-xl font-semibold">Choose an organisation</h1>
        <p className="mt-1 text-sm text-muted">Signed in as {session.user.email}</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {session.organizations.length === 0 ? (
        <Alert tone="info">You are not a member of any organisation yet. Ask for an invitation link.</Alert>
      ) : (
        <ul className="flex flex-col gap-2">
          {session.organizations.map((o) => (
            <li key={o.id}>
              <button
                onClick={() => choose(o.id)}
                disabled={busyId !== null}
                className="flex min-h-14 w-full items-center justify-between rounded-lg border border-slate-300 px-4 py-3 text-left hover:border-brand-500 hover:bg-brand-50 disabled:opacity-60"
              >
                <span>
                  <span className="block text-sm font-medium">{o.name}</span>
                  <span className="block text-xs capitalize text-muted">{o.kind}</span>
                </span>
                <Badge tone="brand">{busyId === o.id ? "Opening…" : o.role}</Badge>
              </button>
            </li>
          ))}
        </ul>
      )}
      <button onClick={() => logout().then(() => router.replace("/login"))} className="text-sm text-muted hover:underline">
        Sign out
      </button>
    </div>
  );
}
