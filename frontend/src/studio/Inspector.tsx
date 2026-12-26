// The inspector: settings for what is selected. Nothing selected shows the clip's own settings (shape,
// background, length); a piece of video shows its framing, timing, speed and sound; the captions lane
// shows the caption look, emoji and saved looks; a text, sticker, shape, picture or progress bar shows its
// own settings (LayerPanel); a song or a sound shows its level, fades, loop and ducking (SoundPanel).
import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Copy, Unlink } from "lucide-react";
import type { FramingMode, RegistryEntry, WindowWord } from "../api/client";
import { CAPTION_TEXT_COLORS, VIDEO_BLACK } from "../content/colors";
import { formatClock } from "./geometry";
import { Button, ColorPicker, Segmented, Slider, Toggle } from "../ui";
import { itemDuration, mainTrack, shapeOf, SHAPES, SPEED_MAX, SPEED_MIN, type AudioItem, type Doc, type Shape, type VideoItem } from "./doc";
import { framingOf, layoutFor } from "./framing";
import { duplicateItem, newId, setLayout, setShape, setSpeed, setTransition, trimTo } from "./ops";
import { transitionToAll } from "./look-ops";
import { peek, useEditor, type EditorStore } from "./store";
import CaptionsPanel from "./CaptionsPanel";
import LayerPanel from "./LayerPanel";
import { findLayer } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import SoundPanel, { CleanVoice } from "./SoundPanel";
import type { SoundInfo } from "./sources";
import { detachAudio, FADE_MAX, findSound, setFade } from "./sound-ops";

export const FRAMINGS: { value: FramingMode; label: string; help: string }[] = [
  { value: "auto", label: "Automatic", help: "Follows the person talking, or shows the whole picture when nobody is on screen." },
  { value: "face", label: "Follow the speaker", help: "Always keeps a face in the frame." },
  { value: "center", label: "Middle", help: "Shows the middle of the picture." },
  { value: "fit", label: "Whole picture", help: "Shows everything, with the space around it filled." },
  { value: "split", label: "Two people", help: "One person above the other, for two people talking." },
  { value: "manual", label: "My choice", help: "Drag the picture on the preview to frame it." },
];

const SHAPE_LABELS: Record<Shape, string> = { "9:16": "Tall 9:16", "1:1": "Square 1:1", "4:5": "Portrait 4:5", "16:9": "Wide 16:9" };
const SPEEDS = [0.5, 1, 1.5, 2];
const BG_SWATCHES = [
  { value: VIDEO_BLACK, label: "Black" },
  ...CAPTION_TEXT_COLORS.filter((c) => c.value.toUpperCase() !== VIDEO_BLACK),
];

export function Section({ title, children, aside }: { title: string; children?: ReactNode; aside?: ReactNode }) {
  return (
    <section className="border-b border-line px-4 py-4 last:border-b-0">
      <div className={`${children ? "mb-3 " : ""}flex items-center gap-2`}>
        <h2 className="flex-1 font-display text-base font-semibold">{title}</h2>
        {aside}
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

export default function Inspector({
  store,
  sourceDuration,
  words,
  transitions,
  advanced,
  compact = false,
  registry,
  projectId,
  clipId,
  engine,
  soundInfos,
  soundName,
  hasSpeech,
}: {
  store: EditorStore;
  sourceDuration: number;
  words: WindowWord[];
  transitions: RegistryEntry[];
  advanced: boolean;
  registry: RegistryEntry[];
  projectId: number;
  clipId: number;
  engine: PreviewEngine | null;
  soundInfos: Map<string, SoundInfo>;
  soundName: (it: AudioItem) => string;
  hasSpeech: boolean;
  /** On a phone: the tool row has Split and Delete, so only Duplicate is shown here. */
  compact?: boolean;
}) {
  const doc = useEditor(store, (s) => s.doc);
  const selection = useEditor(store, (s) => s.selection);
  const items = mainTrack(doc).items.filter((i) => selection.includes(i.id));
  if (selection.includes("captions")) return <CaptionsPanel store={store} doc={doc} words={words} registry={registry} projectId={projectId} clipId={clipId} />;
  const layer = selection.length === 1 ? findLayer(doc, selection[0]) : null;
  if (layer) {
    return <LayerPanel store={store} doc={doc} item={layer.item} fonts={registry.filter((e) => e.kind === "font")} animations={registry.filter((e) => e.kind === "animation")} projectId={projectId} />;
  }
  const sound = selection.length === 1 ? findSound(doc, selection[0]) : null;
  if (sound) return <SoundPanel store={store} item={sound.item} track={sound.track} info={soundInfos.get(sound.item.assetId)} name={soundName(sound.item)} hasSpeech={hasSpeech} />;
  if (items.length) {
    return <ItemPanel store={store} doc={doc} items={items} sourceDuration={sourceDuration} transitions={transitions} advanced={advanced} compact={compact}
      engine={engine} clipId={clipId} />;
  }
  return <ClipPanel store={store} doc={doc} />;
}

// --- nothing selected: the clip ----------------------------------------------------------------------------

function ClipPanel({ store, doc }: { store: EditorStore; doc: Doc }) {
  const edit = store.getState().edit;
  const shape = shapeOf(doc);
  const bg = doc.canvas.background;
  const items = mainTrack(doc).items;
  const usesFit = items.some((i) => i.layout.mode === "fit");
  return (
    <div>
      <Section title="Clip">
        <TitleField store={store} />
        <Segmented
          label="Shape"
          value={shape}
          options={(Object.keys(SHAPES) as Shape[]).map((s) => ({ value: s, label: SHAPE_LABELS[s] }))}
          onChange={(s) => edit(`Changed the shape to ${SHAPE_LABELS[s]}`, (d) => setShape(d, s))}
        />
      </Section>
      <Section title="Background">
        <p className="text-sm text-muted">{usesFit ? "Fills the space around a whole picture." : "Shows when a piece uses Whole picture framing."}</p>
        <Segmented
          label="Fill with"
          value={bg.type === "color" ? "color" : "blur"}
          options={[
            { value: "blur", label: "Blurred video" },
            { value: "color", label: "A color" },
          ]}
          onChange={(v) => edit(v === "blur" ? "Background: blurred video" : "Background: a color", (d) => void (d.canvas.background.type = v))}
        />
        {bg.type === "color" && (
          <ColorPicker label="Background color" value={bg.color} swatches={BG_SWATCHES} onChange={(c) => edit("Changed the background color", (d) => void (d.canvas.background.color = c.toUpperCase()), "bg-color")} />
        )}
      </Section>
    </div>
  );
}

/** The clip's title. Long titles wrap onto more lines instead of being cut off. */
function TitleField({ store }: { store: EditorStore }) {
  const title = useEditor(store, (s) => s.title);
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [title]);
  return (
    <div>
      <label htmlFor="clip-title" className="mb-1.5 block text-sm font-medium text-muted">
        Title
      </label>
      <textarea
        ref={ref}
        id="clip-title"
        rows={1}
        value={title}
        maxLength={120}
        onChange={(e) => store.getState().set({ title: e.target.value.replace(/\s*\n\s*/g, " ") })}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.currentTarget.blur();
          }
        }}
        className="w-full resize-none overflow-hidden rounded-md border border-control-edge bg-bay px-2.5 py-1.5 font-medium leading-snug"
      />
    </div>
  );
}

// --- pieces of video ---------------------------------------------------------------------------------------

function ItemPanel({
  store,
  doc,
  items,
  sourceDuration,
  transitions,
  advanced,
  compact,
  engine,
  clipId,
}: {
  store: EditorStore;
  doc: Doc;
  items: VideoItem[];
  sourceDuration: number;
  transitions: RegistryEntry[];
  advanced: boolean;
  compact: boolean;
  engine: PreviewEngine | null;
  clipId: number;
}) {
  const edit = store.getState().edit;
  const all = mainTrack(doc).items;
  const ids = items.map((i) => i.id);
  const one = items.length === 1 ? items[0] : null;
  const index = one ? all.indexOf(one) : -1;
  const framing = framingOf(items[0].layout);
  const sameFraming = items.every((i) => framingOf(i.layout) === framing);
  const speed = items[0].speed;
  const fps = doc.canvas.fps;
  const title = one ? `Piece ${index + 1} of ${all.length}` : `${items.length} pieces`;
  const help = FRAMINGS.find((f) => f.value === framing)?.help;

  return (
    <div>
      {/* Split, Duplicate and Delete are on the timeline's toolbar (and the phone's tool row). */}
      <Section title={title}>
        {compact && one && (
          <Button size="sm" icon={Copy} onClick={() => edit("Duplicated a piece", (d) => {
            const id = duplicateItem(d, one.id, newId(d, "v"));
            if (id) store.getState().select([id]);
          })}>
            Duplicate
          </Button>
        )}
      </Section>

      <Section title="Framing">
        <div role="radiogroup" aria-label="Framing" className="grid grid-cols-2 gap-2">
          {FRAMINGS.map((f) => {
            const on = sameFraming && framing === f.value;
            return (
              <button
                key={f.value}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => edit(`Framing: ${f.label}`, (d) => setLayout(d, ids, layoutFor(f.value, items[0].layout.crop.x, items[0].layout.crop.y)))}
                className={`rounded-md border px-3 py-2 text-left text-sm ${on ? "border-amber bg-raised font-semibold" : "border-line hover:border-control-edge"}`}
              >
                {f.label}
              </button>
            );
          })}
        </div>
        {sameFraming && help && <p className="text-sm text-muted">{help}</p>}
      </Section>

      {one && (
        <Section title="Timing">
          <TimeField
            label="Starts in the video at"
            value={one.sourceIn}
            fps={fps}
            onChange={(t, group) => edit("Trimmed the start of a piece", (d) => trimTo(d, one.id, "in", t, sourceDuration), group)}
          />
          <TimeField
            label="Ends in the video at"
            value={one.sourceOut}
            fps={fps}
            onChange={(t, group) => edit("Trimmed the end of a piece", (d) => trimTo(d, one.id, "out", t, sourceDuration), group)}
          />
          <p className="text-sm text-muted">
            Plays for {formatClock(itemDuration(one))}, from {formatClock(one.start)} to {formatClock(one.start + itemDuration(one))} in the clip.
          </p>
        </Section>
      )}

      <Section title="Speed">
        <Segmented
          label="Speed"
          hideLabel
          value={SPEEDS.includes(speed) ? speed : 0}
          options={SPEEDS.map((v) => ({ value: v, label: `${v}×` }))}
          onChange={(v) => edit(`Speed ${v}×`, (d) => setSpeed(d, ids, v))}
        />
        {advanced && (
          <Slider label="Exact speed" value={speed} min={SPEED_MIN} max={SPEED_MAX} step={0.05} defaultValue={1} unit="×"
            onChange={(v) => edit(`Speed ${v}×`, (d) => setSpeed(d, ids, v), "speed")} onCommit={() => store.getState().endGroup()} />
        )}
        <p className="text-sm text-muted">Voices keep their natural pitch.</p>
      </Section>

      <Section title="Sound">
        <Toggle
          label="Mute this piece"
          checked={items.every((i) => i.muted)}
          onChange={(m) => edit(m ? "Muted a piece" : "Turned a piece's sound on", (d) => {
            for (const it of mainTrack(d).items) if (ids.includes(it.id)) it.muted = m;
          })}
        />
        <Slider
          label="Volume"
          value={items[0].volumeDb}
          min={-24}
          max={12}
          step={1}
          defaultValue={0}
          unit=" dB"
          format={(v) => `${v > 0 ? "plus " : v < 0 ? "minus " : ""}${Math.abs(v)} decibels`}
          onChange={(v) => edit("Changed the volume", (d) => {
            for (const it of mainTrack(d).items) if (ids.includes(it.id)) it.volumeDb = v;
          }, "volume")}
          onCommit={() => store.getState().endGroup()}
        />
        {one && !one.muted && (
          <>
            <Slider label="Fade in" value={one.fadeIn} min={0} max={Math.min(FADE_MAX, Math.floor(itemDuration(one) * 10) / 10)} step={0.1} defaultValue={0} unit=" s"
              format={(v) => (v ? `${v} seconds` : "No fade")} onChange={(v) => edit("Changed a fade-in", (d) => setFade(d, one.id, "in", v), `fin-${one.id}`)}
              onCommit={() => store.getState().endGroup()} />
            <Slider label="Fade out" value={one.fadeOut} min={0} max={Math.min(FADE_MAX, Math.floor(itemDuration(one) * 10) / 10)} step={0.1} defaultValue={0} unit=" s"
              format={(v) => (v ? `${v} seconds` : "No fade")} onChange={(v) => edit("Changed a fade-out", (d) => setFade(d, one.id, "out", v), `fout-${one.id}`)}
              onCommit={() => store.getState().endGroup()} />
          </>
        )}
        {items.some((i) => !i.muted) && (
          <div>
            <Button size="sm" icon={Unlink} onClick={() => {
              let made: string[] = [];
              edit("Detached the sound", (d) => void (made = detachAudio(d, ids)));
              if (made.length) store.getState().select(made.slice(0, 1));
            }}>Detach audio</Button>
            <p className="mt-1.5 text-sm text-muted">Puts the sound on its own track, to move it apart from the picture.</p>
          </div>
        )}
        <CleanVoice store={store} doc={doc} engine={engine} clipId={clipId} />
      </Section>

      {one && index < all.length - 1 && (
        <Section title="Into the next piece">
          <Segmented
            label="Transition"
            hideLabel
            wrap
            size="sm"
            value={one.transitionOut?.id ?? "cut"}
            options={[{ value: "cut", label: "Cut" }, ...transitions.map((t) => ({ value: t.id, label: t.name }))]}
            onChange={(v) => edit(v === "cut" ? "Removed a transition" : "Changed a transition", (d) => setTransition(d, one.id, v === "cut" ? null : { id: v, duration: one.transitionOut?.duration ?? 0.5 }))}
            onPreview={(v) => peek(store, v === null ? null : (d) => setTransition(d, one.id, v === "cut" ? null : { id: v, duration: one.transitionOut?.duration ?? 0.5 }))}
          />
          {one.transitionOut && (
            <Slider
              label="Length"
              value={one.transitionOut.duration}
              min={0.1}
              max={Math.max(0.1, Math.min(1.5, Math.floor((Math.min(itemDuration(one), itemDuration(all[index + 1])) / 2) * 10) / 10))}
              step={0.1}
              defaultValue={0.5}
              unit=" s"
              onChange={(v) => edit("Changed a transition's length", (d) => setTransition(d, one.id, { id: one.transitionOut!.id, duration: v }), "tr-len")}
              onCommit={() => store.getState().endGroup()}
            />
          )}
          {all.slice(0, -1).some((it) => (it.transitionOut?.id ?? null) !== (one.transitionOut?.id ?? null) || (one.transitionOut && it.transitionOut && it.transitionOut.duration !== one.transitionOut.duration)) && (
            <Button size="sm" variant="quiet" className="mt-3"
              onClick={() => edit(one.transitionOut ? `Used ${transitions.find((t) => t.id === one.transitionOut!.id)?.name ?? "this transition"} at every cut` : "Took the transitions off every cut",
                (d) => transitionToAll(d, one.transitionOut ? { ...one.transitionOut } : null))}>
              Apply to all cuts
            </Button>
          )}
        </Section>
      )}
    </div>
  );
}

/** A time in the video, typed as seconds (m:ss.f also works), with buttons for one frame earlier or later. */
function TimeField({ label, value, fps, onChange }: { label: string; value: number; fps: number; onChange: (t: number, group?: string) => void }) {
  const [text, setText] = useState<string | null>(null);
  const shown = text ?? formatClock(value);
  const commit = () => {
    if (text === null) return;
    const m = text.trim().match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
    if (m) onChange((m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]));
    setText(null);
  };
  const id = label.replace(/\W+/g, "-").toLowerCase();
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="flex-1 text-sm text-muted">
        {label}
      </label>
      <Button size="sm" variant="quiet" aria-label={`${label}: one frame earlier`} onClick={() => onChange(value - 1 / fps, `frame-${id}`)}>
        −
      </Button>
      <input
        id={id}
        value={shown}
        inputMode="decimal"
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
          if (e.key === "Enter") commit();
          if (e.key === "Escape") setText(null);
        }}
        className="h-8 w-24 rounded-md border border-control-edge bg-bay px-2 text-right text-sm tabular-nums"
      />
      <Button size="sm" variant="quiet" aria-label={`${label}: one frame later`} onClick={() => onChange(value + 1 / fps, `frame-${id}`)}>
        +
      </Button>
    </div>
  );
}
