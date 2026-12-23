"use client";

import { useId, useState, type TextareaHTMLAttributes } from "react";

export function TextArea({
  label,
  hint,
  className = "",
  ...rest
}: { label: string; hint?: string; ref?: React.Ref<HTMLTextAreaElement> } & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId();
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label htmlFor={id} className="text-sm font-medium text-ink">
        {label}
      </label>
      <textarea
        id={id}
        rows={4}
        {...rest}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className="rounded-lg border border-slate-300 bg-surface px-3 py-2 text-base text-ink placeholder:text-slate-400 sm:text-sm"
      />
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Pick several options. Each option is a toggle button (works with keyboard and touch). */
export function ChipPicker({
  label,
  options,
  value,
  onChange,
  max,
  suggested = [],
}: {
  label: string;
  options: { code: string; label: string }[];
  value: string[];
  onChange: (v: string[]) => void;
  max?: number;
  suggested?: string[];
}) {
  const full = max !== undefined && value.length >= max;
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-sm font-medium text-ink">
        {label}
        {max !== undefined && <span className="ml-1 font-normal text-muted">(up to {max})</span>}
      </legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => {
          const on = value.includes(o.code);
          return (
            <button
              key={o.code}
              type="button"
              aria-pressed={on}
              disabled={!on && full}
              onClick={() => onChange(on ? value.filter((v) => v !== o.code) : [...value, o.code])}
              className={`min-h-10 rounded-full border px-3 text-sm transition-colors disabled:opacity-40 ${
                on
                  ? "border-brand-500 bg-brand-500 text-white"
                  : "border-slate-300 bg-surface text-ink hover:border-brand-500"
              }`}
            >
              {o.label}
              {!on && suggested.includes(o.code) && <span className="ml-1 text-xs text-brand-400">★</span>}
            </button>
          );
        })}
      </div>
      {suggested.length > 0 && <p className="text-xs text-muted">★ = common for your industry</p>}
    </fieldset>
  );
}

/** Edit a short list of words or sentences. */
export function ListEditor({
  label,
  value,
  onChange,
  placeholder,
  max = 20,
  maxLength = 200,
}: {
  label: string;
  value: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
  max?: number;
  maxLength?: number;
}) {
  const [draft, setDraft] = useState("");
  const id = useId();
  function add() {
    const v = draft.trim();
    if (!v || value.includes(v) || value.length >= max) return;
    onChange([...value, v]);
    setDraft("");
  }
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={id} className="text-sm font-medium text-ink">
        {label}
      </label>
      {value.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {value.map((v) => (
            <li key={v} className="inline-flex items-center gap-1 rounded-full bg-slate-100 py-1 pl-3 pr-1 text-sm">
              <span className="break-all">{v}</span>
              <button
                type="button"
                aria-label={`Remove ${v}`}
                onClick={() => onChange(value.filter((x) => x !== v))}
                className="inline-flex h-7 w-7 items-center justify-center rounded-full hover:bg-slate-200"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex gap-2">
        <input
          id={id}
          value={draft}
          maxLength={maxLength}
          placeholder={placeholder}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
          disabled={value.length >= max}
          className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-300 bg-surface px-3 text-base sm:text-sm"
        />
        <button
          type="button"
          onClick={add}
          disabled={!draft.trim() || value.length >= max}
          className="min-h-11 rounded-lg border border-slate-300 px-4 text-sm font-medium hover:bg-slate-50 disabled:opacity-50"
        >
          Add
        </button>
      </div>
    </div>
  );
}
