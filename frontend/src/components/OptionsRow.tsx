import { ChevronDown } from "lucide-react";
import type { ClipOptions } from "../api/client";
import { CAPTION_LABELS, LENGTH_LABELS, SHAPE_LABELS } from "../format";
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
  const length = value.length ?? "auto";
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
          value={LENGTH_LABELS[length].replace(/ \(.+\)$/, "")}
          items={Object.entries(LENGTH_LABELS).map(([v, l]) => ({
            label: l,
            checked: v === length,
            onSelect: () => onChange({ ...value, length: v as NonNullable<ClipOptions["length"]> }),
          }))}
        />
      )}
    </div>
  );
}
