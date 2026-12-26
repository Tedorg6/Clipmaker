// The inspector: settings for what is selected. Nothing selected shows the clip's own settings (shape,
// background, punch-ins on key words); a piece of video shows its layout, position, timing, speed, punch-in and
// sound; an inset its box and the part of the video it shows (InsetPanel); the captions lane shows the caption
// look, emoji and saved looks; a text, sticker, shape, picture or progress bar shows its own settings
// (LayerPanel); a song or a sound shows its level, fades, loop and ducking (SoundPanel).
import { useLayoutEffect, useRef } from "react";
import { Copy, Unlink } from "lucide-react";
import type { AssetOut, MediaInfo, RegistryEntry, WindowWord } from "../api/client";
import { formatClock } from "./geometry";
import { Button, Segmented, Slider, Toggle } from "../ui";
import { itemDuration, mainTrack, shapeOf, SHAPES, type AudioItem, type Doc, type Shape, type VideoItem } from "./doc";
import { mediaOf } from "./framing";
import { duplicateItem, newId, setShape, setTransition, trimTo } from "./ops";
import BackgroundFields from "./BackgroundFields";
import InsetPanel from "./InsetPanel";
import LayoutSection from "./LayoutSection";
import { findVideo } from "./motion-ops";
import { KeyWordPunches, PunchSection, SpeedSection } from "./MotionSections";
import { Section, TimeField } from "./panel-parts";
import PlacementSection from "./PlacementSection";
import { transitionToAll } from "./look-ops";
import { peek, useEditor, type EditorStore } from "./store";
import CaptionsPanel from "./CaptionsPanel";
import LayerPanel from "./LayerPanel";
import { findLayer } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import SoundPanel, { CleanVoice } from "./SoundPanel";
import type { SoundInfo } from "./sources";
import { detachAudio, FADE_MAX, findSound, setFade } from "./sound-ops";

const SHAPE_LABELS: Record<Shape, string> = { "9:16": "Tall 9:16", "1:1": "Square 1:1", "4:5": "Portrait 4:5", "16:9": "Wide 16:9" };

export default function Inspector({
  store,
  durationOf,
  media,
  videos,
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
  /** How long the video a piece plays is. */
  durationOf: (it: VideoItem) => number;
  /** The project's video, and the videos imported into the project (for the size of the one a piece plays). */
  media: MediaInfo;
  videos: AssetOut[];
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
    return <LayerPanel store={store} doc={doc} item={layer.item} fonts={registry.filter((e) => e.kind === "font")} animations={registry.filter((e) => e.kind === "animation")} projectId={projectId}
      engine={engine} advanced={advanced} />;
  }
  const sound = selection.length === 1 ? findSound(doc, selection[0]) : null;
  if (sound) return <SoundPanel store={store} item={sound.item} track={sound.track} info={soundInfos.get(sound.item.assetId)} name={soundName(sound.item)} hasSpeech={hasSpeech} />;
  const inset = selection.length === 1 ? findVideo(doc, selection[0]) : null;
  if (inset && !inset.track.main) {
    return <InsetPanel store={store} doc={doc} item={inset.item} media={mediaOf(doc, inset.item, media, videos)} engine={engine} advanced={advanced} durationOf={durationOf} />;
  }
  if (items.length) {
    return <ItemPanel store={store} doc={doc} items={items} durationOf={durationOf} media={mediaOf(doc, items[0], media, videos)} transitions={transitions} advanced={advanced}
      compact={compact} engine={engine} clipId={clipId} projectId={projectId} />;
  }
  return <ClipPanel store={store} doc={doc} projectId={projectId} clipId={clipId} wordCount={words.length} hasSpeech={hasSpeech} />;
}

// --- nothing selected: the clip ----------------------------------------------------------------------------

function ClipPanel({ store, doc, projectId, clipId, wordCount, hasSpeech }: { store: EditorStore; doc: Doc; projectId: number; clipId: number; wordCount: number; hasSpeech: boolean }) {
  const edit = store.getState().edit;
  const shape = shapeOf(doc);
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
        <p className="text-sm text-muted">{usesFit ? "Fills the space around a whole picture." : "Shows when a piece uses the Whole picture layout."}</p>
        <BackgroundFields store={store} doc={doc} projectId={projectId} />
      </Section>
      {hasSpeech && (
        <Section title="Punch-ins on key words">
          <KeyWordPunches store={store} doc={doc} clipId={clipId} wordCount={wordCount} />
        </Section>
      )}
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
  durationOf,
  media,
  transitions,
  advanced,
  compact,
  engine,
  clipId,
  projectId,
}: {
  store: EditorStore;
  doc: Doc;
  items: VideoItem[];
  durationOf: (it: VideoItem) => number;
  media: MediaInfo;
  transitions: RegistryEntry[];
  advanced: boolean;
  compact: boolean;
  engine: PreviewEngine | null;
  clipId: number;
  projectId: number;
}) {
  const edit = store.getState().edit;
  const all = mainTrack(doc).items;
  const ids = items.map((i) => i.id);
  const one = items.length === 1 ? items[0] : null;
  const index = one ? all.indexOf(one) : -1;
  const fps = doc.canvas.fps;
  const title = one ? `Piece ${index + 1} of ${all.length}` : `${items.length} pieces`;
  const end = () => store.getState().endGroup();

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

      <LayoutSection store={store} doc={doc} items={items} media={media} engine={engine} projectId={projectId} />

      {one && (
        <PlacementSection item={one} what="a piece" end={end} engine={engine} fps={fps} length={itemDuration(one)} advanced={advanced} canFlip
          edit={(label, fn, group) => edit(label, (d) => {
            const it = mainTrack(d).items.find((x) => x.id === one.id);
            if (it) fn(it);
          }, group)} />
      )}

      {one && !one.freeze && (
        <Section title="Timing">
          <TimeField
            label="Starts in the video at"
            value={one.sourceIn}
            fps={fps}
            onChange={(t, group) => edit("Trimmed the start of a piece", (d) => trimTo(d, one.id, "in", t, durationOf(one)), group)}
          />
          <TimeField
            label="Ends in the video at"
            value={one.sourceOut}
            fps={fps}
            onChange={(t, group) => edit("Trimmed the end of a piece", (d) => trimTo(d, one.id, "out", t, durationOf(one)), group)}
          />
          <p className="text-sm text-muted">
            Plays for {formatClock(itemDuration(one))}, from {formatClock(one.start)} to {formatClock(one.start + itemDuration(one))} in the clip.
          </p>
        </Section>
      )}

      <SpeedSection store={store} items={items} engine={engine} advanced={advanced} fps={fps} durationOf={durationOf} />
      {one && <PunchSection store={store} item={one} engine={engine} />}

      {!items.every((i) => i.freeze) && (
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
      )}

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
