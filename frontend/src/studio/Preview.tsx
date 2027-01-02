// The preview: the edit drawn the way the export will make it, in a frame shaped like the clip, with the
// captions on top and the play controls under it. Dragging the picture frames it by hand ("My choice").
import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { Pause, Play, SkipBack, SkipForward, SquareDashed } from "lucide-react";
import type { CaptionLayout, CaptionStyle, CropPlan } from "../api/client";
import CaptionOverlay, { captionFontUrl } from "./CaptionOverlay";
import type { Env } from "./overlay-draw";
import { beginMove, clipPoint, dragMove, hitLayer, insetAt, LayerChrome, OverlayCanvases, type Guide, type MoveDrag } from "./OverlayLayer";
import { clamp, formatClock, frameAt } from "./geometry";
import Meter from "./Meter";
import { IconButton, Spinner } from "../ui";
import { captionsTrack, mainTrack, shapeOf, type Doc, type OverlayTrack, type VideoItem } from "./doc";
import { isLayer } from "./overlay-ops";
import { isInset } from "./motion-ops";
import { framingOf, layoutFor, libraryIdOf } from "./framing";
import { onReversedReady, reversedUrl } from "./sources";
import { activeAt, setLayout, sourceTimeAt } from "./ops";
import { PreviewEngine } from "./preview/engine";
import { shownDoc, useEditor, type EditorStore } from "./store";
import { TEST_HOOKS } from "./test-hooks";
import { QuickPreviewButton, QuickPreviewPlayer, useQuickPreview } from "./QuickPreview";

const TRANSPORT_H = 52;

/** The quick preview's width: a good size beside the frame, but never taller than the preview area
 *  (about 96 px of title, time line and padding go around the picture). */
function quickWidth(area: { w: number; h: number }, frameW: number, ratio: number) {
  const fits = (area.h - 24 - 96) * ratio + 16;
  const wanted = Math.max(180, (ratio < 1 ? 0.62 : 0.45) * frameW);
  return Math.round(Math.max(120, Math.min(340, wanted, fits, area.w * 0.5)));
}

export function captionStyleOf(doc: Doc): CaptionStyle {
  const t = captionsTrack(doc);
  if (!t || t.hidden) return { preset: "none" };
  const s = t.style;
  return {
    preset: s.preset, text_color: s.textColor, highlight_color: s.highlightColor, keyword_color: s.keywordColor, size: s.size, position: s.position, uppercase: s.uppercase,
    font: s.font, outline: s.outline, outline_color: s.outlineColor, background: s.background, background_opacity: s.backgroundOpacity,
    y: s.y, words_per_group: s.wordsPerGroup, speaker_names: s.speakerNames ?? false,
  };
}

/** Times where pieces meet, for jumping cut to cut. */
function cuts(doc: Doc): number[] {
  const items = mainTrack(doc).items;
  return [0, ...items.slice(1).map((i) => i.start), doc.duration];
}

export default function Preview({
  store,
  clipId,
  previewUrl,
  getPlan,
  plansVersion,
  captions,
  env,
  onEngine,
  translation,
}: {
  store: EditorStore;
  clipId: number;
  previewUrl: string;
  getPlan: (it: VideoItem) => CropPlan;
  plansVersion: number;
  captions: CaptionLayout | null;
  env: Env;
  onEngine: (e: PreviewEngine | null) => void;
  /** The second caption language, as the export adds it. */
  translation?: OverlayTrack | null;
}) {
  const shown = useEditor(store, shownDoc);
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [engine, setEngine] = useState<PreviewEngine | null>(null);
  const [area, setArea] = useState({ w: 0, h: 0 });
  const [now, setNow] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [guides, setGuides] = useState(false);
  const planRef = useRef(getPlan);
  planRef.current = getPlan;

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const e = new PreviewEngine(c, previewUrl, () => shownDoc(store.getState()), (it) => planRef.current(it), {
      reversed: (it) => reversedUrl(clipId, it.id, libraryIdOf(shownDoc(store.getState()), it), it.sourceIn, it.sourceOut),
    });
    const offReversed = onReversedReady(() => e.refresh());
    setEngine(e);
    onEngine(e);
    if (TEST_HOOKS) (window as unknown as { __studio?: PreviewEngine }).__studio = e;
    let last = 0;
    const off = e.subscribe((t, isPlaying) => {
      setPlaying(isPlaying);
      setReady(e.ready);
      setFailed(e.failed);
      const stamp = performance.now();
      if (!isPlaying || stamp - last > 100) {
        last = stamp;
        setNow(t);
      }
    });
    return () => {
      off();
      offReversed();
      onEngine(null);
      e.destroy();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previewUrl, store, clipId]);

  // Anything the picture depends on changed: draw again, and put the videos back in step when paused.
  useEffect(() => {
    if (!engine) return;
    engine.invalidate();
    if (!engine.playing) engine.seek(Math.min(engine.time, shown.duration));
  }, [engine, shown, plansVersion]);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setArea({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const aspect = shown.canvas.width / shown.canvas.height;
  const availH = Math.max(80, area.h - TRANSPORT_H - 16);
  const availW = Math.max(80, area.w - 24);
  const frameW = Math.floor(Math.min(availW, availH * aspect));
  const frameH = Math.floor(frameW / aspect);
  useEffect(() => engine?.resize(frameW, frameH), [engine, frameW, frameH]);

  // --- dragging the picture frames it by hand -------------------------------------------------------------
  const drag = useRef<{ id: string; x0: number; y0: number; cx: number; cy: number; cw: number; ch: number; sw: number; sh: number; group: string } | null>(null);
  const [grabbable, setGrabbable] = useState(false);
  const pieceAt = (): VideoItem | null => {
    if (!engine) return null;
    const a = activeAt(store.getState().doc, engine.time);
    if (!a || a.b) return null; // not in the middle of a transition
    const mode = framingOf(a.a.layout);
    return mode === "fit" || mode === "split" ? null : a.a;
  };
  const layerDrag = useRef<MoveDrag | null>(null);
  const [layerGuides, setLayerGuides] = useState<Guide[]>([]);
  const [editingText, setEditingText] = useState<string | null>(null);
  const captionDrag = useRef<{ y0: number; v0: number; group: string } | null>(null);
  const onDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !engine) return;
    // The captions are selected and the press is on them: drag up or down to place them. What is selected
    // wins over a layer that happens to be under the pointer.
    const cap = captionDragFrom(e);
    if (cap !== null) {
      engine.pause();
      e.currentTarget.setPointerCapture(e.pointerId);
      captionDrag.current = { y0: e.clientY, v0: cap, group: `caption-y-${e.timeStamp}` };
      return;
    }
    // A text, sticker, picture or shape under the pointer: select it, and drag to move it.
    const layer = hitLayer(store, engine, env, e, e.currentTarget);
    if (layer) {
      engine.pause();
      store.getState().select([layer.id]);
      const [x, y] = clipPoint(store.getState().doc, e, e.currentTarget);
      layerDrag.current = beginMove(store.getState().doc, env, engine.time, layer.id, x, y, e.timeStamp);
      if (layerDrag.current) e.currentTarget.setPointerCapture(e.pointerId);
      return;
    }
    // An inset video under the pointer: select it, and drag to move it.
    {
      const doc = store.getState().doc;
      const [x, y] = clipPoint(doc, e, e.currentTarget);
      const slack = 6 * (doc.canvas.width / e.currentTarget.getBoundingClientRect().width);
      const sel = store.getState().selection;
      const inset = insetAt(doc, env, engine.time, x, y, slack, sel.length === 1 ? sel[0] : null);
      if (inset) {
        engine.pause();
        store.getState().select([inset]);
        layerDrag.current = beginMove(doc, env, engine.time, inset, x, y, e.timeStamp);
        if (layerDrag.current) e.currentTarget.setPointerCapture(e.pointerId);
        return;
      }
    }
    if (mainTrack(store.getState().doc).locked) return;
    const it = pieceAt();
    if (!it) {
      if (store.getState().selection.length) store.getState().select([]);
      return;
    }
    const doc = store.getState().doc;
    const plan = getPlan(it);
    const f = frameAt(plan, sourceTimeAt(it, engine.time), doc.canvas.width, doc.canvas.height);
    if (f.layout !== "track") return;
    e.currentTarget.setPointerCapture(e.pointerId);
    engine.pause();
    store.getState().select([it.id]);
    drag.current = { id: it.id, x0: e.clientX, y0: e.clientY, cx: f.x0 + f.cw / 2, cy: f.y0 + f.ch / 2, cw: f.cw, ch: f.ch, sw: plan.src_w, sh: plan.src_h, group: `frame-${e.timeStamp}` };
  };
  const onMove = (e: RPointerEvent<HTMLDivElement>) => {
    if (layerDrag.current && engine) {
      const [x, y] = clipPoint(store.getState().doc, e, e.currentTarget);
      setLayerGuides(dragMove(store, env, engine.time, layerDrag.current, x, y, e.altKey, frameW / store.getState().doc.canvas.width));
      return;
    }
    if (captionDrag.current) {
      const c = captionDrag.current;
      const y = Math.round(clamp(c.v0 + (e.clientY - c.y0) / frameH, 0.12, 0.96) * 1000) / 1000;
      store.getState().edit("Moved the captions", (d) => {
        const t = captionsTrack(d);
        if (t) t.style.y = y;
      }, c.group);
      return;
    }
    const d = drag.current;
    if (!d) {
      if (e.pointerType === "mouse") setGrabbable(!!pieceAt());
      return;
    }
    // Moving the picture right shows more of its left side: the crop moves the other way.
    const cx = clamp(d.cx - ((e.clientX - d.x0) / frameW) * d.cw, d.cw / 2, d.sw - d.cw / 2);
    const cy = clamp(d.cy - ((e.clientY - d.y0) / frameH) * d.ch, d.ch / 2, d.sh - d.ch / 2);
    store.getState().edit("Framed the picture by hand", (doc) => setLayout(doc, [d.id], layoutFor("manual", Math.round((cx / d.sw) * 1e4) / 1e4, Math.round((cy / d.sh) * 1e4) / 1e4)), d.group);
  };
  const onUp = () => {
    if (drag.current || layerDrag.current || captionDrag.current) store.getState().endGroup();
    drag.current = null;
    layerDrag.current = null;
    captionDrag.current = null;
    setLayerGuides([]);
  };
  const onDouble = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!engine) return;
    const layer = hitLayer(store, engine, env, e, e.currentTarget);
    if (layer && layer.type === "text") setEditingText(layer.id);
  };
  /** Where the bottom of the captions is now (a share of the height), when the press is on them. */
  const captionDragFrom = (e: RPointerEvent<HTMLDivElement>): number | null => {
    const doc = store.getState().doc;
    const track = captionsTrack(doc);
    if (!captions || !track || track.hidden || track.locked || !store.getState().selection.includes("captions")) return null;
    const r = e.currentTarget.getBoundingClientRect();
    const y = (e.clientY - r.top) / r.height;
    const H = captions.height;
    const tall = Math.max(1, ...captions.groups.map((g) => g.lines.length)) * (captions.groups[0]?.font_size ?? H * 0.05);
    let bottom: number;
    if (captions.alignment === 8) bottom = captions.margin_v + tall;
    else if (captions.alignment === 5) bottom = H / 2 + tall / 2;
    else bottom = H - captions.margin_v;
    const v = bottom / H;
    const top = (bottom - tall) / H;
    return y >= top - 0.04 && y <= v + 0.04 ? v : null;
  };
  const seekCut = (dir: -1 | 1) => {
    if (!engine) return;
    const doc = store.getState().doc;
    const list = cuts(doc);
    const t = engine.time;
    const target = dir < 0 ? [...list].reverse().find((c) => c < t - 0.05) ?? 0 : list.find((c) => c > t + 0.05) ?? doc.duration;
    engine.pause();
    engine.seek(target);
  };

  const showSafe = guides && shapeOf(shown) === "9:16";
  const selection = useEditor(store, (s) => s.selection);
  const selectedLayer = selection.length === 1 && (isLayer(shown, selection[0]) || isInset(shown, selection[0]));
  const style = captionStyleOf(shown);
  const quick = useQuickPreview(store, engine, clipId);
  const ratio = shown.canvas.width / shown.canvas.height;

  return (
    <div ref={box} className="relative flex h-full min-h-0 flex-col items-center justify-center gap-2 overflow-hidden px-3 py-2">
      <QuickPreviewPlayer q={quick} ratio={ratio} width={quickWidth(area, frameW, ratio)} />
      <div
        className={`relative overflow-hidden rounded-lg bg-black shadow-[0_0_0_1px_var(--line)] ${drag.current ? "cursor-grabbing" : grabbable ? "cursor-grab" : ""}`}
        style={{ width: frameW, height: frameH }}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        onPointerLeave={() => setGrabbable(false)}
        onDoubleClick={onDouble}
        data-preview-frame
      >
        <canvas ref={canvas} className="block h-full w-full" aria-label="Preview of the clip" role="img" />
        {engine && <OverlayCanvases store={store} engine={engine} env={env} width={frameW} height={frameH} captions={style.preset !== "none" ? captions : null} extra={translation} />}
        {engine && captions && style.preset !== "none" && (
          <CaptionOverlay layout={captions} style={style} width={frameW} clock={engine} layoutStart={0} clipStart={0} clipEnd={shown.duration}
            fontUrl={captionFontUrl(captions, captions.font_asset ? shown.assets[captions.font_asset]?.libraryId : null)} />
        )}
        {engine && selectedLayer && (
          <LayerChrome store={store} engine={engine} env={env} width={frameW} editing={editingText} setEditing={setEditingText} guides={layerGuides} />
        )}
        {showSafe && (
          <div aria-hidden className="pointer-events-none absolute inset-0">
            <div className="absolute rounded border border-dashed border-paper/70" style={{ left: "6%", right: "16%", top: "13%", bottom: "22%" }} />
            <span className="absolute left-[6%] top-[13%] -translate-y-full rounded bg-bay/80 px-1 text-xs text-paper">Safe area</span>
          </div>
        )}
        {!ready && !failed && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/60">
            <Spinner label="Loading the preview" />
          </div>
        )}
        {failed && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/80 p-4 text-center text-sm text-paper" role="alert">
            The preview didn't load. Your clip is fine. Try reloading the page.
          </div>
        )}
      </div>

      <div className="@container flex w-full items-center justify-center gap-1" style={{ height: TRANSPORT_H - 8 }}>
        <IconButton label="Previous cut" shortcut="↑" icon={SkipBack} onClick={() => seekCut(-1)} disabled={!ready} />
        <IconButton
          label={playing ? "Pause" : "Play"}
          shortcut="Space"
          icon={playing ? Pause : Play}
          variant="primary"
          size="lg"
          className="rounded-full"
          onClick={() => engine?.toggle()}
          disabled={!ready}
        />
        <IconButton label="Next cut" shortcut="↓" icon={SkipForward} onClick={() => seekCut(1)} disabled={!ready} />
        <span className="ml-2 min-w-[8.5rem] whitespace-nowrap text-sm tabular-nums @max-[22rem]:ml-1 @max-[22rem]:min-w-0" aria-label="Position in the clip">
          <span className="text-amber-text">{formatClock(now)}</span> <span className="text-muted @max-[20rem]:sr-only">/ {formatClock(shown.duration)}</span>
        </span>
        <Meter engine={engine} playing={playing} />
        <QuickPreviewButton onClick={() => void quick.start()} disabled={!ready} />
        {shapeOf(shown) === "9:16" && <IconButton label={guides ? "Hide the safe area" : "Show the safe area"} icon={SquareDashed} pressed={guides} onClick={() => setGuides((g) => !g)} />}
      </div>
    </div>
  );
}

