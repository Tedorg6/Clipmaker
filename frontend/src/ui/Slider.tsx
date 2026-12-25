import { useEffect, useId, useState, type CSSProperties } from "react";

/**
 * A slider with its value as a number you can type. Double-click the slider or its label to go back
 * to the starting value. `format` gives the words a screen reader says ("120 percent").
 */
export function Slider({
  label,
  value,
  onChange,
  min,
  max,
  step = 1,
  defaultValue,
  unit = "",
  format,
  disabled = false,
  hideLabel = false,
  onCommit,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  min: number;
  max: number;
  step?: number;
  defaultValue?: number;
  unit?: string;
  format?: (v: number) => string;
  disabled?: boolean;
  hideLabel?: boolean;
  /** Called once when a drag or typed change ends (for one undo step per change). */
  onCommit?: (v: number) => void;
}) {
  const id = useId();
  const decimals = (String(step).split(".")[1] ?? "").length;
  const shown = value.toFixed(decimals);
  const [text, setText] = useState(shown);
  useEffect(() => setText(shown), [shown]);

  const clamp = (v: number) => Math.min(max, Math.max(min, Math.round(v / step) * step));
  const reset = () => {
    if (defaultValue === undefined || disabled) return;
    onChange(defaultValue);
    onCommit?.(defaultValue);
  };
  const commitText = () => {
    const v = Number(text.replace(",", "."));
    if (Number.isFinite(v)) {
      const c = clamp(v);
      onChange(c);
      onCommit?.(c);
      setText(c.toFixed(decimals));
    } else setText(shown);
  };
  const fill = ((value - min) / (max - min)) * 100;

  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="flex items-center justify-between gap-3">
        <label
          htmlFor={id}
          onDoubleClick={reset}
          className={hideLabel ? "sr-only" : "text-sm font-semibold text-paper"}
          title={defaultValue !== undefined ? "Double-click to reset" : undefined}
        >
          {label}
        </label>
        <span className="flex items-center gap-1 text-sm text-muted">
          <input
            aria-label={`${label}, typed value`}
            inputMode="decimal"
            disabled={disabled}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onBlur={commitText}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
              if (e.key === "Escape") setText(shown);
            }}
            className="tabular h-7 w-14 rounded-sm border border-control-edge bg-bay px-1.5 text-right text-sm text-paper hover:border-paper/70"
          />
          {unit && <span aria-hidden>{unit}</span>}
        </span>
      </div>
      <input
        id={id}
        type="range"
        className="cm-range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        aria-valuetext={format ? format(value) : `${shown}${unit ? ` ${unit}` : ""}`}
        style={{ "--fill": `${fill}%` } as CSSProperties}
        onChange={(e) => onChange(Number(e.target.value))}
        onPointerUp={(e) => onCommit?.(Number((e.target as HTMLInputElement).value))}
        onKeyUp={(e) => onCommit?.(Number((e.target as HTMLInputElement).value))}
        onDoubleClick={reset}
      />
    </div>
  );
}
