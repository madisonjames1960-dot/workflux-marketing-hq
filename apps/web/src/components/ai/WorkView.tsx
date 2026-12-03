"use client";

import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { humanKey } from "@/lib/aiTypes";

/** Shows any AI result (text, lists, objects) as readable blocks. Text only, never HTML. */
export function WorkView({ output }: { output: Record<string, unknown> }) {
  return (
    <div className="flex flex-col gap-4">
      {Object.entries(output).map(([k, v]) =>
        k === "delegated_tasks" ? (
          <Delegated key={k} items={v as Delegation[]} />
        ) : isEmpty(v) ? null : (
          <section key={k}>
            <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">{humanKey(k)}</h4>
            <Value value={v} />
          </section>
        ),
      )}
    </div>
  );
}

function isEmpty(v: unknown) {
  return v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0);
}

function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") return <TextBlock text={value} />;
  if (typeof value === "number" || typeof value === "boolean") return <p className="text-sm">{String(value)}</p>;
  if (Array.isArray(value)) {
    if (value.every((x) => typeof x === "string" || typeof x === "number"))
      return (
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {value.map((x, i) => (
            <li key={i} className="whitespace-pre-wrap break-words">
              {String(x)}
            </li>
          ))}
        </ul>
      );
    return (
      <div className="flex flex-col gap-2">
        {value.map((x, i) => (
          <div key={i} className="rounded-lg border border-slate-200 p-3">
            <Value value={x} />
          </div>
        ))}
      </div>
    );
  }
  if (typeof value === "object")
    return (
      <dl className="flex flex-col gap-2">
        {Object.entries(value as Record<string, unknown>).map(([k, v]) =>
          isEmpty(v) ? null : (
            <div key={k}>
              <dt className="text-xs font-medium text-muted">{humanKey(k)}</dt>
              <dd className="text-sm">
                <Value value={v} />
              </dd>
            </div>
          ),
        )}
      </dl>
    );
  return null;
}

function TextBlock({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div>
      <p className="whitespace-pre-wrap break-words text-sm">{text}</p>
      {text.length > 80 && (
        <button
          type="button"
          onClick={() => navigator.clipboard?.writeText(text).then(() => setCopied(true))}
          className="mt-1 min-h-8 text-xs font-medium text-brand-600 hover:underline"
        >
          {copied ? "Copied ✓" : "Copy"}
        </button>
      )}
    </div>
  );
}

type Delegation = { employee: string; task: string; topic: string; reason: string; status: string; note?: string; job_id?: string };

const D_TONE = { queued: "green", needs_input: "amber", skipped: "neutral" } as const;
const D_LABEL = { queued: "Handed out", needs_input: "Needs your input", skipped: "Skipped" } as const;

function Delegated({ items }: { items: Delegation[] }) {
  if (!Array.isArray(items) || !items.length) return null;
  return (
    <section>
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Work handed to the team</h4>
      <ul className="flex flex-col gap-2">
        {items.map((d, i) => (
          <li key={i} className="flex flex-col gap-1 rounded-lg border border-slate-200 p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Link href={`/ai-team/${encodeURIComponent(d.employee)}`} className="font-medium text-brand-700 hover:underline">
                {humanKey(d.employee)}
              </Link>
              <span className="text-muted">· {humanKey(d.task)}</span>
              <Badge tone={D_TONE[d.status as keyof typeof D_TONE] ?? "neutral"}>{D_LABEL[d.status as keyof typeof D_LABEL] ?? d.status}</Badge>
            </div>
            {d.topic && <p>{d.topic}</p>}
            {d.note && <p className="text-xs text-muted">{d.note}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}
