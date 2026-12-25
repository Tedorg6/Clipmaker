export function Spinner({ small = false, label }: { small?: boolean; label?: string }) {
  const size = small ? "h-4 w-4 border-2" : "h-6 w-6 border-[3px]";
  return (
    <span role={label ? "status" : undefined} className="inline-flex items-center gap-2">
      <span aria-hidden className={`cm-spin inline-block rounded-full border-current border-r-transparent ${size}`} />
      {label && <span>{label}</span>}
    </span>
  );
}

/** One honest bar: value is 0 to 1. */
export function ProgressBar({ value, label, size = "md" }: { value: number; label: string; size?: "sm" | "md" }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      className={`w-full overflow-hidden rounded-full bg-raised ${size === "sm" ? "h-1.5" : "h-2.5"}`}
    >
      <div className="h-full rounded-full bg-amber transition-[width] duration-500 ease-out" style={{ width: `${pct}%` }} />
    </div>
  );
}

/** A still placeholder in the shape of what is loading. */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden className={`cm-skeleton rounded-sm ${className}`} />;
}
