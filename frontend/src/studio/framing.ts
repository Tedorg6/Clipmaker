// How each clip on the main track is framed. The document stores a layout (backend/timeline/document.py);
// the preview needs a crop plan per clip. Plans that follow faces come from the server (the same code the
// export uses); the rest are worked out here exactly as the backend does.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type AssetOut, type CropPlan, type FramingMode, type MediaInfo } from "../api/client";
import { centerPlan, manualPlan } from "./geometry";
import { mainTrack, shapeOf, type Doc, type Layout, type VideoItem } from "./doc";

/** Whether the layout's parts are placed by hand (regions), so no faces need finding. */
export const placedByHand = (layout: Layout) => layout.mode === "side" || (layout.mode === "split" && !!layout.regions);

/** The old clip framing name for a layout (backend/timeline/migrate.py framing_of). */
export function framingOf(layout: Layout): FramingMode {
  if (placedByHand(layout)) return "center"; // its crop plan isn't drawn: the regions are
  if (layout.mode === "fit") return "fit";
  if (layout.mode === "split") return "split";
  if (layout.mode === "auto") return "auto";
  return layout.crop.track === "manual" ? "manual" : layout.crop.track === "center" ? "center" : "face";
}

const layout = (mode: Layout["mode"], track: Layout["crop"]["track"] = "face", x = 0.5, y = 0.5): Layout => ({
  mode,
  crop: { track, x, y },
  regions: null,
  split: 0.5,
});

/** The layout for an old framing name (backend/timeline/migrate.py layout_for). */
export function layoutFor(mode: FramingMode, x = 0.5, y = 0.5): Layout {
  switch (mode) {
    case "auto":
      return layout("auto");
    case "face":
      return layout("full");
    case "center":
      return layout("full", "center");
    case "manual":
      return layout("full", "manual", x, y);
    case "fit":
      return layout("fit");
    case "split":
      return layout("split");
  }
}

export const needsServer = (mode: FramingMode) => mode === "auto" || mode === "face" || mode === "split";

type Want = { key: string; item: VideoItem; mode: FramingMode; shape: string; libraryId: number | null };

/** The imported video a piece plays (its library id), or null for the project's own video. */
export function libraryIdOf(doc: Doc, it: VideoItem): number | null {
  return it.assetId === "src" ? null : doc.assets[it.assetId]?.libraryId ?? null;
}

function wantFor(doc: Doc, it: VideoItem): Want {
  const mode = framingOf(it.layout);
  const shape = shapeOf(doc);
  const libraryId = libraryIdOf(doc, it);
  const from = libraryId == null ? "" : `a${libraryId}|`;
  return { key: `${from}${shape}|${mode}|${it.sourceIn.toFixed(3)}|${it.sourceOut.toFixed(3)}`, item: it, mode, shape, libraryId };
}

/** The size and length of the video a piece plays: the project's, or an imported one's (the project's until the
 * library has loaded). */
export function mediaOf(doc: Doc, it: VideoItem, media: MediaInfo, videos: AssetOut[]): MediaInfo {
  const id = libraryIdOf(doc, it);
  const v = id == null ? undefined : videos.find((x) => x.id === id);
  return v ? { ...media, width: v.width, height: v.height, duration: v.duration, has_audio: v.has_audio } : media;
}

/** A plan worked out in the browser (no faces to find), as the backend's prepare step makes it. */
export function localPlan(doc: Doc, it: VideoItem, media: MediaInfo): CropPlan {
  const { width: outW, height: outH } = doc.canvas;
  const mode = framingOf(it.layout);
  if (mode === "manual") return manualPlan(media.width, media.height, outW, outH, it.layout.crop.x, it.layout.crop.y, it.sourceIn, it.sourceOut);
  const center = centerPlan(media.width, media.height, outW, outH, it.sourceIn, it.sourceOut);
  if (mode === "fit") return { ...center, segments: [{ start: 0, end: it.sourceOut - it.sourceIn, layout: "fit", keys: [], keys_b: [] }] };
  return center;
}

export type Plans = { get: (it: VideoItem) => CropPlan; busy: boolean; failed: boolean; version: number };

/**
 * Crop plans for every clip on the main track. Face plans are asked for a moment after the edit settles,
 * and kept, so undo and redo show the right framing at once. Until one arrives the clip is centred.
 */
export function usePlans(clipId: number, doc: Doc, media: MediaInfo, seed: { plan: CropPlan; key: string } | null, videos: AssetOut[] = []): Plans {
  const cache = useRef(new Map<string, CropPlan>(seed ? [[seed.key, seed.plan]] : []));
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const wants = useMemo(() => mainTrack(doc).items.map((it) => wantFor(doc, it)), [doc]);
  const missing = wants.filter((w) => needsServer(w.mode) && !cache.current.has(w.key));
  const missingKey = missing.map((w) => w.key).join(",");

  useEffect(() => {
    if (!missing.length) return;
    let alive = true;
    const timer = setTimeout(() => {
      setBusy(true);
      Promise.all(
        missing.map((w) =>
          api
            .framingPreview(clipId, { start: w.item.sourceIn, end: w.item.sourceOut, shape: w.shape as never, framing_mode: w.mode, asset_id: w.libraryId })
            .then((plan) => cache.current.set(w.key, plan)),
        ),
      )
        .then(() => alive && setFailed(false))
        .catch(() => alive && setFailed(true))
        .finally(() => {
          if (!alive) return;
          setBusy(false);
          setVersion((v) => v + 1);
        });
    }, 400);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [missingKey, clipId]);

  return useMemo(
    () => ({
      get: (it: VideoItem) => cache.current.get(wantFor(doc, it).key) ?? localPlan(doc, it, mediaOf(doc, it, media, videos)),
      busy,
      failed,
      version,
    }),
    [doc, media, videos, busy, failed, version],
  );
}

/** The key a saved clip's plan is filed under, so the plan made when the clip was rendered is used at once. */
export function seedKey(doc: Doc): string | null {
  const first = mainTrack(doc).items[0];
  return first ? wantFor(doc, first).key : null;
}
