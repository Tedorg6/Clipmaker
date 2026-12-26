// Captions drawn over the preview from the same layout the export uses (backend/pipeline/captions.py), on a
// canvas the way libass draws them (caption-draw.ts). Sizes are in the clip's own pixels, scaled to the preview.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CaptionLayout, CaptionStyle } from "../api/client";
import { drawCaptions } from "./caption-draw";

const loaded = new Map<string, Promise<string>>();

/** Where the captions' font file is served: a bundled font, or one imported into the project. */
export function captionFontUrl(layout: CaptionLayout, libraryId?: number | null): string {
  return layout.font_asset && libraryId != null ? `/api/assets/${libraryId}/file` : `/fonts/${encodeURIComponent(layout.font_file)}`;
}

/** Load a caption font from the app under its own name, with the line metrics libass uses. */
export function loadCaptionFont(layout: CaptionLayout, url = captionFontUrl(layout)): Promise<string> {
  const name = `cm-${url.replace(/\W/g, "-")}`;
  let p = loaded.get(name);
  if (!p) {
    const asc = (layout.ascent ?? 0.8) / layout.em_scale;
    const desc = (1 - (layout.ascent ?? 0.8)) / layout.em_scale;
    const face = new FontFace(name, `url(${url})`, {
      ascentOverride: `${(asc * 100).toFixed(2)}%`,
      descentOverride: `${(desc * 100).toFixed(2)}%`,
      lineGapOverride: "0%",
    });
    p = face.load().then((f) => {
      document.fonts.add(f);
      return name;
    });
    p.catch(() => loaded.delete(name));
    loaded.set(name, p);
  }
  return p;
}

/** Which caption and which word show at clip time `t` (seconds from the layout's start). */
export function activeAt(layout: CaptionLayout, t: number): [number, number] {
  for (let g = 0; g < layout.groups.length; g++) {
    const group = layout.groups[g];
    if (t >= group.start && t < group.end) {
      const times = group.word_times;
      let active = 0;
      for (let k = 1; k < times.length; k++) if (t >= times[k][1]) active = k;
      return [g, times.length ? times[active][0] : -1];
    }
  }
  return [-1, -1];
}



export default function CaptionOverlay({
  layout,
  style,
  width,
  clock,
  layoutStart,
  clipStart,
  clipEnd,
  fontUrl,
}: {
  layout: CaptionLayout;
  style: CaptionStyle;
  fontUrl?: string;
  width: number; // preview width in CSS pixels
  clock: { time: number; subscribe: (fn: (time: number) => void) => () => void };
  layoutStart: number; // seconds into the video where the layout's time 0 is
  clipStart: number;
  clipEnd: number;
}) {
  // Which caption group and word show now. The indexes belong to one layout, so keep that layout with
  // them: a new layout (another shape, a fixed word) can group the words differently.
  const [shown, setShown] = useState<{ layout: CaptionLayout; at: [number, number] } | null>(null);
  const karaoke = layout.look?.mode === "karaoke";
  const [now, setNow] = useState(clock.time); // karaoke fills words smoothly, so it follows every frame
  const [font, setFont] = useState<string | null>(null);
  const activeFor = useCallback(
    (time: number): [number, number] => (time < clipStart - 0.01 || time > clipEnd + 0.01 ? [-1, -1] : activeAt(layout, time - layoutStart)),
    [layout, layoutStart, clipStart, clipEnd],
  );

  useEffect(() => {
    let alive = true;
    loadCaptionFont(layout, fontUrl)
      .then((name) => alive && setFont(name))
      .catch(() => alive && setFont("sans-serif"));
    return () => {
      alive = false;
    };
  }, [layout, fontUrl]);

  useEffect(
    () =>
      clock.subscribe((time) => {
        const next = activeFor(time);
        setShown((prev) => (prev && prev.layout === layout && prev.at[0] === next[0] && prev.at[1] === next[1] ? prev : { layout, at: next }));
        if (karaoke) setNow(time);
      }),
    [clock, layout, activeFor, karaoke],
  );

  const active = shown && shown.layout === layout ? shown.at : activeFor(clock.time);
  const ref = useRef<HTMLCanvasElement>(null);
  const height = (width * layout.height) / layout.width;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const visible = !!font && active[0] >= 0 && style.preset !== "none";

  useLayoutEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const w = Math.round(width * dpr);
    const h = Math.round(height * dpr);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (visible) drawCaptions(ctx, layout, style, active[0], active[1], now - layoutStart, w / layout.width, font!);
  });

  if (!visible) return null;
  return <canvas ref={ref} aria-hidden className="pointer-events-none absolute inset-0 h-full w-full" />;
}
