"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api, type Session } from "@/lib/api";
import { useSession } from "@/lib/session";

type Preview = { organization_name: string; email: string; role: string; expires_at: string };

function InviteInner() {
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  const { session, loading, setSession } = useSession();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) {
      setError("This invitation link is incomplete.");
      return;
    }
    api<Preview>("/api/invitations/preview", { method: "POST", body: { token } })
      .then(setPreview)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not open this invitation"));
  }, [token]);

  async function run(path: string, body: object) {
    setBusy(true);
    setError(null);
    try {
      const s = await api<Session>(path, { method: "POST", body });
      setSession(s);
      router.replace("/overview");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not accept the invitation");
    } finally {
      setBusy(false);
    }
  }

  if (error && !preview) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="text-xl font-semibold">Invitation</h1>
        <Alert tone="error">{error}</Alert>
        <Link href="/login" className="text-sm font-medium text-brand-400 hover:underline">
          Go to sign in
        </Link>
      </div>
    );
  }
  if (!preview || loading) return <PageSpinner label="Opening invitation" />;

  const signedInAsInvitee = session && !session.mfa_required && session.user.email === preview.email;
  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-xl font-semibold">Join {preview.organization_name}</h1>
        <p className="mt-1 text-sm text-muted">
          You have been invited as <strong>{preview.role}</strong> using <strong>{preview.email}</strong>.
        </p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}

      {signedInAsInvitee ? (
        <Button loading={busy} onClick={() => run("/api/invitations/accept", { token })} full>
          Accept invitation
        </Button>
      ) : session && !session.mfa_required ? (
        <Alert tone="warning">
          You are signed in as {session.user.email}. This invitation is for {preview.email}. Sign out and
          sign in with that email to accept it.
        </Alert>
      ) : (
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            run("/api/invitations/accept-new", { token, full_name: name, password });
          }}
        >
          <p className="text-sm text-muted">New to Workflux? Create your account to join.</p>
          <TextField label="Your full name" autoComplete="name" required value={name} onChange={(e) => setName(e.target.value)} />
          <TextField
            label="Choose a password"
            type="password"
            autoComplete="new-password"
            hint="At least 10 characters."
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Button type="submit" loading={busy} full>
            Create account and join
          </Button>
          <p className="text-center text-sm text-muted">
            Already have an account?{" "}
            <Link href="/login" className="font-medium text-brand-400 hover:underline">
              Sign in
            </Link>
            , then open this link again.
          </p>
        </form>
      )}
    </div>
  );
}

export default function InvitePage() {
  return (
    <Suspense fallback={<PageSpinner />}>
      <InviteInner />
    </Suspense>
  );
}
