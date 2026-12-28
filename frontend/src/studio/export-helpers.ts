// Small pure helpers for exporting and templates (kept apart from the components so they can be tested alone).
import type { ExportPreset, TemplatePart } from "../api/client";
import { audioTracks, captionsTrack, type Doc, type OverlayTrack } from "./doc";

export const PRESETS: { value: ExportPreset; label: string; size: [number, number] }[] = [
  { value: "vertical", label: "TikTok, Reels and Shorts", size: [1080, 1920] },
  { value: "square", label: "Square", size: [1080, 1080] },
  { value: "portrait", label: "Portrait", size: [1080, 1350] },
  { value: "landscape", label: "Landscape", size: [1920, 1080] },
];

/** The preset the clip's canvas already is ("own" when it's none of them). */
export function presetOf(doc: Doc): ExportPreset {
  return PRESETS.find((p) => p.size[0] === doc.canvas.width && p.size[1] === doc.canvas.height)?.value ?? "own";
}

export const PART_LABELS: Record<TemplatePart, string> = {
  captions: "Caption style",
  text: "Text styles",
  look: "Look",
  layout: "Layout and shape",
  logo: "Logo",
  music: "Music volume",
  intro: "Intro card",
  outro: "Outro card",
};
export const STYLE_PARTS: TemplatePart[] = ["captions", "text", "look", "layout", "logo", "music"];

/** The parts this clip has (a template can only keep what's there). */
export function partsIn(doc: Doc): TemplatePart[] {
  const overlays = doc.tracks.filter((t): t is OverlayTrack => t.kind === "overlay").flatMap((t) => t.items);
  const has: Record<string, boolean> = {
    captions: !!captionsTrack(doc),
    text: overlays.some((i) => i.type === "text" && i.id !== "cover-title"),
    look: true,
    layout: true,
    logo: overlays.some((i) => i.type === "image" && doc.assets[i.assetId]?.source === "library"),
    music: audioTracks(doc).some((t) => t.role === "music" && t.items.length > 0),
  };
  return STYLE_PARTS.filter((p) => has[p]);
}

export function aboutTime(seconds: number): string {
  if (seconds < 1.5) return "a moment";
  if (seconds < 60) return `about ${Math.round(seconds)} s`;
  const m = Math.round(seconds / 60);
  return `about ${m} min`;
}

export function fileSize(bytes: number): string {
  if (bytes < 1e6) return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
  if (bytes < 1e9) return `${(bytes / 1e6).toFixed(bytes < 1e7 ? 1 : 0)} MB`;
  return `${(bytes / 1e9).toFixed(1)} GB`;
}
