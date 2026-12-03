export type TaskField = {
  name: string;
  label: string;
  type: "text" | "textarea" | "select" | "number";
  required: boolean;
  max_length: number;
  options: { value: string; label: string }[];
  min: number;
  max: number;
  default: string | number | null;
  hint: string;
};
export type TaskDef = { code: string; label: string; description: string; fields: TaskField[] };
export type AIEmployee = {
  code: string;
  name: string;
  title: string;
  summary: string;
  tasks: TaskDef[];
  enabled: boolean;
  instructions: string;
};
export type AIJob = {
  id: string;
  kind: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  output: Record<string, unknown> | null;
  error: string | null;
  attempts: number;
  created_at: string;
  finished_at: string | null;
  employee: string | null;
  task_type: string | null;
  parent_job_id: string | null;
  input: { inputs?: Record<string, unknown> } | null;
};

export const STATUS_LABEL: Record<AIJob["status"], { text: string; tone: "amber" | "green" | "red" | "neutral" }> = {
  queued: { text: "Waiting", tone: "amber" },
  running: { text: "Working…", tone: "amber" },
  succeeded: { text: "Done — ready to review", tone: "green" },
  failed: { text: "Failed", tone: "red" },
  cancelled: { text: "Cancelled", tone: "neutral" },
};

export function isActive(j: AIJob) {
  return j.status === "queued" || j.status === "running";
}

/** "delegated_tasks" -> "Delegated tasks" */
export function humanKey(key: string) {
  const s = key.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
