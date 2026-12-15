"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { JobList } from "@/components/ai/JobList";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import type { AIEmployee, TaskDef } from "@/lib/aiTypes";
import { useSession } from "@/lib/session";
import { canManageBrand, useApi } from "@/lib/useApi";

function defaults(task: TaskDef): Record<string, string> {
  return Object.fromEntries(task.fields.map((f) => [f.name, f.default === null ? "" : String(f.default)]));
}

export default function EmployeePage() {
  const { code } = useParams<{ code: string }>();
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  const canManage = canManageBrand(role);
  const canRun = role === "owner" || role === "admin" || role === "member";
  const team = useApi<AIEmployee[]>("/api/ai/employees");
  const status = useApi<{ enabled: boolean }>("/api/ai/status");
  const emp = team.data?.find((e) => e.code === code);
  const [taskCode, setTaskCode] = useState<string>("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [instructions, setInstructions] = useState("");
  const [on, setOn] = useState(true);

  useEffect(() => {
    if (emp && !taskCode) {
      setTaskCode(emp.tasks[0].code);
      setValues(defaults(emp.tasks[0]));
      setInstructions(emp.instructions);
    }
  }, [emp, taskCode]);
  useEffect(() => {
    if (emp) setOn(emp.enabled);
  }, [emp]);

  if (team.error) return <Alert tone="error">{team.error}</Alert>;
  if (!team.data) return <PageSpinner />;
  if (!emp) return <Alert tone="error">This AI employee was not found.</Alert>;
  const task = emp.tasks.find((t) => t.code === taskCode) ?? emp.tasks[0];
  const aiReady = status.data?.enabled ?? false;

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage(null);
    const inputs: Record<string, string | number> = {};
    for (const f of task.fields) {
      const v = (values[f.name] ?? "").trim();
      if (v) inputs[f.name] = f.type === "number" ? Number(v) : v;
    }
    try {
      await api(`/api/ai/employees/${emp!.code}/tasks`, { method: "POST", body: { task: task.code, inputs } });
      setMessage({ tone: "success", text: `${emp!.name} is on it. The result appears below.` });
      setRefresh((n) => n + 1);
      setValues(defaults(task));
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Could not start the task." });
    } finally {
      setBusy(false);
    }
  }

  async function saveSettings(patch: { enabled?: boolean; instructions?: string }) {
    try {
      await api(`/api/ai/employees/${emp!.code}`, { method: "PATCH", body: patch });
      await team.reload();
      setMessage({ tone: "success", text: "Saved." });
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Could not save." });
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/ai-team" className="text-sm text-brand-600 hover:underline">
          ← AI Employees
        </Link>
        <h1 className="mt-2 text-2xl font-semibold">
          {emp.title} <span className="text-base font-normal text-muted">· {emp.name}</span>
        </h1>
        <p className="mt-1 text-sm text-muted">{emp.summary}</p>
      </div>
      {!aiReady && <Alert tone="info">AI is not set up yet. The account owner needs to add an AI key.</Alert>}
      {!emp.enabled && <Alert tone="warning">This AI employee is switched off for this workspace.</Alert>}
      {message && <Alert tone={message.tone}>{message.text}</Alert>}

      {emp.code === "crm" && canManage && emp.enabled && (
        <Card title="Find new leads" description="Describe the people you want. Ngozi searches with your own Monid key, and you choose who to save as leads.">
          <Link href="/leads?tab=find" className="inline-flex min-h-11 items-center rounded-lg bg-brand-500 px-4 text-sm font-medium text-white hover:bg-brand-600">
            Find new leads
          </Link>
        </Card>
      )}

      {canRun && emp.enabled && (
        <Card title="Give a task">
          {emp.tasks.length > 1 && (
            <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Choose a task">
              {emp.tasks.map((t) => (
                <button
                  key={t.code}
                  type="button"
                  aria-pressed={t.code === task.code}
                  onClick={() => {
                    setTaskCode(t.code);
                    setValues(defaults(t));
                  }}
                  className={`min-h-10 rounded-full px-4 text-sm ${t.code === task.code ? "bg-brand-500 text-white" : "bg-slate-100"}`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          )}
          <p className="mb-4 text-sm text-muted">{task.description}</p>
          <form onSubmit={start} className="flex flex-col gap-4">
            <fieldset disabled={busy || !aiReady} className="flex flex-col gap-4">
              {task.fields.map((f) => {
                const common = { value: values[f.name] ?? "", required: f.required };
                if (f.type === "textarea")
                  return <TextArea key={f.name} label={f.label} hint={f.hint || undefined} maxLength={f.max_length} rows={5} {...common} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />;
                if (f.type === "select")
                  return <SelectField key={f.name} label={f.label} {...common} options={f.options} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />;
                return (
                  <TextField
                    key={f.name}
                    label={f.label}
                    type={f.type === "number" ? "number" : "text"}
                    min={f.type === "number" ? f.min : undefined}
                    max={f.type === "number" ? f.max : undefined}
                    maxLength={f.type === "number" ? undefined : f.max_length}
                    hint={f.hint || undefined}
                    {...common}
                    onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
                  />
                );
              })}
            </fieldset>
            <Button type="submit" loading={busy} disabled={!aiReady}>
              Start
            </Button>
          </form>
        </Card>
      )}

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{emp.name}&apos;s work</h2>
        <JobList query={`employee=${encodeURIComponent(emp.code)}`} refreshKey={refresh} canCancel={canRun} empty="No work yet. Give a task above." />
      </section>

      {canManage && (
        <Card title="Settings" description="Only owners and admins see this.">
          <div className="flex flex-col gap-4">
            <label className="flex min-h-11 items-center gap-3 text-sm">
              <input
                type="checkbox"
                className="h-5 w-5"
                checked={on}
                onChange={(e) => {
                  setOn(e.target.checked);
                  saveSettings({ enabled: e.target.checked });
                }}
              />
              {emp.name} is switched on for this workspace
            </label>
            <TextArea
              label="Standing instructions (optional)"
              hint="e.g. Always mention free delivery in Ibadan. Max 1,000 characters."
              maxLength={1000}
              rows={3}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
            />
            <Button variant="secondary" onClick={() => saveSettings({ instructions })}>
              Save instructions
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}
