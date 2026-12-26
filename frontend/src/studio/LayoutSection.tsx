// How a piece fills the frame: cropped to follow the speaker (or the middle, or where I put it), the whole picture
// over a background, two people one above the other, Facecam + gameplay (two boxes I place, the facecam on top),
// or side by side (square and wide clips). Picture in picture adds a small box of the video on top.
import { ArrowUpDown, PictureInPicture2 } from "lucide-react";
import type { MediaInfo } from "../api/client";
import { Button, Slider } from "../ui";
import BackgroundFields from "./BackgroundFields";
import { itemDuration, mainTrack, shapeOf, type Doc, type Layout, type VideoItem } from "./doc";
import { framingOf, layoutFor } from "./framing";
import { FRAMINGS, Section } from "./panel-parts";
import { defaultRegions, type Region } from "./layouts";
import { addInset, setSplit, slotAspects, swapRegions } from "./motion-ops";
import { newId, setLayout } from "./ops";
import type { PreviewEngine } from "./preview/engine";
import RegionEditor from "./RegionEditor";
import type { EditorStore } from "./store";

type Key = (typeof FRAMINGS)[number]["value"] | "facecam" | "side";

const MORE: { value: Key; label: string; help: string }[] = [
  { value: "facecam", label: "Facecam + gameplay", help: "" }, // its boxes are labelled Facecam and Game: no help needed
  { value: "side", label: "Side by side", help: "Two parts of the video next to each other: drag the boxes to choose them." },
];

export function layoutKey(l: Layout): Key {
  if (l.mode === "side") return "side";
  if (l.mode === "split" && l.regions) return "facecam";
  return framingOf(l);
}

export default function LayoutSection({ store, doc, items, media, engine, projectId }: {
  store: EditorStore;
  doc: Doc;
  items: VideoItem[];
  /** The size of the video the first selected piece plays. */
  media: MediaInfo;
  engine: PreviewEngine | null;
  projectId: number;
}) {
  const edit = store.getState().edit;
  const ids = items.map((i) => i.id);
  const first = items[0];
  const key = layoutKey(first.layout);
  const same = items.every((i) => layoutKey(i.layout) === key);
  const shape = shapeOf(doc);
  const sideOk = shape === "1:1" || shape === "16:9";
  const options = [...FRAMINGS, ...MORE].filter((f) => f.value !== "side" || sideOk || key === "side");
  const help = options.find((f) => f.value === key)?.help;
  const W = doc.canvas.width;
  const H = doc.canvas.height;
  const sw = media.width;
  const sh = media.height;
  const l = first.layout;
  const boxes = same && l.regions && (l.mode === "split" || l.mode === "side") ? l.regions : null;

  const choose = (v: Key) => {
    const label = options.find((f) => f.value === v)!.label;
    if (v === "facecam" || v === "side") {
      const split = v === "facecam" ? 0.35 : 0.5;
      const mode = v === "facecam" ? "split" : "side";
      const regions = defaultRegions(mode, sw, sh, W, H, split, v === "facecam");
      edit(`Layout: ${label}`, (d) => setLayout(d, ids, { mode, crop: first.layout.crop, regions, split }));
      return;
    }
    edit(`Layout: ${label}`, (d) => setLayout(d, ids, layoutFor(v, first.layout.crop.x, first.layout.crop.y)));
  };

  const setRegion = (i: number, r: Region) =>
    edit("Moved a layout box", (d) => {
      for (const it of mainTrack(d).items) {
        if (!ids.includes(it.id) || !it.layout.regions) continue;
        it.layout.regions[i] = r;
      }
    }, `region-${i}`);

  const pip = () => {
    const at = engine && engine.time >= first.start && engine.time < first.start + itemDuration(first) ? engine.time : first.start;
    const into = (at - first.start) * first.speed;
    const from = first.reverse ? first.sourceOut - into : first.sourceIn + into;
    const length = Math.min(first.start + itemDuration(first) - at, media.duration - from);
    // Starts as the top left corner of the video, where a webcam usually is.
    const region = defaultRegions("split", sw, sh, W, H, 0.35, true)[0];
    let made = "";
    edit("Added a picture in picture", (d) => void (made = addInset(d, newId(d, "v"), first.assetId, at, from, length, region)));
    if (made) store.getState().select([made]);
  };

  return (
    <Section title="Layout">
      <div role="radiogroup" aria-label="Layout" className="grid grid-cols-2 gap-2">
        {options.map((f) => {
          const on = same && key === f.value;
          return (
            <button key={f.value} type="button" role="radio" aria-checked={on} onClick={() => choose(f.value)}
              className={`rounded-md border px-3 py-2 text-left text-sm ${on ? "border-amber bg-raised font-semibold" : "border-line hover:border-control-edge"}`}>
              {f.label}
            </button>
          );
        })}
      </div>
      {same && help && <p className="text-sm text-muted">{help}</p>}
      {same && key === "side" && !sideOk && <p className="text-sm text-muted">Side by side is made for square and wide clips; in a tall clip each part is very narrow.</p>}

      {boxes && engine && (
        <>
          <RegionEditor
            src={engine.urlOf(first)}
            time={first.freeze ? first.sourceIn : (first.sourceIn + first.sourceOut) / 2}
            srcW={sw}
            srcH={sh}
            boxes={boxes.map((r, i) => {
              const asp = slotAspects(l.mode as "split" | "side", l.split, W, H)[i];
              return { region: r, aspect: asp, label: l.mode === "side" ? (i === 0 ? "Left" : "Right") : key === "facecam" ? (i === 0 ? "Facecam" : "Game") : i === 0 ? "Top" : "Bottom" };
            })}
            onChange={setRegion}
            onCommit={() => store.getState().endGroup()}
          />
          <Slider label={l.mode === "side" ? "Left part's width" : "Top part's height"} value={Math.round(l.split * 100)} min={25} max={75} step={1} defaultValue={key === "facecam" ? 35 : 50} unit="%"
            onChange={(v) => edit("Changed the layout's split", (d) => setSplit(d, ids, v / 100, sw, sh), "split")} onCommit={() => store.getState().endGroup()} />
          <Button size="sm" variant="quiet" icon={ArrowUpDown} onClick={() => edit("Swapped the layout's parts", (d) => swapRegions(d, ids, sw, sh))}>
            {l.mode === "side" ? "Swap left and right" : "Swap top and bottom"}
          </Button>
        </>
      )}

      {same && key === "fit" && <BackgroundFields store={store} doc={doc} projectId={projectId} />}

      {items.length === 1 && !first.freeze && (
        <div>
          <Button size="sm" icon={PictureInPicture2} onClick={pip}>Add picture in picture</Button>
          <p className="mt-1.5 text-sm text-muted">A small box of this video on top, from the playhead to the end of the piece.</p>
        </div>
      )}
    </Section>
  );
}
