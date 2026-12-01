"use client";

import QRCode from "qrcode";
import { useCallback, useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";

type Status = { enabled: boolean; recovery_codes_left: number };

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const text = codes.join("\n");
  return (
    <div className="flex flex-col gap-4">
      <Alert tone="warning">
        Save these backup codes somewhere safe. Each works once if you lose your phone. They will not be shown again.
      </Alert>
      <ul className="grid grid-cols-2 gap-2 rounded-lg bg-slate-50 p-4 font-mono text-sm" aria-label="Backup codes">
        {codes.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button variant="secondary" onClick={() => navigator.clipboard.writeText(text)}>
          Copy codes
        </Button>
        <Button
          variant="secondary"
          onClick={() => {
            const url = URL.createObjectURL(new Blob([text + "\n"], { type: "text/plain" }));
            const a = Object.assign(document.createElement("a"), { href: url, download: "workflux-backup-codes.txt" });
            a.click();
            URL.revokeObjectURL(url);
          }}
        >
          Download
        </Button>
        <Button onClick={onDone}>I have saved them</Button>
      </div>
    </div>
  );
}

export default function SecurityPage() {
  const { refresh } = useSession();
  const [status, setStatus] = useState<Status | null>(null);
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"none" | "disable" | "regenerate">("none");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => setStatus(await api<Status>("/api/auth/mfa")), []);
  useEffect(() => {
    load().catch(() => setError("Could not load security settings"));
  }, [load]);

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work");
    } finally {
      setBusy(false);
    }
  }

  async function startSetup() {
    const r = await run(() => api<{ secret: string; otpauth_uri: string }>("/api/auth/mfa/setup", { method: "POST" }));
    if (r) setSetup({ secret: r.secret, qr: await QRCode.toDataURL(r.otpauth_uri, { margin: 1, width: 200 }) });
  }

  if (!status) return error ? <Alert tone="error">{error}</Alert> : <PageSpinner />;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Security</h1>
        <p className="mt-1 text-sm text-muted">Protect your account with two-step login.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}

      <Card
        title="Two-step login"
        description={
          status.enabled
            ? `On · ${status.recovery_codes_left} backup code(s) left`
            : "Off · after your password, also ask for a code from your phone"
        }
      >
        {codes ? (
          <RecoveryCodes
            codes={codes}
            onDone={() => {
              setCodes(null);
              setMode("none");
              load();
              refresh();
            }}
          />
        ) : !status.enabled && !setup ? (
          <div className="flex flex-col gap-3">
            <p className="text-sm text-muted">
              You will need an authenticator app such as Google Authenticator, Microsoft Authenticator or Authy.
            </p>
            <div>
              <Button onClick={startSetup} loading={busy}>
                Turn on two-step login
              </Button>
            </div>
          </div>
        ) : !status.enabled && setup ? (
          <form
            className="flex flex-col gap-4"
            onSubmit={async (e) => {
              e.preventDefault();
              const r = await run(() => api<{ recovery_codes: string[] }>("/api/auth/mfa/enable", { method: "POST", body: { code } }));
              if (r) {
                setCodes(r.recovery_codes);
                setSetup(null);
                setCode("");
              }
            }}
          >
            <ol className="list-decimal space-y-1 pl-5 text-sm">
              <li>Open your authenticator app and add an account.</li>
              <li>Scan this QR code, or type the key below.</li>
              <li>Enter the 6-digit code the app shows.</li>
            </ol>
            <div className="flex flex-col items-start gap-4 sm:flex-row sm:items-center">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={setup.qr} alt="QR code for your authenticator app" width={200} height={200} className="rounded-lg border" />
              <div className="min-w-0">
                <p className="text-xs text-muted">Key (if you cannot scan)</p>
                <p className="break-all font-mono text-sm" data-testid="mfa-secret">
                  {setup.secret}
                </p>
              </div>
            </div>
            <TextField
              label="6-digit code"
              inputMode="numeric"
              autoComplete="one-time-code"
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="max-w-xs"
            />
            <div className="flex gap-2">
              <Button type="submit" loading={busy}>
                Confirm and turn on
              </Button>
              <Button type="button" variant="secondary" onClick={() => setSetup(null)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : mode === "none" ? (
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button variant="secondary" onClick={() => setMode("regenerate")}>
              New backup codes
            </Button>
            <Button variant="danger" onClick={() => setMode("disable")}>
              Turn off
            </Button>
          </div>
        ) : (
          <form
            className="flex flex-col gap-4"
            onSubmit={async (e) => {
              e.preventDefault();
              if (mode === "regenerate") {
                const r = await run(() => api<{ recovery_codes: string[] }>("/api/auth/mfa/recovery-codes", { method: "POST", body: { code } }));
                if (r) setCodes(r.recovery_codes);
              } else {
                const ok = await run(() => api("/api/auth/mfa/disable", { method: "POST", body: { code, password } }).then(() => true));
                if (ok) {
                  setMode("none");
                  await load();
                  await refresh();
                }
              }
              setCode("");
              setPassword("");
            }}
          >
            {mode === "disable" && (
              <TextField label="Your password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} className="max-w-xs" />
            )}
            <TextField label="Code from your app" inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} className="max-w-xs" />
            <div className="flex gap-2">
              <Button type="submit" variant={mode === "disable" ? "danger" : "primary"} loading={busy}>
                {mode === "disable" ? "Turn off two-step login" : "Create new codes"}
              </Button>
              <Button type="button" variant="secondary" onClick={() => setMode("none")}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </Card>
    </div>
  );
}
