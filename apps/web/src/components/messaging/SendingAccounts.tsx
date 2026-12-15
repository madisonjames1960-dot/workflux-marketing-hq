"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Provider = "smtp" | "resend" | "http_email";
type Role = "primary" | "backup";

export type SendingAccount = {
  id: string;
  provider: Provider;
  role: Role;
  name: string;
  config: Record<string, string | number>;
  secret_set: boolean;
  hourly_limit: number;
  daily_limit: number;
  status: "untested" | "ok" | "error";
  last_tested_at: string | null;
  last_error: string | null;
  warnings: string[];
};
type Accounts = Record<"email" | "sms", Record<Role, SendingAccount | null>>;
type TestResult = { ok: boolean | null; message: string };
type DomainCheck = { domain: string; passed: number; total: number; items: { key: string; label: string; ok: boolean | null; found: string; fix: string }[] };

const PROVIDER_LABEL: Record<Provider, string> = { smtp: "SMTP server", resend: "Resend", http_email: "HTTP API" };
const STATUS: Record<SendingAccount["status"], { label: string; tone: "neutral" | "green" | "red" }> = {
  untested: { label: "Not tested yet", tone: "neutral" },
  ok: { label: "Working", tone: "green" },
  error: { label: "Problem", tone: "red" },
};

/** Common providers, to fill in the server and port. Settings come from each provider's help pages. */
const PRESETS: { label: string; host: string; port: number }[] = [
  { label: "Gmail / Google Workspace", host: "smtp.gmail.com", port: 587 },
  { label: "Zoho Mail", host: "smtp.zoho.com", port: 465 },
  { label: "Microsoft 365 / Outlook", host: "smtp.office365.com", port: 587 },
  { label: "Brevo", host: "smtp-relay.brevo.com", port: 587 },
  { label: "Mailgun", host: "smtp.mailgun.org", port: 587 },
  { label: "Amazon SES (Europe, Ireland)", host: "email-smtp.eu-west-1.amazonaws.com", port: 587 },
];

type Form = {
  provider: Provider;
  from_name: string;
  from_email: string;
  reply_to: string;
  host: string;
  port: string;
  username: string;
  url: string;
  auth_header: string;
  to_field: string;
  subject_field: string;
  text_field: string;
  html_field: string;
  from_field: string;
  secret: string;
  hourly_limit: string;
  daily_limit: string;
};

function startForm(a: SendingAccount | null): Form {
  const c = (k: string, d = "") => String(a?.config[k] ?? d);
  return {
    provider: a?.provider ?? "smtp",
    from_name: c("from_name"),
    from_email: c("from_email"),
    reply_to: c("reply_to"),
    host: c("host"),
    port: c("port", "587"),
    username: c("username"),
    url: c("url"),
    auth_header: c("auth_header", "Authorization"),
    to_field: c("to_field", "to"),
    subject_field: c("subject_field", "subject"),
    text_field: c("text_field", "text"),
    html_field: c("html_field", "html"),
    from_field: c("from_field", "from"),
    secret: "",
    hourly_limit: String(a?.hourly_limit ?? 100),
    daily_limit: String(a?.daily_limit ?? 500),
  };
}

function AccountForm({ role, start, onDone, onCancel }: { role: Role; start: SendingAccount | null; onDone: () => void; onCancel: () => void }) {
  const [f, setF] = useState<Form>(startForm(start));
  const [advanced, setAdvanced] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const keepSecret = Boolean(start?.secret_set && start.provider === f.provider);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {
      provider: f.provider,
      from_name: f.from_name.trim(),
      from_email: f.from_email.trim(),
      hourly_limit: Number(f.hourly_limit) || 100,
      daily_limit: Number(f.daily_limit) || 500,
    };
    if (f.reply_to.trim()) body.reply_to = f.reply_to.trim();
    if (f.secret) body.secret = f.secret;
    if (f.provider === "smtp") Object.assign(body, { host: f.host.trim(), port: Number(f.port), username: f.username.trim() });
    if (f.provider === "http_email")
      Object.assign(body, {
        url: f.url.trim(),
        auth_header: f.auth_header.trim(),
        to_field: f.to_field.trim(),
        subject_field: f.subject_field.trim(),
        text_field: f.text_field.trim(),
        html_field: f.html_field.trim(),
        from_field: f.from_field.trim(),
      });
    try {
      await api(`/api/messaging/sending-accounts/email/${role}`, { method: "PUT", body });
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4">
      {error && <Alert tone="error">{error}</Alert>}
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">How do you send?</legend>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(PROVIDER_LABEL) as Provider[]).map((p) => (
            <button
              key={p}
              type="button"
              aria-pressed={f.provider === p}
              onClick={() => setF({ ...f, provider: p })}
              className={`min-h-10 rounded-full border px-4 text-sm ${f.provider === p ? "border-brand-500 bg-brand-500 text-white" : "border-slate-300 bg-white"}`}
            >
              {PROVIDER_LABEL[p]}
            </button>
          ))}
        </div>
        <p className="text-xs text-muted">
          {f.provider === "smtp" && "Any email provider: Gmail, Zoho, Outlook, Brevo, Mailgun, your web host…"}
          {f.provider === "resend" && "Paste a Resend API key. Your sending domain must be verified in Resend."}
          {f.provider === "http_email" && "Any other email service with a web API (JSON)."}
        </p>
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Sender name" maxLength={100} value={f.from_name} onChange={set("from_name")} placeholder="e.g. Mama Put Kitchen" />
        <TextField label="Sender email" type="email" required maxLength={320} value={f.from_email} onChange={set("from_email")} placeholder="hello@yourbusiness.com" />
        <TextField label="Replies go to (optional)" type="email" maxLength={320} value={f.reply_to} onChange={set("reply_to")} />
      </div>

      {f.provider === "smtp" && (
        <>
          <SelectField
            label="Quick fill (optional)"
            value=""
            onChange={(e) => {
              const p = PRESETS.find((x) => x.label === e.target.value);
              if (p) setF({ ...f, host: p.host, port: String(p.port) });
            }}
            options={[{ value: "", label: "Choose your provider to fill server and port" }, ...PRESETS.map((p) => ({ value: p.label, label: p.label }))]}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Server" required maxLength={253} value={f.host} onChange={set("host")} placeholder="smtp.yourprovider.com" autoCapitalize="none" spellCheck={false} />
            <SelectField
              label="Port"
              value={f.port}
              onChange={set("port")}
              options={[
                { value: "587", label: "587 (STARTTLS, most common)" },
                { value: "465", label: "465 (SSL)" },
                { value: "2525", label: "2525 (STARTTLS)" },
                { value: "25", label: "25 (STARTTLS)" },
              ]}
            />
            <TextField label="Username" required maxLength={320} value={f.username} onChange={set("username")} autoCapitalize="none" spellCheck={false} />
            <TextField
              label="Password"
              type="password"
              autoComplete="new-password"
              maxLength={2000}
              value={f.secret}
              onChange={set("secret")}
              placeholder={keepSecret ? "Saved (leave empty to keep)" : ""}
              hint="Gmail and Zoho need an “app password”, not your normal one."
            />
          </div>
        </>
      )}

      {f.provider === "resend" && (
        <TextField label="Resend API key" type="password" autoComplete="new-password" maxLength={2000} value={f.secret} onChange={set("secret")} placeholder={keepSecret ? "Saved (leave empty to keep)" : "re_…"} />
      )}

      {f.provider === "http_email" && (
        <>
          <TextField label="API address" required type="url" maxLength={500} value={f.url} onChange={set("url")} placeholder="https://api.yourservice.com/send" autoCapitalize="none" spellCheck={false} />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Key header name" maxLength={60} value={f.auth_header} onChange={set("auth_header")} />
            <TextField
              label="Key header value"
              type="password"
              autoComplete="new-password"
              maxLength={2000}
              value={f.secret}
              onChange={set("secret")}
              placeholder={keepSecret ? "Saved (leave empty to keep)" : "e.g. Bearer abc123"}
            />
          </div>
          <button type="button" className="self-start text-sm font-medium text-brand-600 underline" onClick={() => setAdvanced(!advanced)} aria-expanded={advanced}>
            {advanced ? "Hide field names" : "Change field names (if your service uses other names)"}
          </button>
          {advanced && (
            <div className="grid gap-4 sm:grid-cols-3">
              {(["to_field", "subject_field", "text_field", "html_field", "from_field"] as const).map((k) => (
                <TextField key={k} label={`Field for “${k.replace("_field", "")}”`} maxLength={60} value={f[k]} onChange={set(k)} />
              ))}
            </div>
          )}
        </>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Most emails per hour" inputMode="numeric" value={f.hourly_limit} onChange={(e) => setF({ ...f, hourly_limit: e.target.value.replace(/\D/g, "") })} hint="Check your provider’s limit. Sending slower avoids being blocked." />
        <TextField label="Most emails per day" inputMode="numeric" value={f.daily_limit} onChange={(e) => setF({ ...f, daily_limit: e.target.value.replace(/\D/g, "") })} />
      </div>

      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={busy}>
          Save account
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AccountCard({ role, account, canManage, hasPrimary, onChange }: { role: Role; account: SendingAccount | null; canManage: boolean; hasPrimary: boolean; onChange: () => void }) {
  const [editing, setEditing] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);
  const [busy, setBusy] = useState<"test" | "send" | null>(null);
  const [confirm, setConfirm] = useState(false);
  const title = role === "primary" ? "Main email account" : "Backup email account";
  const description = role === "primary" ? "Your campaigns are sent through this account." : "Used only if the main account fails, so your campaign keeps going.";

  async function run(kind: "test" | "send") {
    setBusy(kind);
    setResult(null);
    try {
      const r = await api<TestResult>(`/api/messaging/sending-accounts/email/${role}/${kind === "test" ? "test" : "test-send"}`, { method: "POST" });
      setResult(r);
      onChange();
    } catch (e) {
      setResult({ ok: false, message: e instanceof ApiError ? e.message : "Could not run the test." });
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    try {
      await api(`/api/messaging/sending-accounts/email/${role}`, { method: "DELETE" });
      setConfirm(false);
      onChange();
    } catch (e) {
      setResult({ ok: false, message: e instanceof ApiError ? e.message : "Could not remove." });
    }
  }

  return (
    <Card title={title} description={description}>
      {editing ? (
        <AccountForm
          role={role}
          start={account}
          onCancel={() => setEditing(false)}
          onDone={() => {
            setEditing(false);
            setResult({ ok: null, message: "Saved. Now test it." });
            onChange();
          }}
        />
      ) : !account ? (
        <div className="flex flex-col gap-2">
          <p className="text-sm text-muted">{role === "primary" ? "No email account yet." : hasPrimary ? "No backup yet (optional)." : "Add your main account first."}</p>
          {canManage && (role === "primary" || hasPrimary) && (
            <div>
              <Button variant={role === "primary" ? "primary" : "secondary"} onClick={() => setEditing(true)}>
                {role === "primary" ? "Add email account" : "Add backup account"}
              </Button>
            </div>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-3" data-testid={`account-${role}`}>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{PROVIDER_LABEL[account.provider]}</span>
            {account.provider === "smtp" && <span className="break-all text-sm text-muted">{String(account.config.host)}</span>}
            <Badge tone={STATUS[account.status].tone}>{STATUS[account.status].label}</Badge>
          </div>
          <p className="text-sm [overflow-wrap:anywhere]">
            Sends as <strong>{account.config.from_name ? `${account.config.from_name} <${account.config.from_email}>` : String(account.config.from_email)}</strong>
          </p>
          <p className="text-xs text-muted">
            Up to {account.hourly_limit} an hour and {account.daily_limit} a day
            {account.last_tested_at ? ` · last tested ${new Date(account.last_tested_at).toLocaleString()}` : ""}
          </p>
          {account.status === "error" && account.last_error && !result && <Alert tone="error">{account.last_error}</Alert>}
          {account.warnings.map((w) => (
            <Alert key={w} tone="warning">
              {w}
            </Alert>
          ))}
          {result && <Alert tone={result.ok === false ? "error" : result.ok ? "success" : "info"}>{result.message}</Alert>}
          {canManage && (
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" loading={busy === "test"} disabled={busy !== null} onClick={() => run("test")}>
                Test connection
              </Button>
              <Button variant="secondary" loading={busy === "send"} disabled={busy !== null} onClick={() => run("send")}>
                Send a test email to me
              </Button>
              <Button variant="ghost" onClick={() => setEditing(true)}>
                Edit
              </Button>
              {confirm ? (
                <Button variant="danger" onClick={remove}>
                  Yes, remove
                </Button>
              ) : (
                <Button variant="ghost" onClick={() => setConfirm(true)}>
                  Remove
                </Button>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function DomainCheckCard({ defaultDomain }: { defaultDomain: string }) {
  const [domain, setDomain] = useState("");
  const [result, setResult] = useState<DomainCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function check(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const d = domain.trim() || defaultDomain;
      setResult(await api<DomainCheck>(`/api/messaging/domain-check${d ? `?domain=${encodeURIComponent(d)}` : ""}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not check.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Will my emails land in the inbox?" description="Checks your domain’s settings that email providers look at before trusting your messages.">
      <form onSubmit={check} className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <TextField label="Domain" className="flex-1" maxLength={253} value={domain} onChange={(e) => setDomain(e.target.value)} placeholder={defaultDomain || "yourbusiness.com"} autoCapitalize="none" spellCheck={false} />
        <Button type="submit" variant="secondary" loading={busy}>
          Check domain
        </Button>
      </form>
      {error && (
        <div className="mt-3">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
      {result && (
        <div className="mt-4 flex flex-col gap-2" data-testid="domain-check">
          <p className="text-sm font-medium">
            {result.domain}: {result.passed} of {result.total} look good
          </p>
          <ul className="flex flex-col gap-2">
            {result.items.map((i) => (
              <li key={i.key} className="rounded-lg border border-slate-200 p-3 text-sm">
                <p className="flex items-center gap-2 font-medium">
                  <span aria-hidden>{i.ok === true ? "✅" : i.ok === false ? "❌" : "❔"}</span>
                  {i.label}
                  <span className="sr-only">{i.ok === true ? "(good)" : i.ok === false ? "(needs fixing)" : "(could not tell)"}</span>
                </p>
                {i.found && <p className="mt-1 break-all text-xs text-muted">Found: {i.found}</p>}
                {i.fix && <p className="mt-1 text-slate-700">{i.fix}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

export function SendingAccounts({ canManage }: { canManage: boolean }) {
  const accounts = useApi<Accounts>("/api/messaging/sending-accounts");
  if (accounts.error) return <Alert tone="error">{accounts.error}</Alert>;
  if (!accounts.data) return <PageSpinner />;
  const email = accounts.data.email;
  const fromDomain = String(email.primary?.config.from_email ?? "").split("@")[1] ?? "";
  return (
    <div className="flex flex-col gap-4">
      <Alert tone="info">
        Emails go out through <strong>your own</strong> email account, so replies come to you and your sending reputation stays yours.
        {!canManage && " Only owners and admins can change these settings."}
      </Alert>
      <AccountCard role="primary" account={email.primary} canManage={canManage} hasPrimary={Boolean(email.primary)} onChange={accounts.reload} />
      <AccountCard role="backup" account={email.backup} canManage={canManage} hasPrimary={Boolean(email.primary)} onChange={accounts.reload} />
      <DomainCheckCard defaultDomain={fromDomain} />
      <Card title="SMS account" description="Connect Twilio or another SMS service to send text messages.">
        <p className="text-sm text-muted">Coming in the next update.</p>
      </Card>
    </div>
  );
}
