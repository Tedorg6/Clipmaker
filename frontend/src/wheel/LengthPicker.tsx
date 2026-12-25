import { useId, type ReactNode } from "react";
import LengthWheel from "./LengthWheel";
import { RANGE_VALUES, TARGET_VALUES, lengthSentence, type ClipLength } from "./physics";

export type { ClipLength } from "./physics";
export const DEFAULT_LENGTH: ClipLength = { mode: "auto" };

const nearestOnWheel = (s: number) =>
  RANGE_VALUES.reduce((best, v) => (Math.abs((v as number) - s) < Math.abs((best as number) - s) ? v : best), RANGE_VALUES[0]) as number;

/** Switching between one length and a range keeps roughly the same lengths. */
function toRange(l: ClipLength): ClipLength {
  if (l.mode === "range") return l;
  if (l.mode === "auto") return { mode: "range", min: 20, max: 60 };
  const i = RANGE_VALUES.indexOf(l.seconds);
  return {
    mode: "range",
    min: RANGE_VALUES[Math.max(0, i - 1)] as number,
    max: RANGE_VALUES[Math.min(RANGE_VALUES.length - 1, i + 1)] as number,
  };
}
function toTarget(l: ClipLength): ClipLength {
  if (l.mode !== "range") return l;
  return { mode: "target", seconds: nearestOnWheel((l.min + l.max) / 2) };
}

/**
 * Choosing clip length: one wheel for "about this long" (with Auto at the top), or, after "Set a range",
 * two wheels for Shortest and Longest (the second never below the first). The sentence says what the
 * choice means.
 */
export default function LengthPicker({
  value,
  onChange,
  title = "Clip length",
  extra,
}: {
  value: ClipLength;
  onChange: (v: ClipLength) => void;
  title?: string;
  /** Shown under the sentence (an estimate, a button). */
  extra?: ReactNode;
}) {
  const sentenceId = useId();
  const range = value.mode === "range";
  return (
    <div role="group" aria-label={title} className="flex flex-col items-start gap-3">
      <div className="flex w-full flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <span className="text-base font-semibold">{title}</span>
        <button
          type="button"
          className="min-h-6 rounded-sm py-1 text-sm font-semibold text-muted underline underline-offset-4 hover:text-paper"
          onClick={() => onChange(range ? toTarget(value) : toRange(value))}
        >
          {range ? "Use one length" : "Set a range"}
        </button>
      </div>
      {range ? (
        <>
          <div className="flex items-end gap-2">
            <div className="flex flex-col gap-1.5">
              <span aria-hidden className="text-sm text-muted">
                Shortest
              </span>
              <LengthWheel
                label="Shortest clip"
                width="w-36"
                values={RANGE_VALUES}
                index={RANGE_VALUES.indexOf(value.min)}
                describedBy={sentenceId}
                onChange={(i) => {
                  const lo = RANGE_VALUES[i] as number;
                  onChange({ mode: "range", min: lo, max: Math.max(lo, value.max) }); // pushes the longest along
                }}
              />
            </div>
            <span aria-hidden className="pb-24 text-base text-muted">
              to
            </span>
            <div className="flex flex-col gap-1.5">
              <span aria-hidden className="text-sm text-muted">
                Longest
              </span>
              <LengthWheel
                label="Longest clip"
                width="w-36"
                values={RANGE_VALUES}
                min={RANGE_VALUES.indexOf(value.min)}
                index={RANGE_VALUES.indexOf(value.max)}
                describedBy={sentenceId}
                onChange={(i) => onChange({ mode: "range", min: value.min, max: RANGE_VALUES[i] as number })}
              />
            </div>
          </div>
          <p id={sentenceId} className="tabular text-base text-paper">
            {lengthSentence(value)}
          </p>
          {extra}
        </>
      ) : (
        <div className="flex items-center gap-5">
          <LengthWheel
            label="Clip length"
            values={TARGET_VALUES}
            index={value.mode === "auto" ? 0 : TARGET_VALUES.indexOf(value.seconds)}
            describedBy={sentenceId}
            onChange={(i) => onChange(i === 0 ? { mode: "auto" } : { mode: "target", seconds: TARGET_VALUES[i] as number })}
          />
          <div className="flex max-w-44 flex-col items-start gap-3">
            <p id={sentenceId} className="tabular text-base text-paper">
              {lengthSentence(value)}
            </p>
            {extra}
          </div>
        </div>
      )}
    </div>
  );
}
