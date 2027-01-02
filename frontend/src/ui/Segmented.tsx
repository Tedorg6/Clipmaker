import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

/** Arrow keys, Home and End move between the options of a radio group or tab list. */
export function rovingKeys<T>(e: KeyboardEvent, values: T[], current: T, choose: (v: T) => void, vertical = false): void {
  const back = vertical ? "ArrowUp" : "ArrowLeft";
  const next = vertical ? "ArrowDown" : "ArrowRight";
  const i = Math.max(0, values.indexOf(current));
  let j: number | null = null;
  if (e.key === next || (!vertical && e.key === "ArrowDown")) j = (i + 1) % values.length;
  else if (e.key === back || (!vertical && e.key === "ArrowUp")) j = (i - 1 + values.length) % values.length;
  else if (e.key === "Home") j = 0;
  else if (e.key === "End") j = values.length - 1;
  if (j === null) return;
  e.preventDefault();
  choose(values[j]);
  const group = (e.currentTarget as HTMLElement).closest("[role=radiogroup],[role=tablist]");
  requestAnimationFrame(() => group?.querySelectorAll<HTMLElement>("[role=radio],[role=tab]")[j!]?.focus());
}

/**
 * A row of choices where exactly one is on: a radio group. The chosen one has a raised fill and an
 * amber edge. Use it for 2 to 5 short options; longer lists use Select.
 */
export function Segmented<T extends string | number>({
  label,
  value,
  options,
  onChange,
  hideLabel = false,
  size = "md",
  wrap = true,
  onPreview,
}: {
  label: string;
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (v: T) => void;
  hideLabel?: boolean;
  size?: "sm" | "md";
  wrap?: boolean;
  /** Called with the choice under the pointer, and null when it leaves: for showing a choice before it's made. */
  onPreview?: (v: T | null) => void;
}) {
  const id = useId();
  const group = useRef<HTMLDivElement>(null);
  const values = options.map((o) => o.value);
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span id={id} className={hideLabel ? "sr-only" : "text-sm font-semibold text-paper"}>
        {label}
      </span>
      <div
        ref={group}
        role="radiogroup"
        aria-labelledby={id}
        className={`inline-flex max-w-full gap-1 self-start rounded-md border border-control-edge bg-bay p-0.5 ${wrap ? "flex-wrap" : ""}`}
        onMouseLeave={onPreview ? () => onPreview(null) : undefined}
      >
        {options.map((o, i) => {
          const on = o.value === value;
          const none = !values.includes(value); // nothing chosen yet: the first one takes the Tab key
          return (
            <button
              key={String(o.value)}
              type="button"
              role="radio"
              aria-checked={on}
              title={o.title}
              tabIndex={on || (none && i === 0) ? 0 : -1}
              onClick={() => {
                onPreview?.(null);
                onChange(o.value);
              }}
              onMouseEnter={onPreview ? () => onPreview(o.value) : undefined}
              onKeyDown={(e) => rovingKeys(e, values, value, onChange)}
              className={`inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-sm px-3 font-semibold transition-colors duration-150 ${
                size === "sm" ? "h-7 text-sm pointer-coarse:h-9" : "h-8 text-sm pointer-coarse:h-10"
              } ${on ? "bg-raised text-paper shadow-[inset_0_0_0_1.5px_var(--amber)]" : "text-muted hover:bg-raised hover:text-paper"}`}
            >
              {o.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}
