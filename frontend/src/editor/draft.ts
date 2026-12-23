// The editor's working copy of a clip's settings, and how it maps to the saved clip.
import type { CaptionStyle, ClipEdit, ClipOut, FramingMode, Shape, WindowWord } from "../api/client";

export type Draft = {
  title: string;
  start: number;
  end: number;
  shape: Shape;
  framing_mode: FramingMode;
  manual_crop: { x: number; y: number } | null;
  caption_style: CaptionStyle;
  caption_words: Record<string, string>;
};

export type SetDraft = (update: (d: Draft) => Draft, kind?: string) => void;

const round = (t: number) => Math.round(t * 1000) / 1000;

export function draftFromClip(clip: ClipOut): Draft {
  return {
    title: clip.title,
    start: clip.start,
    end: clip.end,
    shape: clip.shape,
    framing_mode: clip.framing_mode,
    manual_crop: clip.manual_crop ? { x: clip.manual_crop.x ?? 0.5, y: clip.manual_crop.y ?? 0.5 } : null,
    caption_style: { ...clip.caption_style },
    caption_words: { ...(clip.caption_words ?? {}) },
  };
}

/** A saved draft from an earlier visit, if it is a complete one. */
export function draftFromSaved(saved: unknown): Draft | null {
  if (!saved || typeof saved !== "object") return null;
  const d = saved as Partial<Draft>;
  if (typeof d.start !== "number" || typeof d.end !== "number" || typeof d.title !== "string" || !d.shape || !d.framing_mode || !d.caption_style) return null;
  return { manual_crop: null, caption_words: {}, ...d } as Draft;
}

function sameStyle(a: CaptionStyle, b: CaptionStyle): boolean {
  return (
    a.preset === b.preset &&
    a.position === b.position &&
    a.uppercase === b.uppercase &&
    Math.abs((a.size ?? 1) - (b.size ?? 1)) < 1e-6 &&
    (a.text_color ?? "").toUpperCase() === (b.text_color ?? "").toUpperCase() &&
    (a.highlight_color ?? "").toUpperCase() === (b.highlight_color ?? "").toUpperCase()
  );
}

function sameWords(a: Record<string, string>, b: Record<string, string>): boolean {
  const ka = Object.keys(a);
  return ka.length === Object.keys(b).length && ka.every((k) => a[k] === b[k]);
}

export function sameDraft(a: Draft, b: Draft): boolean {
  return (
    a.title.trim() === b.title.trim() &&
    round(a.start) === round(b.start) &&
    round(a.end) === round(b.end) &&
    a.shape === b.shape &&
    a.framing_mode === b.framing_mode &&
    (a.framing_mode !== "manual" || (a.manual_crop?.x === b.manual_crop?.x && a.manual_crop?.y === b.manual_crop?.y)) &&
    sameStyle(a.caption_style, b.caption_style) &&
    sameWords(a.caption_words, b.caption_words)
  );
}

export function toEdit(d: Draft): ClipEdit {
  return {
    title: d.title.trim() || undefined,
    start: round(d.start),
    end: round(d.end),
    shape: d.shape,
    framing_mode: d.framing_mode,
    manual_crop: d.framing_mode === "manual" && d.manual_crop ? d.manual_crop : undefined,
    caption_style: d.caption_style,
    caption_words: d.caption_words,
  };
}

/** The word that `t` falls inside (not at its edges), if any. */
export function wordInside(words: WindowWord[], t: number): WindowWord | null {
  for (const w of words) {
    if (w.start + 0.03 < t && t < w.end - 0.03) return w;
    if (w.start > t) break;
  }
  return null;
}

/** Move a cut that lands inside a word to that word's nearest edge. */
export function snapToWord(words: WindowWord[], t: number): number {
  const w = wordInside(words, t);
  if (!w) return t;
  return t - w.start < w.end - t ? w.start : w.end;
}
