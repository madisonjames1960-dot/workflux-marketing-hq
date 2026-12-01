"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";

function ResetInner() {
  const token = useSearchParams().get("token") ?? "";
  const { setSession } = useSession();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError("The two passwords are not the same");
      return;
    }
    setBusy(true);
    try {
      await api("/api/auth/reset-password", { method: "POST", body: { token, password } });
      setSession(null); // every sign-in has ended
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reset your password");
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="text-xl font-semibold">Password changed</h1>
        <Alert tone="success">Your new password is set. For safety, you were signed out everywhere.</Alert>
        <Link href="/login" className="text-sm font-medium text-brand-600 hover:underline">
          Sign in with your new password →
        </Link>
      </div>
    );
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <h1 className="text-xl font-semibold">Choose a new password</h1>
      {!token && <Alert tone="error">This link is incomplete. Ask for a new one.</Alert>}
      {error && <Alert tone="error">{error}</Alert>}
      <TextField label="New password" type="password" autoComplete="new-password" hint="At least 10 characters." required value={password} onChange={(e) => setPassword(e.target.value)} />
      <TextField label="Type it again" type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      <Button type="submit" loading={busy} disabled={!token} full>
        Save new password
      </Button>
      <Link href="/forgot-password" className="text-center text-sm text-brand-600 hover:underline">
        Need a new link?
      </Link>
    </form>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={<PageSpinner />}>
      <ResetInner />
    </Suspense>
  );
}
