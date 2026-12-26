// The timeline document as the editor holds it. The types come from the backend model (generated into
// api/schema.ts); the server always sends every field, so here they are all required.
import type { components } from "../api/schema";

type S = components["schemas"];

/** Every optional field present (the server fills in defaults), all the way down. */
export type Full<T> = T extends (infer U)[] ? Full<U>[] : T extends object ? { [K in keyof T]-?: Full<Exclude<T[K], undefined>> } : T;

export type Doc = Full<S["TimelineDoc"]>;
export type Track = Doc["tracks"][number];
export type VideoTrack = Extract<Track, { kind: "video" }>;
export type CaptionsTrack = Extract<Track, { kind: "captions" }>;
export type AudioTrack = Extract<Track, { kind: "audio" }>;
export type OverlayTrack = Extract<Track, { kind: "overlay" }>;
export type VideoItem = VideoTrack["items"][number];
export type AudioItem = AudioTrack["items"][number];
export type Layout = VideoItem["layout"];
export type Transition = NonNullable<VideoItem["transitionOut"]>;
export type EffectRef = NonNullable<VideoItem["effects"]>[number];
export type Look = NonNullable<VideoItem["look"]>;
export type CaptionStyleDoc = CaptionsTrack["style"];
export type OverlayItem = OverlayTrack["items"][number];
export type TextItem = Extract<OverlayItem, { type: "text" }>;
export type StickerItem = Extract<OverlayItem, { type: "sticker" }>;
export type ImageItem = Extract<OverlayItem, { type: "image" }>;
export type ShapeItem = Extract<OverlayItem, { type: "shape" }>;
export type ProgressItem = Extract<OverlayItem, { type: "progress" }>;
export type TextStyle = TextItem["style"];
export type AnimationRef = NonNullable<TextItem["animation"]["in"]>;
export type Background = Doc["canvas"]["background"];

/** A complete document is a valid document as the API describes it (this fails to compile if they drift). */
export const asApi = (d: Doc): S["TimelineDoc"] => d;

export const SPEED_MIN = 0.25;
export const SPEED_MAX = 4;
export const MIN_ITEM = 0.2; // seconds: the shortest piece a trim or split leaves
export const REVERSE_MAX = 30; // seconds of the video a piece may play backwards (backend/timeline/document.py)
export const FREEZE_MAX = 30; // seconds a frame may be held

export const SHAPES = {
  "9:16": [1080, 1920],
  "1:1": [1080, 1080],
  "4:5": [1080, 1350],
  "16:9": [1920, 1080],
} as const;
export type Shape = keyof typeof SHAPES;

export function shapeOf(doc: Doc): Shape {
  const found = (Object.keys(SHAPES) as Shape[]).find((k) => SHAPES[k][0] === doc.canvas.width && SHAPES[k][1] === doc.canvas.height);
  return found ?? "9:16";
}

/** Whether a main-track piece's words are heard: it plays the clip's own video forwards (a held frame is silent,
 * backwards speech has no words, and an imported video has no transcript). The export's word_spans agrees. */
export function speaks(it: VideoItem): boolean {
  return it.assetId === "src" && !it.freeze && !it.reverse;
}

export function mainTrack(doc: Doc): VideoTrack {
  const t = doc.tracks.find((x): x is VideoTrack => x.kind === "video" && x.main);
  if (!t) throw new Error("the document has no main video track");
  return t;
}

export function captionsTrack(doc: Doc): CaptionsTrack | undefined {
  return doc.tracks.find((x): x is CaptionsTrack => x.kind === "captions");
}

export function itemDuration(it: VideoItem): number {
  return (it.sourceOut - it.sourceIn) / it.speed;
}

export function itemEnd(it: VideoItem): number {
  return it.start + itemDuration(it);
}

/** How long a music, sound or detached-sound item plays on the timeline (a looping one: its set length). */
export function soundDuration(it: AudioItem): number {
  return it.loop && it.length ? it.length : (it.sourceOut - it.sourceIn) / it.speed;
}

export function audioTracks(doc: Doc): AudioTrack[] {
  return doc.tracks.filter((t): t is AudioTrack => t.kind === "audio");
}
