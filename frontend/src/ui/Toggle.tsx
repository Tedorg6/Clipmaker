import { useId, type ReactNode } from "react";

/** An on/off switch with its label on the left and an optional explanation below. */
export function Toggle({
  label,
  checked,
  onChange,
  hint,
  disabled = false,
}: {
  label: ReactNode;
  checked: boolean;
  onChange: (v: boolean) => void;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="flex max-w-xl items-start justify-between gap-4">
      <div className="min-w-0">
        <span id={id} className="text-sm font-semibold text-paper">
          {label}
        </span>
        {hint && (
          <p id={`${id}-hint`} className="mt-0.5 text-sm text-muted">
            {hint}
          </p>
        )}
      </div>
      <Switch checked={checked} onChange={onChange} disabled={disabled} labelledBy={id} describedBy={hint ? `${id}-hint` : undefined} />
    </div>
  );
}

/** The switch alone, for a row that already shows what it is for (give it a label for screen readers). */
export function Switch({ checked, onChange, disabled = false, label, labelledBy, describedBy }: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  label?: string;
  labelledBy?: string;
  describedBy?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative mt-0.5 inline-flex h-6 w-10 shrink-0 items-center rounded-full border transition-colors duration-150 disabled:opacity-45 ${
        checked ? "border-amber bg-amber-fill" : "border-control-edge bg-bay hover:border-paper/70"
      }`}
    >
      <span
        aria-hidden
        className={`absolute left-0.5 h-4 w-4 rounded-full transition-transform duration-150 ease-out ${
          checked ? "translate-x-4 bg-amber-ink" : "translate-x-0 bg-muted"
        }`}
      />
    </button>
  );
}
