import type { AIJob } from "./aiTypes";

export type ChatThread = {
  id: string;
  title: string;
  owner_name: string | null;
  mine: boolean;
  last_message_at: string;
  created_at: string;
};

export type ChatJob = Pick<AIJob, "id" | "status" | "output" | "error" | "employee" | "task_type" | "created_at" | "finished_at">;

export type PlannedTask = { employee: string; task: string; label: string; inputs: Record<string, unknown>; why?: string };

export type ChatMessage = {
  id: string;
  role: "user" | "employee" | "system";
  kind: "text" | "plan" | "task" | "note";
  employee: string | null;
  employee_name: string | null;
  body: string;
  data: { tasks?: PlannedTask[]; estimate_usd?: string; inputs?: Record<string, unknown>; why?: string; mentions?: string[] };
  status: "waiting" | "started" | "cancelled" | null;
  created_at: string;
  job: ChatJob | null;
};

export type ThreadView = { thread: ChatThread; messages: ChatMessage[]; can_write: boolean; thinking: boolean };

export type ChatEmployee = { code: string; name: string; title: string; team_enabled: boolean; chat_allowed: boolean };

export type ChatSettings = {
  can_chat: boolean;
  can_manage: boolean;
  members_can_chat: boolean;
  auto_start_limit_usd: string;
  blocked_employees: string[];
  employees: ChatEmployee[];
};
