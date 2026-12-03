import { Badge } from "@/components/ui/Badge";
import { STATUS, type ContentStatus } from "@/lib/contentTypes";

export function StatusBadge({ status }: { status: ContentStatus }) {
  const s = STATUS[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}
