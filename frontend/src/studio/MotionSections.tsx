// Speed and time for pieces of video (speed, voices' pitch, playing backwards, holding a frame, or the settings of
// a held frame), the punch-in button, and punch-ins on the words that matter most (the loudest ones, or the AI's
// choice), shown for review before anything changes.
import { useEffect, useState } from "react";
import { Pause, ZoomIn } from "lucide-react";
import { api, toFriendly, type SettingsOut } from "../api/client";
import { Button, Segmented, Slider, Toggle } from "../ui";
import { FREEZE_MAX, itemDuration, REVERSE_MAX, SPEED_MAX, SPEED_MIN, type Doc, type VideoItem } from "./doc";
import { formatClock } from "./geometry";
import { Section, TimeField } from "./panel-parts";
import { canReverse, holdFrame, PUNCH, punchIn, punchInsAt, setHold, setKeepPitch, setReverse } from "./motion-ops";
import { newId, setSpeed, trimTo } from "./ops";
import { usePlayhead } from "./playhead";
import type { PreviewEngine } from "./preview/engine";
import type { EditorStore } from "./store";

const SPEEDS = [0.5, 1, 1.5, 2];

const over = (it: VideoItem, t: number) => t >= it.start - 1e-6 && t < it.start + itemDuration(it) - 1e-6;

export function SpeedSection({ store, items, engine, advanced, fps, durationOf }: {
  store: EditorStore; items: VideoItem[]; engine: PreviewEngine | null; advanced: boolean; fps: number; durationOf: (it: VideoItem) => number;
}) {
  const edit = store.getState().edit;
  const end = () => store.getState().endGroup();
  const t = usePlayhead(engine);
  const [hold, setHoldLen] = useState(1);
  const ids = items.map((i) => i.id);
  const one = items.length === 1 ? items[0] : null;

  if (one?.freeze) {
    return (
      <Section title="Held frame">
        <TimeField label="Frame from the video at" value={one.sourceIn} fps={fps}
          onChange={(v, group) => edit("Chose the held frame", (d) => trimTo(d, one.id, "in", v, durationOf(one)), group)} />
        <Slider label="Held for" value={Math.round(itemDuration(one) * 10) / 10} min={0.1} max={FREEZE_MAX} step={0.1} unit=" s"
          format={(v) => `${v} seconds`} onChange={(v) => edit("Changed how long a frame is held", (d) => setHold(d, one.id, v), `hold-${one.id}`)} onCommit={end} />
        <p className="text-sm text-muted">One frame of the video, standing still. It plays no sound.</p>
      </Section>
    );
  }
  const moving = items.filter((i) => !i.freeze);
  if (!moving.length) return null;
  const speed = moving[0].speed;
  const reversible = moving.every(canReverse);
  const backwards = moving.every((i) => i.reverse);
  const longest = Math.max(...moving.map((i) => i.sourceOut - i.sourceIn));
  const canHold = one && over(one, t);

  return (
    <Section title="Speed">
      <Segmented label="Speed" hideLabel value={SPEEDS.includes(speed) ? speed : 0} options={SPEEDS.map((v) => ({ value: v, label: `${v}×` }))}
        onChange={(v) => edit(`Speed ${v}×`, (d) => setSpeed(d, ids, v))} />
      {advanced && (
        <Slider label="Exact speed" value={speed} min={SPEED_MIN} max={SPEED_MAX} step={0.05} defaultValue={1} unit="×"
          onChange={(v) => edit(`Speed ${v}×`, (d) => setSpeed(d, ids, v), "speed")} onCommit={end} />
      )}
      {moving.some((i) => i.speed !== 1) && (
        <Toggle label="Keep voices at their natural pitch" checked={moving.every((i) => i.keepPitch)}
          hint={moving.every((i) => i.keepPitch) ? undefined : "Faster sounds higher and slower sounds lower, like a tape."}
          onChange={(v) => edit(v ? "Kept the natural pitch" : "Let the pitch follow the speed", (d) => setKeepPitch(d, ids, v))} />
      )}
      <Toggle label="Play backwards" checked={backwards} disabled={!reversible && !backwards}
        hint={!reversible && !backwards ? `Only for pieces up to ${REVERSE_MAX} seconds of video; ${one ? "this one is" : "the longest is"} ${formatClock(longest)}.`
          : backwards ? "Backwards pieces play no captions: the words would run the wrong way." : undefined}
        onChange={(v) => edit(v ? "Played a piece backwards" : "Played a piece forwards", (d) => setReverse(d, ids, v))} />
      {one && (
        <div className="space-y-3 rounded-md border border-line p-3">
          <Slider label="Hold for" value={hold} min={0.2} max={5} step={0.1} defaultValue={1} unit=" s" format={(v) => `${v} seconds`} onChange={setHoldLen} />
          <Button size="sm" icon={Pause} disabled={!canHold} onClick={() => {
            let made: string | null = null;
            edit("Held a frame", (d) => void (made = holdFrame(d, t, hold, newId(d, "v"), newId(d, "v") + "b")));
            if (made) store.getState().select([made]);
          }}>Hold the frame at the playhead</Button>
          {!canHold && <p className="text-sm text-muted">Move the playhead over this piece first.</p>}
        </div>
      )}
    </Section>
  );
}

export function PunchSection({ store, item, engine }: { store: EditorStore; item: VideoItem; engine: PreviewEngine | null }) {
  const edit = store.getState().edit;
  const t = usePlayhead(engine);
  const [length, setLength] = useState(PUNCH.length);
  const [amount, setAmount] = useState(PUNCH.amount);
  if (item.freeze) return null;
  const inside = over(item, t);
  return (
    <Section title="Punch in">
      <Slider label="Length" value={length} min={0.2} max={2} step={0.1} defaultValue={PUNCH.length} unit=" s" format={(v) => `${v} seconds`} onChange={setLength} />
      <Slider label="Strength" value={amount} min={5} max={40} step={1} defaultValue={PUNCH.amount} unit="%" onChange={setAmount} />
      <Button size="sm" icon={ZoomIn} disabled={!inside} onClick={() => edit("Added a punch-in", (d) => void punchIn(d, t, length, amount))}>Punch in at the playhead</Button>
      <p className="text-sm text-muted">{inside ? "A quick zoom in and back out. It shows in this piece's effects." : "Move the playhead over this piece first."}</p>
    </Section>
  );
}

type Spot = { i: number; text: string; t: number };

/** Punch-ins on the words that matter most in the whole clip: the list is shown, with boxes to untick, first. */
export function KeyWordPunches({ store, doc, clipId, wordCount }: { store: EditorStore; doc: Doc; clipId: number; wordCount: number }) {
  const edit = store.getState().edit;
  const [settings, setSettings] = useState<SettingsOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<{ spots: Spot[]; source: "ai" | "loudness"; note: string; cost: number } | null>(null);
  const [on, setOn] = useState<Set<number>>(new Set());
  const [error, setError] = useState<string | null>(null);
  useEffect(() => void api.settings().then(setSettings).catch(() => undefined), []);
  const model = settings?.ai_models.find((m) => m.key === settings.ai_model);
  const ai = !!settings && settings.picking_mode === "ai" && settings.has_api_key && !!model;
  // About 600 tokens of instructions and 6 per word in, a short list of word numbers out.
  const estimate = model ? ((600 + 6 * wordCount) * Number(model.input) + 300 * Number(model.output)) / 1e6 : 0;

  const find = async (useAi: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.emphasis(clipId, store.getState().doc as never, useAi);
      setFound({ spots: r.spots, source: r.source, note: r.note, cost: r.cost_usd });
      setOn(new Set(r.spots.map((s) => s.i)));
    } catch (e) {
      const f = toFriendly(e);
      setError(f.message ? `${f.title} ${f.message}` : f.title);
    } finally {
      setBusy(false);
    }
  };

  if (found) {
    const chosen = found.spots.filter((s) => on.has(s.i));
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted">
          {found.source === "ai" ? `Chosen by the AI${found.cost ? ` (cost $${found.cost.toFixed(4)})` : ""}.` : "The words said loudest."} {found.note}
        </p>
        {found.spots.length === 0 ? (
          <p className="text-sm">No words stand out enough for a punch-in.</p>
        ) : (
          <ul className="max-h-56 space-y-1 overflow-y-auto">
            {found.spots.map((s) => (
              <li key={s.i}>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="h-4 w-4 accent-amber-fill" checked={on.has(s.i)}
                    onChange={(e) => setOn((o) => {
                      const n = new Set(o);
                      if (e.target.checked) n.add(s.i);
                      else n.delete(s.i);
                      return n;
                    })} />
                  <span className="w-12 tabular-nums text-muted">{formatClock(s.t)}</span>
                  <span className="font-medium">{s.text}</span>
                </label>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="primary" disabled={!chosen.length} onClick={() => {
            let n = 0;
            edit(chosen.length > 1 ? "Added punch-ins on key words" : "Added a punch-in on a key word", (d) => void (n = punchInsAt(d, chosen.map((s) => s.t))));
            setFound(null);
            if (n < chosen.length) setError(`${chosen.length - n} of them were too close to another punch-in, so they were left out.`);
          }}>
            {chosen.length === 1 ? "Add 1 punch-in" : `Add ${chosen.length} punch-ins`}
          </Button>
          <Button size="sm" variant="quiet" onClick={() => setFound(null)}>Cancel</Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {ai ? (
        <>
          <Button size="sm" icon={ZoomIn} busy={busy} disabled={busy || !doc.duration} onClick={() => void find(true)}>Find key words with AI</Button>
          <p className="text-sm text-muted">
            Sends this clip's words to Anthropic. Costs {estimate < 0.01 ? "under 1 cent" : `about $${estimate.toFixed(2)}`} on your account.{" "}
            <button type="button" className="underline underline-offset-2" disabled={busy} onClick={() => void find(false)}>Use the loudest words instead</button> (free).
          </p>
        </>
      ) : (
        <>
          <Button size="sm" icon={ZoomIn} busy={busy} disabled={busy || !doc.duration} onClick={() => void find(false)}>Find the loudest words</Button>
          <p className="text-sm text-muted">Finds words said louder than the ones around them, for you to check before any punch-in is added.</p>
        </>
      )}
      {error && <p className="text-sm text-danger" role="alert">{error}</p>}
    </div>
  );
}
