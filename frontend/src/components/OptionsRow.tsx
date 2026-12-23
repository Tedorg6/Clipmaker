import { useId, useState } from "react";
import type { ClipOptions } from "../api/client";
import { CAPTION_LABELS, LENGTH_LABELS, SHAPE_LABELS } from "../format";
import { Segmented } from "./ui";

export const DEFAULT_OPTIONS: ClipOptions = { length: "auto", count: "auto", shape: "9:16", caption_style: "bold", language: "auto" };

export function optionsSummary(o: ClipOptions): string {
  const count = o.count === "auto" ? "auto number" : `${o.count} clips`;
  const length = o.length === "auto" ? "auto length" : `${o.length} clips`;
  return `${SHAPE_LABELS[o.shape ?? "9:16"]} · ${length} · ${count} · ${CAPTION_LABELS[o.caption_style ?? "bold"]} captions`;
}

/** The four choices: clip length, number of clips, shape, caption style. Closed by default. */
export default function OptionsRow({
  value,
  onChange,
  startOpen = false,
}: {
  value: ClipOptions;
  onChange: (o: ClipOptions) => void;
  startOpen?: boolean;
}) {
  const [open, setOpen] = useState(startOpen);
  const panelId = useId();
  return (
    <div className="rounded-2xl border border-line bg-surface">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between gap-3 rounded-2xl px-4 py-3 text-left"
      >
        <span>
          <span className="font-medium">Options</span>
          <span className="ml-2 text-sm text-muted">{optionsSummary(value)}</span>
        </span>
        <svg aria-hidden width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className={`shrink-0 transition-transform ${open ? "rotate-180" : ""}`}>
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>
      {open && (
        <div id={panelId} className="grid gap-5 border-t border-line px-4 py-4 sm:grid-cols-2">
          <Segmented
            label="Clip length"
            value={value.length ?? "auto"}
            options={Object.entries(LENGTH_LABELS).map(([v, l]) => ({ value: v as NonNullable<ClipOptions["length"]>, label: l }))}
            onChange={(length) => onChange({ ...value, length })}
          />
          <Segmented
            label="Number of clips"
            value={String(value.count ?? "auto")}
            options={["auto", "3", "5", "10", "15"].map((v) => ({ value: v, label: v === "auto" ? "Auto" : v }))}
            onChange={(c) => onChange({ ...value, count: c === "auto" ? "auto" : Number(c) })}
          />
          <Segmented
            label="Shape"
            value={value.shape ?? "9:16"}
            options={Object.entries(SHAPE_LABELS).map(([v, l]) => ({ value: v as NonNullable<ClipOptions["shape"]>, label: l }))}
            onChange={(shape) => onChange({ ...value, shape })}
          />
          <Segmented
            label="Caption style"
            value={value.caption_style ?? "bold"}
            options={Object.entries(CAPTION_LABELS).map(([v, l]) => ({ value: v as NonNullable<ClipOptions["caption_style"]>, label: l }))}
            onChange={(caption_style) => onChange({ ...value, caption_style })}
          />
        </div>
      )}
    </div>
  );
}
