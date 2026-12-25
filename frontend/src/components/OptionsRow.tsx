import { ChevronDown } from "lucide-react";
import type { ClipOptions } from "../api/client";
import { CAPTION_LABELS, SHAPE_LABELS } from "../format";
import { lengthSentence, valueParts, type ClipLength } from "../wheel/physics";
import { Menu, type MenuItem } from "../ui";

export const DEFAULT_OPTIONS: ClipOptions = { length: "auto", count: "auto", shape: "9:16", caption_style: "bold", language: "auto" };

const COUNTS = ["auto", "3", "5", "10", "15"];

/** One choice in the row: its name and its current value are always visible; a menu changes it. */
function Choice({ name, value, items }: { name: string; value: string; items: MenuItem[] }) {
  return (
    <Menu
      label={name}
      items={items}
      trigger={(p) => (
        <button
          {...p}
          type="button"
          className="inline-flex h-10 items-center gap-2 rounded-md border border-line bg-panel pl-3 pr-2.5 text-sm transition-colors duration-150 hover:border-control-edge hover:bg-raised aria-expanded:border-control-edge aria-expanded:bg-raised pointer-coarse:h-11"
        >
          <span className="text-muted">{name}</span>{" "}
          <span className="font-semibold text-paper">{value}</span>
          <ChevronDown aria-hidden size={16} className="text-muted" />
        </button>
      )}
    />
  );
}

// A few common lengths for the compact menu (the wheel on the start page has them all).
const LENGTH_PRESETS: ClipLength[] = [{ mode: "auto" }, ...[15, 30, 45, 60, 90].map((seconds) => ({ mode: "target" as const, seconds }))];
const OLD_LENGTHS: Record<string, ClipLength> = {
  auto: { mode: "auto" },
  short: { mode: "range", min: 15, max: 30 },
  medium: { mode: "range", min: 30, max: 60 },
  long: { mode: "range", min: 60, max: 90 },
};

/** The length choice of some options; older settings only have auto, short, medium or long. */
export function clipLengthOf(o: ClipOptions): ClipLength {
  return (o.clip_length as ClipLength | null | undefined) ?? OLD_LENGTHS[o.length ?? "auto"] ?? { mode: "auto" };
}

function sameLength(a: ClipLength, b: ClipLength): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** "Auto", "About 30 s", "20–45 s". */
export function lengthShort(l: ClipLength): string {
  const f = (s: number) => {
    const p = valueParts(s);
    return `${p.number} ${p.unit}`;
  };
  if (l.mode === "auto") return "Auto";
  if (l.mode === "target") return `About ${f(l.seconds)}`;
  if (l.min === l.max) return `About ${f(l.min)}`;
  return l.max < 120 ? `${l.min}–${l.max} sec` : `${f(l.min)} to ${f(l.max)}`;
}

/** The choices for new clips, as a compact row: shape, number of clips, captions (and length). */
export default function OptionsRow({
  value,
  onChange,
  showLength = true,
}: {
  value: ClipOptions;
  onChange: (o: ClipOptions) => void;
  showLength?: boolean;
}) {
  const shape = value.shape ?? "9:16";
  const count = String(value.count ?? "auto");
  const captions = value.caption_style ?? "bold";
  const length = clipLengthOf(value);
  return (
    <div role="group" aria-label="Clip options" className="flex flex-wrap gap-2">
      <Choice
        name="Shape"
        value={SHAPE_LABELS[shape].replace(/ \((.+)\)$/, " $1")}
        items={Object.entries(SHAPE_LABELS).map(([v, l]) => ({
          label: l,
          checked: v === shape,
          onSelect: () => onChange({ ...value, shape: v as NonNullable<ClipOptions["shape"]> }),
        }))}
      />
      <Choice
        name="Clips"
        value={count === "auto" ? "Auto" : count}
        items={COUNTS.map((v) => ({
          label: v === "auto" ? "Auto (as many good ones as there are)" : `${v} clips`,
          checked: v === count,
          onSelect: () => onChange({ ...value, count: v === "auto" ? "auto" : Number(v) }),
        }))}
      />
      <Choice
        name="Captions"
        value={CAPTION_LABELS[captions]}
        items={Object.entries(CAPTION_LABELS).map(([v, l]) => ({
          label: l,
          checked: v === captions,
          onSelect: () => onChange({ ...value, caption_style: v as NonNullable<ClipOptions["caption_style"]> }),
        }))}
      />
      {showLength && (
        <Choice
          name="Length"
          value={lengthShort(length)}
          items={[...LENGTH_PRESETS, ...(LENGTH_PRESETS.some((p) => sameLength(p, length)) ? [] : [length])].map((l) => ({
            label: lengthSentence(l).replace(/^Clips /, "").replace(/^\w/, (c) => c.toUpperCase()),
            checked: sameLength(l, length),
            onSelect: () => onChange({ ...value, clip_length: l }),
          }))}
        />
      )}
    </div>
  );
}
