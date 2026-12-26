// Position, size, turn, opacity and mirroring for anything placed on the frame: a piece of video, an inset or a
// layer. In Advanced mode each line gets a diamond that adds or takes away a key at the playhead; on a line
// with keys, a change at the playhead becomes a key there, and the keys can be stepped through and eased.
import { ChevronLeft, ChevronRight, Diamond, RotateCcw } from "lucide-react";
import { Button, IconButton, Select, Slider, Toggle } from "../ui";
import { Section } from "./panel-parts";
import { CHANNELS, EASES, EASE_LABEL, keyed, type Channel, type Ease } from "./keyframes";
import { channelAt, clearKeys, keyAtTime, keyTimes, resetPosition, setChannel, setEase, toggleKey, type Placed } from "./motion-ops";
import type { PreviewEngine } from "./preview/engine";
import { usePlayhead } from "./playhead";

type Edit = (label: string, fn: (item: Placed) => void, group?: string) => void;

const ROWS: Record<Channel, { label: string; unit: string; k: number; min: number; max: number; step: number; def: number; say: string }> = {
  x: { label: "Across", unit: "%", k: 100, min: -50, max: 150, step: 0.5, def: 50, say: "Moved" },
  y: { label: "Down", unit: "%", k: 100, min: -50, max: 150, step: 0.5, def: 50, say: "Moved" },
  scale: { label: "Size", unit: "%", k: 100, min: 5, max: 500, step: 1, def: 100, say: "Resized" },
  rotation: { label: "Turn", unit: "°", k: 1, min: -180, max: 180, step: 1, def: 0, say: "Turned" },
  opacity: { label: "Opacity", unit: "%", k: 100, min: 0, max: 100, step: 1, def: 100, say: "Changed the opacity of" },
};

export default function PlacementSection({
  item,
  what,
  edit,
  end,
  engine,
  fps,
  length,
  advanced,
  canFlip,
  note,
}: {
  item: Placed;
  /** What it is, for the undo list: "a piece", "an inset", "a layer". */
  what: string;
  edit: Edit;
  end: () => void;
  engine: PreviewEngine | null;
  fps: number;
  /** How long the item is on screen (keys go inside that time). */
  length: number;
  advanced: boolean;
  canFlip: boolean;
  /** Why it can't be mirrored, when it can't. */
  note?: string;
}) {
  const t = usePlayhead(engine);
  const inside = t >= item.start - 1e-6 && t <= item.start + length + 1e-6;
  const anyKeys = CHANNELS.some((ch) => keyed(item.keyframes, ch));
  const tr = item.transform;
  const changed = anyKeys || tr.x !== 0.5 || tr.y !== 0.5 || tr.scale !== 1 || tr.rotation !== 0 || tr.opacity !== 1 || tr.flipX || tr.flipY;
  const times = keyTimes(item);
  const prev = [...times].reverse().find((k) => k < t - 0.5 / fps);
  const next = times.find((k) => k > t + 0.5 / fps);
  const here = CHANNELS.filter((ch) => keyAtTime(item, ch, t, fps));
  const ease = here.length ? keyAtTime(item, here[0], t, fps)!.ease : null;

  return (
    <Section
      title="Position"
      aside={changed ? (
        <Button size="sm" variant="quiet" icon={RotateCcw} onClick={() => edit(`Reset the position of ${what}`, (it) => resetPosition(it))}>Reset</Button>
      ) : undefined}
    >
      {CHANNELS.map((ch) => {
        const row = ROWS[ch];
        const keys = keyed(item.keyframes, ch);
        const key = keyAtTime(item, ch, t, fps);
        const value = Math.round(channelAt(item, ch, t) * row.k * 10) / 10;
        return (
          <div key={ch} className="flex items-end gap-2">
            {advanced && (
              <IconButton
                label={key ? `Take away the ${row.label.toLowerCase()} key at the playhead` : `Add a ${row.label.toLowerCase()} key at the playhead`}
                icon={Diamond}
                size="sm"
                disabled={!inside}
                pressed={!!key}
                className={key ? "text-amber [&_svg]:fill-current" : keys ? "text-amber" : ""}
                onClick={() => edit(key ? `Took away a key of ${what}` : `Added a key to ${what}`, (it) => toggleKey(it, ch, t, fps))}
              />
            )}
            <div className="min-w-0 flex-1">
              <Slider
                label={keys ? `${row.label} (keyed)` : row.label}
                value={value}
                min={row.min}
                max={row.max}
                step={row.step}
                defaultValue={keys ? undefined : row.def}
                unit={row.unit}
                disabled={!!keys && !inside}
                onChange={(v) => edit(`${row.say} ${what}`, (it) => setChannel(it, ch, v / row.k, t, fps), `${ch}-${item.start}`)}
                onCommit={end}
              />
            </div>
          </div>
        );
      })}
      {advanced && anyKeys && (
        <div className="space-y-3 rounded-md border border-line p-3">
          <div className="flex items-center gap-2">
            <p className="flex-1 text-sm text-muted">{times.length === 1 ? "1 key" : `${times.length} keys`}</p>
            <IconButton label="Go to the key before" icon={ChevronLeft} size="sm" disabled={prev === undefined} onClick={() => prev !== undefined && engine?.seek(prev)} />
            <IconButton label="Go to the next key" icon={ChevronRight} size="sm" disabled={next === undefined} onClick={() => next !== undefined && engine?.seek(next)} />
          </div>
          {ease && (
            <label className="block">
              <span className="mb-1.5 block text-sm font-semibold">From this key to the next</span>
              <Select value={ease} onChange={(e) => edit(`Changed how ${what} moves`, (it) => here.forEach((ch) => setEase(it, ch, t, fps, e.target.value as Ease)))}>
                {EASES.map((e) => <option key={e} value={e}>{EASE_LABEL[e]}</option>)}
              </Select>
            </label>
          )}
          {!inside && <p className="text-sm text-muted">Move the playhead over it to add or change keys.</p>}
          <Button size="sm" variant="quiet" onClick={() => edit(`Took the keys off ${what}`, (it) => CHANNELS.forEach((ch) => keyed(it.keyframes, ch) && clearKeys(it, ch, t)))}>
            Remove all keys
          </Button>
        </div>
      )}
      {advanced && !anyKeys && <p className="text-sm text-muted">The diamonds add a key at the playhead, so it can move, grow or fade over time.</p>}
      {canFlip ? (
        <div className="space-y-3">
          <Toggle label="Mirror left to right" checked={tr.flipX} onChange={(v) => edit(v ? `Mirrored ${what}` : `Unmirrored ${what}`, (it) => void (it.transform.flipX = v))} />
          <Toggle label="Mirror top to bottom" checked={tr.flipY} onChange={(v) => edit(v ? `Flipped ${what}` : `Unflipped ${what}`, (it) => void (it.transform.flipY = v))} />
        </div>
      ) : note ? <p className="text-sm text-muted">{note}</p> : null}
    </Section>
  );
}
