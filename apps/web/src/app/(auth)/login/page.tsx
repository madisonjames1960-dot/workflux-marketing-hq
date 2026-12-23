"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { ApiError, api, type Session } from "@/lib/api";
import { homeFor, useSession } from "@/lib/session";

export default function LoginPage() {
  const router = useRouter();
  const { setSession } = useSession();
  const [step, setStep] = useState<"password" | "code">("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [remember, setRemember] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function resend() {
    setError(null);
    setNotice(null);
    try {
      const r = await api<{ sent_to: string }>("/api/auth/mfa/send-code", { method: "POST", body: { purpose: "login" } });
      setNotice(`New code sent to ${r.sent_to}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send a new code");
    }
  }

  async function submitPassword(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const s = await api<Session>("/api/auth/login", { method: "POST", body: { email, password } });
      setSession(s);
      if (s.mfa_required) {
        setStep("code");
      } else {
        router.replace(homeFor(s));
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const s = await api<Session>("/api/auth/mfa/verify", { method: "POST", body: { code, remember_device: remember } });
      setSession(s);
      router.replace(homeFor(s));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Verification failed");
    } finally {
      setBusy(false);
    }
  }

  if (step === "code") {
    return (
      <form onSubmit={submitCode} className="flex flex-col gap-5" noValidate>
        <div>
          <h1 className="text-xl font-semibold">Two-step login</h1>
          <p className="mt-1 text-sm text-muted">
            We emailed a 6-digit code to {email}. Enter it below. It works for 10 minutes. Check your spam folder if
            you can&apos;t see it.
          </p>
        </div>
        {error && <Alert tone="error">{error}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}
        <TextField
          label="Code from your email"
          name="code"
          inputMode="numeric"
          maxLength={7}
          autoComplete="one-time-code"
          autoFocus
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        <label className="flex items-start gap-3 text-sm">
          <input
            type="checkbox"
            name="remember_device"
            className="mt-0.5 h-5 w-5"
            checked={remember}
            onChange={(e) => setRemember(e.target.checked)}
          />
          <span>
            <span className="font-medium">Remember this device for 30 days</span>
            <span className="block text-muted">
              You&apos;ll still enter your password, but not a code. Don&apos;t tick this on a shared computer.
            </span>
          </span>
        </label>
        <Button type="submit" loading={busy} full>
          Verify
        </Button>
        <Button type="button" variant="secondary" onClick={resend} full>
          Send a new code
        </Button>
        <button
          type="button"
          className="text-sm text-brand-400 hover:underline"
          onClick={() => {
            setStep("password");
            setCode("");
            setError(null);
          }}
        >
          Use a different account
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={submitPassword} className="flex flex-col gap-5" noValidate>
      <div>
        <h1 className="text-xl font-semibold">Sign in</h1>
        <p className="mt-1 text-sm text-muted">Welcome back to your marketing department.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      <TextField
        label="Email"
        type="email"
        name="email"
        autoComplete="email"
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <TextField
        label="Password"
        type="password"
        name="password"
        autoComplete="current-password"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <div className="-mt-2 text-right">
        <Link href="/forgot-password" className="text-sm font-medium text-brand-400 hover:underline">
          Forgot password?
        </Link>
      </div>
      <Button type="submit" loading={busy} full>
        Sign in
      </Button>
      <p className="text-center text-sm text-muted">
        New to Workflux?{" "}
        <Link href="/register" className="font-medium text-brand-400 hover:underline">
          Create an account
        </Link>
      </p>
    </form>
  );
}
