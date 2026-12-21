"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Field";
import { ApiError, api, type Session } from "@/lib/api";
import { homeFor, useSession } from "@/lib/session";

export default function RegisterPage() {
  const router = useRouter();
  const { setSession } = useSession();
  const [form, setForm] = useState({
    full_name: "",
    email: "",
    password: "",
    organization_name: "",
    organization_kind: "business" as "business" | "agency",
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const update = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (form.password.length < 10) {
      setError("Password: use at least 10 characters");
      return;
    }
    setBusy(true);
    try {
      const s = await api<Session>("/api/auth/register", { method: "POST", body: form });
      setSession(s);
      router.replace(homeFor(s));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-up failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <div>
        <h1 className="text-xl font-semibold">Create your account</h1>
        <p className="mt-1 text-sm text-muted">Set up your business and meet your AI marketing team. New accounts are approved by our team before first use.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      <TextField label="Your full name" name="full_name" autoComplete="name" required value={form.full_name} onChange={update("full_name")} />
      <TextField label="Work email" type="email" name="email" autoComplete="email" required value={form.email} onChange={update("email")} />
      <TextField
        label="Password"
        type="password"
        name="password"
        autoComplete="new-password"
        required
        hint="At least 10 characters. Don't use your email name."
        value={form.password}
        onChange={update("password")}
      />
      <TextField
        label="Business or agency name"
        name="organization_name"
        autoComplete="organization"
        required
        value={form.organization_name}
        onChange={update("organization_name")}
      />
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">Account type</legend>
        {(
          [
            ["business", "Business", "Marketing for my own company"],
            ["agency", "Agency", "Marketing for several client businesses"],
          ] as const
        ).map(([value, title, text]) => (
          <label
            key={value}
            className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${form.organization_kind === value ? "border-brand-500 bg-brand-50" : "border-slate-300"}`}
          >
            <input
              type="radio"
              name="organization_kind"
              value={value}
              checked={form.organization_kind === value}
              onChange={() => setForm((f) => ({ ...f, organization_kind: value }))}
              className="mt-1"
            />
            <span>
              <span className="block text-sm font-medium">{title}</span>
              <span className="block text-xs text-muted">{text}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <Button type="submit" loading={busy} full>
        Create account
      </Button>
      <p className="text-center text-sm text-muted">
        Already have an account?{" "}
        <Link href="/login" className="font-medium text-brand-600 hover:underline">
          Sign in
        </Link>
      </p>
    </form>
  );
}
