import { useEffect, useId, useState } from "react";
import { Plus } from "lucide-react";
import { rovingKeys } from "./Segmented";
import { VIDEO_WHITE } from "../content/colors";
import { useBrandSwatches } from "../hooks/useBrandKit";

const HEX = /^#[0-9a-f]{6}$/i;

/**
 * Pick a color from a few swatches, the system color picker, or by typing #RRGGBB.
 * Swatch colors are video content (caption and text colors), so they come from the caller; the brand kit's
 * colors (Settings) come first, set apart by a thin line.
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
  const brand = useBrandSwatches();
  const brandValues = new Set(brand.map((b) => b.value.toUpperCase()));
  const own = swatches.filter((s) => !brandValues.has(s.value.toUpperCase()));
  const all = [...brand, ...own];
  const values = all.map((s) => s.value.toUpperCase());
  const current = value.toUpperCase();
  const custom = !values.includes(current);

  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span id={id} className="text-sm font-semibold text-paper">
        {label}
      </span>
      <div className="flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-labelledby={id} className="flex flex-wrap items-center gap-2">
          {all.map((s, i) => {
            const on = s.value.toUpperCase() === current;
            return (
              <span key={s.value} className="contents">
              {i === brand.length && brand.length > 0 && <span aria-hidden className="mx-0.5 h-5 w-px bg-line" />}
              <button
                type="button"
                role="radio"
                aria-checked={on}
                aria-label={s.label}
                title={s.label}
                tabIndex={on || (custom && i === 0) ? 0 : -1}
                onClick={() => onChange(s.value)}
                onKeyDown={(e) => rovingKeys(e, values, current, onChange)}
                className={`h-7 w-7 rounded-full border border-control-edge transition-transform duration-150 hover:scale-110 pointer-coarse:h-9 pointer-coarse:w-9 ${
                  on ? "ring-2 ring-amber ring-offset-2 ring-offset-panel" : ""
                }`}
                style={{ background: s.value }}
              />
              </span>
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
