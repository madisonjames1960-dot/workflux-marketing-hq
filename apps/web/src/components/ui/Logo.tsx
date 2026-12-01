/** Workflux mark: a "W" on a blue-to-purple tile, then the product name. */
export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span
        aria-hidden
        className="grid h-9 w-9 place-items-center rounded-lg bg-gradient-to-br from-brand-500 to-accent-500 text-lg font-bold text-white"
      >
        W
      </span>
      {!compact && (
        <span className="leading-tight">
          <span className="block text-sm font-bold">
            Work<span className="text-brand-500">flux</span>
          </span>
          <span className="block text-xs text-muted">Marketing HQ</span>
        </span>
      )}
    </span>
  );
}
