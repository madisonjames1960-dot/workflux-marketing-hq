"use client";

import { useState } from "react";

/** A headline number. */
export function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface p-4">
      <p className="text-xs font-medium text-muted">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">{value}</p>
      {note && <p className="mt-1 text-xs text-muted">{note}</p>}
    </div>
  );
}

type Row = { label: string; value: number };

/** One series, compared across a few named things: horizontal bars, values written out. */
export function BarList({ rows, unit, empty }: { rows: Row[]; unit?: string; empty: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (!rows.length) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ul className="flex flex-col gap-2">
      {rows.map((r) => (
        <li key={r.label} className="grid grid-cols-[minmax(0,8rem)_1fr_auto] items-center gap-3 text-sm" title={`${r.label}: ${r.value}${unit ? " " + unit : ""}`}>
          <span className="truncate text-slate-700">{r.label}</span>
          <span className="h-3 rounded-r bg-slate-100" aria-hidden>
            <span className="block h-3 rounded-r bg-brand-500" style={{ width: `${(100 * r.value) / max}%`, minWidth: r.value ? 4 : 0 }} />
          </span>
          <span className="tabular-nums text-ink">{r.value.toLocaleString()}</span>
        </li>
      ))}
    </ul>
  );
}

/** One measure over weeks: thin columns anchored to the baseline, hover shows the week. */
export function WeeklyColumns({ label, points }: { label: string; points: { week: string; value: number }[] }) {
  const [table, setTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...points.map((p) => p.value));
  const total = points.reduce((a, p) => a + p.value, 0);
  const fmt = (w: string) => new Date(w + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="flex items-center justify-between text-sm">
        <span className="font-medium">
          {label} <span className="font-normal text-muted">· {total.toLocaleString()} in 12 weeks</span>
        </span>
        <button type="button" onClick={() => setTable(!table)} className="text-xs font-medium text-brand-400 hover:underline">
          {table ? "Show chart" : "Show as table"}
        </button>
      </figcaption>
      {table ? (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-xs text-muted">
              <th className="py-1 font-medium">Week starting</th>
              <th className="py-1 text-right font-medium">{label}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p) => (
              <tr key={p.week} className="border-t border-slate-100">
                <td className="py-1">{fmt(p.week)}</td>
                <td className="py-1 text-right tabular-nums">{p.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="relative">
          <div className="flex h-32 items-end gap-[2px] border-b border-slate-300" role="img" aria-label={`${label} per week for the last 12 weeks, ${total} in total`}>
            {points.map((p, i) => (
              <div
                key={p.week}
                className="flex h-full flex-1 items-end"
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
                onFocus={() => setHover(i)}
                onBlur={() => setHover(null)}
                tabIndex={0}
                aria-label={`Week of ${fmt(p.week)}: ${p.value}`}
              >
                <div className={`w-full rounded-t-[4px] ${hover === i ? "bg-brand-400" : "bg-brand-500"}`} style={{ height: `${(100 * p.value) / max}%`, minHeight: p.value ? 2 : 0 }} />
              </div>
            ))}
          </div>
          {hover !== null && (
            <div className="pointer-events-none absolute -top-2 left-1/2 -translate-x-1/2 rounded-md border border-slate-300 bg-black px-2 py-1 text-xs text-white shadow">
              Week of {fmt(points[hover].week)}: <strong>{points[hover].value}</strong>
            </div>
          )}
          <div className="mt-1 flex justify-between text-[11px] text-muted">
            <span>{fmt(points[0].week)}</span>
            <span>{fmt(points[points.length - 1].week)}</span>
          </div>
        </div>
      )}
    </figure>
  );
}
