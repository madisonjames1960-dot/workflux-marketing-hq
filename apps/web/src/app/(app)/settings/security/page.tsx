"use client";

import { useCallback, useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";

type Status = {
  enabled: boolean;
  method: "email";
  email: string;
  remembered_devices: number;
  this_device_remembered: boolean;
};

export default function SecurityPage() {
  const { session, refresh } = useSession();
  const [status, setStatus] = useState<Status | null>(null);
  // "setup" / "disable": a code has been emailed and we are waiting for it.
  const [mode, setMode] = useState<"none" | "setup" | "disable">("none");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const verified = session?.user.email_verified ?? false;

  const load = useCallback(async () => setStatus(await api<Status>("/api/auth/mfa")), []);
  useEffect(() => {
    load().catch(() => setError("Could not load security settings"));
  }, [load]);

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work");
    } finally {
      setBusy(false);
    }
  }

  async function sendCode(purpose: "setup" | "disable") {
    const r = await run(() => api<{ sent_to: string }>("/api/auth/mfa/send-code", { method: "POST", body: { purpose } }));
    if (r) {
      setMode(purpose);
      setSentTo(r.sent_to);
      setCode("");
    }
  }

  function reset() {
    setMode("none");
    setCode("");
    setPassword("");
    setSentTo(null);
  }

  if (!status && !error) return <PageSpinner label="Loading security settings" />;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Security</h1>
        <p className="mt-1 text-sm text-muted">Protect your account with a second step when you sign in.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}

      {status && (
        <Card
          title="Two-step login"
          description={
            status.enabled
              ? `On. Each time you sign in, we email a 6-digit code to ${status.email}.`
              : `Off. Turn it on and we will email a code to ${status.email} each time you sign in.`
          }
        >
          {!status.enabled && mode === "none" && (
            <div className="flex flex-col gap-3">
              {!verified && <Alert tone="warning">Confirm your email address first, so the codes reach you.</Alert>}
              <div>
                <Button onClick={() => sendCode("setup")} loading={busy} disabled={!verified}>
                  Turn on two-step login
                </Button>
              </div>
            </div>
          )}

          {mode === "setup" && (
            <form
              className="flex flex-col gap-4"
              onSubmit={async (e) => {
                e.preventDefault();
                const ok = await run(() => api("/api/auth/mfa/enable", { method: "POST", body: { code } }).then(() => true));
                if (ok) {
                  reset();
                  await load();
                  await refresh();
                  setNotice("Two-step login is on. Other devices were signed out.");
                }
              }}
            >
              <p className="text-sm">We emailed a 6-digit code to {sentTo}. It works for 10 minutes.</p>
              <TextField label="Code from your email" inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={code} onChange={(e) => setCode(e.target.value)} required />
              <div className="flex flex-wrap gap-2">
                <Button type="submit" loading={busy} disabled={code.replace(/\D/g, "").length !== 6}>
                  Turn on
                </Button>
                <Button type="button" variant="secondary" onClick={() => sendCode("setup")} disabled={busy}>
                  Send a new code
                </Button>
                <Button type="button" variant="ghost" onClick={reset}>
                  Cancel
                </Button>
              </div>
            </form>
          )}

          {status.enabled && mode === "none" && (
            <div>
              <Button variant="secondary" onClick={() => sendCode("disable")} loading={busy}>
                Turn off two-step login
              </Button>
            </div>
          )}

          {mode === "disable" && (
            <form
              className="flex flex-col gap-4"
              onSubmit={async (e) => {
                e.preventDefault();
                const ok = await run(() =>
                  api("/api/auth/mfa/disable", { method: "POST", body: { code, password } }).then(() => true),
                );
                if (ok) {
                  reset();
                  await load();
                  await refresh();
                  setNotice("Two-step login is off.");
                }
              }}
            >
              <p className="text-sm">To turn it off, enter your password and the code we emailed to {sentTo}.</p>
              <TextField label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
              <TextField label="Code from your email" inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={code} onChange={(e) => setCode(e.target.value)} required />
              <div className="flex flex-wrap gap-2">
                <Button type="submit" variant="danger" loading={busy} disabled={!password || code.replace(/\D/g, "").length !== 6}>
                  Turn off
                </Button>
                <Button type="button" variant="ghost" onClick={reset}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
        </Card>
      )}

      {status?.enabled && (
        <Card
          title="Remembered devices"
          description={
            status.remembered_devices === 0
              ? "No device is remembered. To skip the code on a device, tick “Remember this device” when you enter your code."
              : `${status.remembered_devices} ${status.remembered_devices === 1 ? "device skips" : "devices skip"} the code for 30 days after you ticked “Remember this device”. ${
                  status.this_device_remembered ? "This device is one of them." : "This device is not."
                } Your password is still needed.`
          }
        >
          {status.remembered_devices > 0 && (
            <div>
              <Button
                variant="secondary"
                loading={busy}
                onClick={async () => {
                  const ok = await run(() => api("/api/auth/devices/forget-all", { method: "POST" }).then(() => true));
                  if (ok) {
                    await load();
                    setNotice("All devices were forgotten. Each one will ask for a code at the next sign-in.");
                  }
                }}
              >
                Forget all devices
              </Button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
