"use client";

import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { ApiError, api } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ detail: string }>("/api/auth/forgot-password", { method: "POST", body: { email } });
      setDone(r.detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <div>
        <h1 className="text-xl font-semibold">Reset your password</h1>
        <p className="mt-1 text-sm text-muted">Enter your email and we will send you a link.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {done ? (
        <Alert tone="success">{done} Check your inbox (and spam folder). The link works for 1 hour.</Alert>
      ) : (
        <>
          <TextField label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          <Button type="submit" loading={busy} full>
            Send reset link
          </Button>
        </>
      )}
      <Link href="/login" className="text-center text-sm font-medium text-brand-600 hover:underline">
        Back to sign in
      </Link>
    </form>
  );
}
