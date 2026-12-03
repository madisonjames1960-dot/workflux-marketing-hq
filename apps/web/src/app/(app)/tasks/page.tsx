"use client";

import { JobList } from "@/components/ai/JobList";
import { useSession } from "@/lib/session";

export default function TasksPage() {
  const { session } = useSession();
  const role = session?.organizations.find((o) => o.id === session.current_organization_id)?.role;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Tasks</h1>
        <p className="mt-1 text-sm text-muted">Everything your AI team has worked on in this workspace, newest first.</p>
      </div>
      <JobList query="limit=50" canCancel={role === "owner" || role === "admin" || role === "member"} empty="No AI work yet. Open AI Employees and give someone a task." />
    </div>
  );
}
