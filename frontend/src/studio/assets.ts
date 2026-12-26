// Fonts and pictures the preview draws with: loaded once, then drawn from memory. Text is drawn with the same
// font files the export gives libass, and measured with the same numbers (GET /api/fonts/{file}/metrics), so
// lines wrap in the same places. Anything still loading is drawn as soon as it arrives.
import { api, type RegistryEntry } from "../api/client";
import type { Doc } from "./doc";
import { chars, scriptFont, type FontMetrics } from "./overlays";

export type FontRef = {
  key: string; // what the bank knows it by: a bundled file name, or "asset-<id>"
  family: string; // the name libass uses (shown in the font list)
  url: string; // the font file
  metricsUrl: string;
};

/** The font a text is drawn with, the same rule as the export (overlay_export.font_for): a Noto font for text
 * mostly in another script, else the chosen bundled font or the imported one. */
export function fontRefFor(styleFont: string, text: string, doc: Doc, fonts: RegistryEntry[]): FontRef | null {
  const sf = scriptFont(text);
  if (sf) return { key: sf.file, family: sf.family, url: `/fonts/${sf.file}`, metricsUrl: `/api/fonts/${sf.file}/metrics` };
  const builtin = fonts.find((f) => f.id === styleFont);
  if (builtin) {
    const file = String(builtin.meta?.file);
    return { key: file, family: String(builtin.meta?.family), url: `/fonts/${file}`, metricsUrl: `/api/fonts/${file}/metrics` };
  }
  const a = doc.assets[styleFont];
  if (a && a.kind === "font" && a.source === "library" && a.libraryId != null) {
    return { key: `asset-${a.libraryId}`, family: a.name ?? "Imported font", url: `/api/assets/${a.libraryId}/file`, metricsUrl: `/api/assets/${a.libraryId}/metrics` };
  }
  return null;
}

type FontState = { metrics: FontMetrics | null; complete: boolean; face: string | null; asking: Set<string>; failed: boolean };

class Bank {
  private fonts = new Map<string, FontState>();
  private images = new Map<string, HTMLImageElement | "loading" | "failed">();
  private listeners = new Set<() => void>();

  onChange(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private changed(): void {
    for (const fn of this.listeners) fn();
  }

  /** The CSS family to draw `ref` with, or null while it loads. */
  face(ref: FontRef): string | null {
    const st = this.state(ref);
    return st.face;
  }

  /** Measurements covering every letter of `text`, or null while they load. */
  metrics(ref: FontRef, text: string): FontMetrics | null {
    const st = this.state(ref);
    if (!st.metrics) return null;
    if (st.complete) return st.metrics;
    const missing = [...new Set(chars(text))].filter((c) => !(String(c.codePointAt(0)) in st.metrics!.advances) && !st.asking.has(c));
    if (missing.length) {
      for (const c of missing) st.asking.add(c);
      api.fontMetrics(ref.metricsUrl, missing.join("")).then((m) => {
        Object.assign(st.metrics!.advances, m.advances);
        for (const c of missing) st.asking.delete(c);
        this.changed();
      }).catch(() => undefined);
      return null;
    }
    return st.metrics;
  }

  private state(ref: FontRef): FontState {
    let st = this.fonts.get(ref.key);
    if (st) return st;
    st = { metrics: null, complete: false, face: null, asking: new Set(), failed: false };
    this.fonts.set(ref.key, st);
    const s = st;
    api.fontMetrics(ref.metricsUrl).then((m) => {
      s.metrics = { unitsPerEm: m.units_per_em, advances: m.advances, defaultAdvance: m.default_advance, emScale: m.em_scale, ascent: m.ascent };
      s.complete = m.complete;
      this.changed();
    }).catch(() => {
      s.failed = true;
    });
    const name = `cmf-${ref.key.replace(/\W/g, "-")}`;
    new FontFace(name, `url(${ref.url})`).load().then((f) => {
      document.fonts.add(f);
      s.face = name;
      this.changed();
    }).catch(() => {
      s.failed = true;
    });
    return st;
  }

  /** A picture, or null while it loads (or if it can't be loaded). */
  image(url: string): HTMLImageElement | null {
    const got = this.images.get(url);
    if (got instanceof HTMLImageElement) return got;
    if (got) return null;
    this.images.set(url, "loading");
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      this.images.set(url, img);
      this.changed();
    };
    img.onerror = () => this.images.set(url, "failed");
    img.src = url;
    return null;
  }
}

/** One bank for the whole app: fonts and pictures stay loaded between clips. */
export const bank = new Bank();

/** The emoji picture for a character (from the registry's sticker list, so only bundled ones). */
export function emojiUrl(char: string, stickers: Map<string, string>): string | null {
  const cp = stickers.get(char.replace(/\uFE0F|\uFE0E/g, ""));
  return cp ? `/api/emoji/${cp}.webp` : null;
}

/** char -> code point file name, from the registry's stickers. */
export function stickerIndex(entries: RegistryEntry[]): Map<string, string> {
  const m = new Map<string, string>();
  for (const e of entries) if (e.kind === "sticker") m.set(String(e.meta?.char), e.id);
  return m;
}
