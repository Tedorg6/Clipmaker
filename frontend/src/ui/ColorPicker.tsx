import { useEffect, useId, useState } from "react";
import { Plus } from "lucide-react";
import { rovingKeys } from "./Segmented";
import { VIDEO_WHITE } from "../content/colors";

const HEX = /^#[0-9a-f]{6}$/i;

/**
 * Pick a color from a few swatches, the system color picker, or by typing #RRGGBB.
 * Swatch colors are video content (caption and text colors), so they come from the caller.
 */
export function ColorPicker({
  label,
  value,
  swatches,
  onChange,
}: {
  label: string;
  value: string;
  swatches: { value: string; label: string }[];
  onChange: (v: string) => void;
}) {
  const id = useId();
  const [text, setText] = useState(value.toUpperCase());
  useEffect(() => setText(value.toUpperCase()), [value]);
  const values = swatches.map((s) => s.value.toUpperCase());
  const current = value.toUpperCase();
  const custom = !values.includes(current);

  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span id={id} className="text-sm font-semibold text-paper">
        {label}
      </span>
      <div className="flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-labelledby={id} className="flex flex-wrap items-center gap-2">
          {swatches.map((s) => {
            const on = s.value.toUpperCase() === current;
            return (
              <button
                key={s.value}
                type="button"
                role="radio"
                aria-checked={on}
                aria-label={s.label}
                title={s.label}
                tabIndex={on || (custom && s === swatches[0]) ? 0 : -1}
                onClick={() => onChange(s.value)}
                onKeyDown={(e) => rovingKeys(e, values, current, onChange)}
                className={`h-7 w-7 rounded-full border border-control-edge transition-transform duration-150 hover:scale-110 pointer-coarse:h-9 pointer-coarse:w-9 ${
                  on ? "ring-2 ring-amber ring-offset-2 ring-offset-panel" : ""
                }`}
                style={{ background: s.value }}
              />
            );
          })}
        </div>
        <label
          className={`relative inline-flex h-7 w-7 items-center justify-center rounded-full border border-dashed border-control-edge text-muted hover:text-paper pointer-coarse:h-9 pointer-coarse:w-9 ${
            custom ? "ring-2 ring-amber ring-offset-2 ring-offset-panel" : ""
          }`}
          style={custom ? { background: value } : undefined}
          title="Another color"
        >
          {!custom && <Plus aria-hidden size={16} />}
          <input
            type="color"
            aria-label={`${label}: another color`}
            value={HEX.test(value) ? value : VIDEO_WHITE}
            onChange={(e) => onChange(e.target.value.toUpperCase())}
            className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
          />
        </label>
        <input
          aria-label={`${label}, as a hex code`}
          value={text}
          spellCheck={false}
          onChange={(e) => setText(e.target.value)}
          onBlur={() => (HEX.test(text) ? onChange(text.toUpperCase()) : setText(current))}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          className="tabular h-7 w-20 rounded-sm border border-control-edge bg-bay px-1.5 text-sm uppercase text-paper hover:border-paper/70"
        />
      </div>
    </div>
  );
}
