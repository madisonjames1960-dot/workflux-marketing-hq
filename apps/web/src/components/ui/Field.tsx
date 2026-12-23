import { useId, type InputHTMLAttributes, type SelectHTMLAttributes } from "react";

type Base = { label: string; hint?: string; error?: string };

export function TextField({ label, hint, error, className = "", ...rest }: Base & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label htmlFor={id} className="text-sm font-medium text-ink">
        {label}
      </label>
      <input
        id={id}
        {...rest}
        aria-invalid={error ? true : undefined}
        aria-describedby={[hint && hintId, error && errorId].filter(Boolean).join(" ") || undefined}
        className={`min-h-11 rounded-lg border bg-surface px-3 py-2 text-base text-ink placeholder:text-slate-400 sm:text-sm ${error ? "border-red-500" : "border-slate-300"}`}
      />
      {hint && !error && (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="text-xs text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}

export function SelectField({
  label,
  options,
  className = "",
  ...rest
}: Base & SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }) {
  const id = useId();
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label htmlFor={id} className="text-sm font-medium text-ink">
        {label}
      </label>
      <select
        id={id}
        {...rest}
        className="min-h-11 w-full min-w-0 rounded-lg border border-slate-300 bg-surface px-3 py-2 text-base text-ink sm:text-sm"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}
