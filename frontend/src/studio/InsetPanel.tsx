// The settings of an inset (picture in picture): its box (size, rounded corners, border, shadow), the part of the
// video it shows, when it plays, its sound and where it sits. Drag it on the preview to move it.
import { Crop, Trash2 } from "lucide-react";
import { VIDEO_WHITE, CAPTION_TEXT_COLORS } from "../content/colors";
import type { MediaInfo } from "../api/client";
import { Button, ColorPicker, Slider, Toggle } from "../ui";
import { itemDuration, type Doc, type VideoItem } from "./doc";
import { formatClock } from "./geometry";
import { Section, TimeField } from "./panel-parts";
import { findVideo, removeInsets } from "./motion-ops";
import PlacementSection from "./PlacementSection";
import type { PreviewEngine } from "./preview/engine";
import RegionEditor from "./RegionEditor";
import type { EditorStore } from "./store";

type Pip = NonNullable<VideoItem["pip"]>;
const PIP: Pip = { region: null, width: 0.38, radius: 28, borderWidth: 0, borderColor: VIDEO_WHITE, shadow: true };

export default function InsetPanel({ store, doc, item, media, engine, advanced, durationOf }: {
  store: EditorStore; doc: Doc; item: VideoItem; media: MediaInfo; engine: PreviewEngine | null; advanced: boolean; durationOf: (it: VideoItem) => number;
}) {
  const edit = store.getState().edit;
  const end = () => store.getState().endGroup();
  const pip = item.pip ?? PIP;
  const fps = doc.canvas.fps;
  const len = itemDuration(item);
  const set = (label: string, fn: (it: VideoItem) => void, group?: string) =>
    edit(label, (d) => {
      const f = findVideo(d, item.id);
      if (f && !f.track.main) fn(f.item);
    }, group);
  const box = (label: string, fn: (p: Pip) => void, group?: string) => set(label, (it) => fn((it.pip ??= { ...PIP })), group);
  const name = item.assetId === "src" ? "this video" : doc.assets[item.assetId]?.name ?? "an imported video";

  return (
    <div>
      <Section title="Picture in picture" aside={
        <Button size="sm" variant="quiet" icon={Trash2} onClick={() => {
          edit("Deleted an inset", (d) => removeInsets(d, [item.id]));
          store.getState().select([]);
        }}>Delete</Button>
      }>
        <p className="text-sm text-muted">Shows {name} in a box on top. Drag it on the preview to move it.</p>
      </Section>

      <Section title="Box">
        <Slider label="Width" value={Math.round(pip.width * 100)} min={5} max={100} step={1} defaultValue={38} unit="%"
          format={(v) => `${v} percent of the frame`} onChange={(v) => box("Resized an inset", (p) => void (p.width = v / 100), "pip-w")} onCommit={end} />
        <Slider label="Rounded corners" value={Math.round(pip.radius)} min={0} max={200} step={1} defaultValue={28} unit=" px"
          onChange={(v) => box("Rounded an inset's corners", (p) => void (p.radius = v), "pip-r")} onCommit={end} />
        <Slider label="Border" value={pip.borderWidth} min={0} max={40} step={1} defaultValue={0} unit=" px"
          onChange={(v) => box("Changed an inset's border", (p) => void (p.borderWidth = v), "pip-b")} onCommit={end} />
        {pip.borderWidth > 0 && (
          <ColorPicker label="Border color" value={pip.borderColor} swatches={CAPTION_TEXT_COLORS}
            onChange={(c) => box("Changed an inset's border color", (p) => void (p.borderColor = c.toUpperCase()), "pip-bc")} />
        )}
        <Toggle label="Shadow" checked={pip.shadow} onChange={(v) => box(v ? "Gave an inset a shadow" : "Took an inset's shadow away", (p) => void (p.shadow = v))} />
      </Section>

      <Section title="Part of the video" aside={pip.region ? (
        <Button size="sm" variant="quiet" onClick={() => box("Showed all of an inset's video", (p) => void (p.region = null))}>Show all</Button>
      ) : undefined}>
        {pip.region && engine ? (
          <RegionEditor src={engine.urlOf(item)} time={item.sourceIn + Math.min(len, 1) / 2} srcW={media.width} srcH={media.height}
            boxes={[{ region: pip.region, label: "Shown", aspect: null }]}
            onChange={(_, r) => box("Chose the part of an inset's video", (p) => void (p.region = r), "pip-region")} onCommit={end} />
        ) : (
          <Button size="sm" icon={Crop} onClick={() => box("Chose the part of an inset's video", (p) => void (p.region = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 }))}>Show only a part</Button>
        )}
      </Section>

      <Section title="Timing">
        <TimeField label="Starts in the video at" value={item.sourceIn} fps={fps}
          onChange={(t, group) => set("Changed where an inset starts in its video", (it) => {
            const from = Math.max(0, Math.min(t, durationOf(it) - 0.1));
            const keep = it.sourceOut - it.sourceIn;
            it.sourceIn = Math.round(from * 1000) / 1000;
            it.sourceOut = Math.round(Math.min(durationOf(it), from + keep) * 1000) / 1000;
          }, group)} />
        <p className="text-sm text-muted">Shows from {formatClock(item.start)} to {formatClock(item.start + len)} in the clip. Drag it on the timeline to move or trim it.</p>
      </Section>

      <Section title="Sound">
        <Toggle label="Mute this inset" checked={item.muted} hint={item.assetId === "src" && item.muted ? "It's the same video as the main picture, so its sound starts off." : undefined}
          onChange={(m) => set(m ? "Muted an inset" : "Turned an inset's sound on", (it) => void (it.muted = m))} />
        {!item.muted && (
          <Slider label="Volume" value={item.volumeDb} min={-24} max={12} step={1} defaultValue={0} unit=" dB"
            format={(v) => `${v > 0 ? "plus " : v < 0 ? "minus " : ""}${Math.abs(v)} decibels`}
            onChange={(v) => set("Changed an inset's volume", (it) => void (it.volumeDb = v), "pip-vol")} onCommit={end} />
        )}
      </Section>

      <PlacementSection item={item} what="an inset" edit={(label, fn, group) => set(label, fn, group)} end={end} engine={engine} fps={fps} length={len}
        advanced={advanced} canFlip />
    </div>
  );
}
