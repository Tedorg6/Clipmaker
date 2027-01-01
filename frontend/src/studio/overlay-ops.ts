// Changes to text, stickers, pictures, shapes and progress bars (the "layers"). Pure functions on a draft
// document, like ops.ts: the store's edit() makes each one undoable.
import type { Doc, ImageItem, OverlayItem, OverlayTrack, ProgressItem, ShapeItem, StickerItem, TextItem, TextStyle } from "./doc";
import { LAYER } from "../content/colors";
import { newId, r3 } from "./ops";

export const LAYERS_TRACK = "t-layers";
export const MIN_LAYER = 0.2; // seconds

export function overlayTracks(doc: Doc): OverlayTrack[] {
  return doc.tracks.filter((t): t is OverlayTrack => t.kind === "overlay");
}

export function allLayers(doc: Doc): OverlayItem[] {
  return overlayTracks(doc).flatMap((t) => t.items);
}

export function findLayer(doc: Doc, id: string): { track: OverlayTrack; item: OverlayItem; index: number } | null {
  for (const track of overlayTracks(doc)) {
    const index = track.items.findIndex((i) => i.id === id);
    if (index >= 0) return { track, item: track.items[index], index };
  }
  return null;
}

export function isLayer(doc: Doc, id: string): boolean {
  return findLayer(doc, id) !== null;
}

/** The track new layers go on (made the first time, above the video). */
export function layersTrack(doc: Doc): OverlayTrack {
  const found = overlayTracks(doc).find((t) => !t.locked) ?? overlayTracks(doc)[0];
  if (found) return found;
  const track = { id: LAYERS_TRACK, kind: "overlay", name: "Layers", hidden: false, locked: false, items: [] } as unknown as OverlayTrack;
  const at = doc.tracks.findIndex((t) => t.kind === "captions");
  doc.tracks.splice(at >= 0 ? at : doc.tracks.length, 0, track);
  return track;
}

const transform = (x = 0.5, y = 0.5) => ({ x, y, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false });
const anim = (inId: string | null, outId: string | null = null, loopId: string | null = null, d = 0.4) => ({
  in: inId ? { id: inId, duration: inId === "typewriter" ? 1 : d } : null,
  out: outId ? { id: outId, duration: d } : null,
  loop: loopId ? { id: loopId, duration: 0.8 } : null,
});

export const STYLE_DEFAULT: TextStyle = {
  font: "anton", size: 96, fill: LAYER.white, fill2: null, stroke: { color: LAYER.black, width: 0 }, shadow: null, box: null,
  letterSpacing: 0, lineHeight: 1.1, align: "center", width: 0.84, uppercase: false,
} as TextStyle;

export type TextPreset = { id: string; label: string; help: string; make: (start: number, clipEnd: number) => Omit<TextItem, "id"> };

const text = (start: number, duration: number, body: string, style: Partial<TextStyle>, x: number, y: number, animation = anim("pop", "fade-out")): Omit<TextItem, "id"> =>
  ({ type: "text", start: r3(start), duration: r3(duration), text: body, style: { ...STYLE_DEFAULT, ...style }, transform: transform(x, y), keyframes: {}, animation }) as unknown as Omit<TextItem, "id">;

/** The text presets: each one a starting point, every part of it changeable after. */
export const TEXT_PRESETS: TextPreset[] = [
  { id: "title", label: "Title", help: "Big and bold, in the middle.", make: (s, e) => text(s, Math.min(3, e - s), "Your title", { font: "anton", size: 130, stroke: { color: LAYER.black, width: 6 }, uppercase: true }, 0.5, 0.42) },
  { id: "subtitle", label: "Subtitle", help: "A smaller line to go with a title.", make: (s, e) => text(s, Math.min(3, e - s), "A line that explains it", { font: "inter", size: 64, stroke: { color: LAYER.black, width: 4 } }, 0.5, 0.52, anim("fade", "fade-out")) },
  { id: "label", label: "Label", help: "A short tag on a colored box.", make: (s, e) => text(s, Math.min(3, e - s), "NEW", { font: "archivo-black", size: 56, box: { color: LAYER.yellow, opacity: 1, padding: 18, radius: 10, tail: false }, fill: LAYER.ink, uppercase: true }, 0.5, 0.2, anim("pop", "pop-out")) },
  { id: "callout", label: "Callout bubble", help: "A speech bubble that points down.", make: (s, e) => text(s, Math.min(3, e - s), "Wait for it…", { font: "bricolage", size: 68, box: { color: LAYER.white, opacity: 1, padding: 26, radius: 28, tail: true }, fill: LAYER.ink }, 0.5, 0.3, anim("pop", "pop-out")) },
  { id: "lower-third", label: "Lower third", help: "A name and a line, low and to the left.", make: (s, e) => text(s, Math.min(4, e - s), "Your name\nWhat you do", { font: "inter", size: 52, box: { color: LAYER.ink, opacity: 0.8, padding: 22, radius: 12, tail: false }, align: "left", width: 0.6, lineHeight: 1.25 }, 0.36, 0.72, anim("slide-right", "slide-left-out")) },
  { id: "hook", label: "Hook", help: "Big words at the top for the first 3 seconds.", make: (_s, e) => text(0, Math.min(3, e), "Your hook here", { font: "anton", size: 110, stroke: { color: LAYER.black, width: 7 }, uppercase: true, width: 0.9 }, 0.5, 0.17, anim("pop", "fade-out")) },
  { id: "quote", label: "Quote", help: "Words someone said, in a serif.", make: (s, e) => text(s, Math.min(4, e - s), "“Say what you mean.”", { font: "dm-serif", size: 80, shadow: { color: LAYER.black, opacity: 0.6, x: 0, y: 6 } }, 0.5, 0.45, anim("fade", "fade-out")) },
];

export function addLayer(doc: Doc, item: Omit<OverlayItem, "id">, prefix = "x"): string {
  const id = newId(doc, prefix);
  const track = layersTrack(doc);
  const it = { ...item, id } as OverlayItem;
  it.start = r3(Math.max(0, Math.min(it.start, doc.duration - MIN_LAYER)));
  it.duration = r3(Math.max(MIN_LAYER, Math.min(it.duration, doc.duration - it.start)));
  track.items.push(it);
  return id;
}

/** The first time a layer is fully in view: after its way in (its animation in, or a shape drawing itself on).
 * Never later than near its end, so a short layer still has a time when it shows. */
export function shownFrom(item: OverlayItem): number {
  const into = Math.max(item.animation?.in?.duration ?? 0, (item as { drawOn?: number }).drawOn ?? 0);
  return r3(item.start + Math.max(0, Math.min(into, item.duration - MIN_LAYER / 2)));
}

export function addText(doc: Doc, preset: TextPreset, at: number, words?: string): string {
  const item = preset.make(at, doc.duration);
  if (words?.trim()) (item as { text: string }).text = words.trim().slice(0, 120);
  return addLayer(doc, item, "x");
}

/** The clip's hook, if it has one: big words at the top at the very start (the Hook preset, or one ClipMaker put on
 * a new clip). Choosing another idea changes its words and keeps how it looks. */
export function findHook(doc: Doc): TextItem | undefined {
  for (const t of doc.tracks) {
    if (t.kind !== "overlay") continue;
    for (const it of t.items) {
      if (it.type === "text" && it.start <= 0.05 && it.transform.y >= 0.1 && it.transform.y <= 0.25) return it as TextItem;
    }
  }
  return undefined;
}

/** Puts a hook on the clip with these words: the hook it has gets them, or a new one is added. Returns its id. */
export function setHook(doc: Doc, preset: TextPreset, words: string): string {
  const found = findHook(doc);
  if (!found) return addText(doc, preset, 0, words);
  found.text = words.trim().slice(0, 120);
  return found.id;
}

/** The words a new hook starts with: the clip's name, which comes from its own strongest line (or the AI's title
 * for it), never a promise the clip doesn't keep. A clip without one gets a placeholder to write over. */
export function hookWords(preset: TextPreset, clipTitle: string): string | undefined {
  return preset.id === "hook" && clipTitle.trim() && clipTitle.trim() !== "A good moment" ? clipTitle : undefined;
}

/** The callout stickers (generic buttons drawn for ClipMaker), by their character: placed like emoji. */
export const CALLOUTS: { char: string; name: string }[] = [
  { char: "\uE001", name: "Follow" },
  { char: "\uE002", name: "Like" },
  { char: "\uE003", name: "Comment" },
];
export const CALLOUT_SIZE = 300;

export function addSticker(doc: Doc, emoji: string, at: number, size = 240): string {
  const duration = Math.min(3, doc.duration - at);
  // A second sticker added at the same time goes below the first, not under it, and so on down the side.
  const taken = new Set(
    doc.tracks.flatMap((t) => (t.kind === "overlay" ? t.items : []))
      .filter((it) => it.type === "sticker" && it.start < at + duration && it.start + it.duration > at)
      .map((it) => Math.round(it.transform.y * 100)),
  );
  let y = 30;
  while (taken.has(y) && y < 70) y += 16;
  const item = { type: "sticker", start: at, duration, emoji, size, transform: transform(0.74, y / 100), keyframes: {}, animation: anim("pop", "pop-out", null, 0.3) } as unknown as Omit<StickerItem, "id">;
  return addLayer(doc, item, "e");
}

export const SHAPES: { id: ShapeItem["shape"]; label: string; w: number; h: number }[] = [
  { id: "arrow", label: "Arrow", w: 360, h: 120 },
  { id: "circle", label: "Circle", w: 320, h: 320 },
  { id: "rect", label: "Rectangle", w: 420, h: 260 },
  { id: "underline", label: "Underline", w: 420, h: 40 },
  { id: "highlight", label: "Highlighter", w: 420, h: 64 },
  { id: "check", label: "Check", w: 200, h: 160 },
  { id: "cross", label: "Cross", w: 180, h: 180 },
];

export function addShape(doc: Doc, shape: ShapeItem["shape"], at: number): string {
  const s = SHAPES.find((x) => x.id === shape) ?? SHAPES[0];
  const item = {
    type: "shape", shape, start: at, duration: Math.min(3, doc.duration - at), width: s.w, height: s.h,
    color: shape === "highlight" ? LAYER.yellow : shape === "check" ? LAYER.green : shape === "cross" ? LAYER.red : LAYER.yellow,
    thickness: 12, drawOn: 0.5, transform: transform(0.5, 0.5), keyframes: {}, animation: anim(null, "fade-out", null, 0.3),
  } as unknown as Omit<ShapeItem, "id">;
  return addLayer(doc, item, "s");
}

export function addProgress(doc: Doc): string {
  const item = { type: "progress", start: 0, duration: doc.duration, position: "bottom", color: LAYER.yellow, thickness: 12, trackColor: LAYER.white, trackOpacity: 0.25, transform: transform(), keyframes: {}, animation: anim(null) } as unknown as Omit<ProgressItem, "id">;
  return addLayer(doc, item, "p");
}

/** A picture from the project's imported files: its asset entry, then the layer. */
export function addImage(doc: Doc, libraryId: number, name: string, at: number): string {
  let key = Object.keys(doc.assets).find((k) => doc.assets[k].kind === "image" && doc.assets[k].libraryId === libraryId);
  if (!key) {
    key = `img-${libraryId}`;
    doc.assets[key] = { kind: "image", source: "library", libraryId, name };
  }
  const item = { type: "image", assetId: key, start: at, duration: Math.min(4, doc.duration - at), width: 432, transform: transform(0.5, 0.35), keyframes: {}, animation: anim("fade", "fade-out", null, 0.3) } as unknown as Omit<ImageItem, "id">;
  return addLayer(doc, item, "i");
}

/** An imported font as a document asset (its key is what text styles name). */
export function fontAsset(doc: Doc, libraryId: number, family: string): string {
  let key = Object.keys(doc.assets).find((k) => doc.assets[k].kind === "font" && doc.assets[k].libraryId === libraryId);
  if (!key) {
    key = `font-${libraryId}`;
    doc.assets[key] = { kind: "font", source: "library", libraryId, name: family };
  }
  return key;
}

export function updateLayer<T extends OverlayItem>(doc: Doc, id: string, recipe: (it: T) => void): void {
  const f = findLayer(doc, id);
  if (f) recipe(f.item as T);
}

export function removeLayers(doc: Doc, ids: string[]): number {
  let n = 0;
  for (const track of overlayTracks(doc)) {
    const before = track.items.length;
    track.items = track.items.filter((i) => !ids.includes(i.id));
    n += before - track.items.length;
  }
  return n;
}

export function duplicateLayer(doc: Doc, id: string): string | null {
  const f = findLayer(doc, id);
  if (!f) return null;
  const copy = JSON.parse(JSON.stringify(f.item)) as OverlayItem;
  copy.id = newId(doc, f.item.id.replace(/\d+$/, "") || "x");
  copy.transform.x = Math.min(1, copy.transform.x + 0.03);
  copy.transform.y = Math.min(1, copy.transform.y + 0.03);
  f.track.items.splice(f.index + 1, 0, copy);
  return copy.id;
}

/** Up (towards the top of the picture) or down one place among the layers of its track. */
export function reorderLayer(doc: Doc, id: string, dir: 1 | -1): void {
  const f = findLayer(doc, id);
  if (!f) return;
  const to = f.index + dir;
  if (to < 0 || to >= f.track.items.length) return;
  f.track.items.splice(f.index, 1);
  f.track.items.splice(to, 0, f.item);
}

/** Move a layer in time, keeping its length and keeping it inside the clip. */
export function moveLayerTo(doc: Doc, id: string, start: number): void {
  updateLayer(doc, id, (it) => {
    it.start = r3(Math.max(0, Math.min(start, doc.duration - it.duration)));
  });
}

/** Trim a layer's start or end to a timeline time. */
export function trimLayer(doc: Doc, id: string, edge: "in" | "out", t: number): void {
  updateLayer(doc, id, (it) => {
    const end = it.start + it.duration;
    if (edge === "in") {
      const s = Math.max(0, Math.min(t, end - MIN_LAYER));
      it.start = r3(s);
      it.duration = r3(end - s);
    } else {
      it.duration = r3(Math.max(MIN_LAYER, Math.min(t, doc.duration) - it.start));
    }
  });
}

/** Rows that keep overlapping layers apart in a lane: each item gets the first row it fits in. */
export function packRows(items: OverlayItem[]): Map<string, number> {
  const ends: number[] = [];
  const rows = new Map<string, number>();
  for (const it of [...items].sort((a, b) => a.start - b.start)) {
    let r = ends.findIndex((e) => e <= it.start + 1e-6);
    if (r < 0) {
      r = ends.length;
      ends.push(0);
    }
    ends[r] = it.start + it.duration;
    rows.set(it.id, r);
  }
  return rows;
}

export function layerLabel(it: OverlayItem): string {
  if (it.type === "text") return it.text.split("\n")[0] || "Text";
  if (it.type === "sticker") return CALLOUTS.find((c) => c.char === it.emoji)?.name ?? it.emoji;
  if (it.type === "shape") return SHAPES.find((s) => s.id === it.shape)?.label ?? "Shape";
  if (it.type === "progress") return "Progress bar";
  return "Picture";
}
