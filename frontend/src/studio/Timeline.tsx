// The timeline: a ruler to scrub, the layers (text, stickers and the rest; one lane in Simple mode, a lane per
// track in Advanced), the main video track (magnetic: clips sit end to end), the captions, the original sound
// (with a fade knob in each top corner) and the music and sounds (SoundLane; one lane in Simple mode, a lane per
// track in Advanced). Thumbnails and the waveform are drawn on one canvas covering what's on screen; the clips
// themselves are elements on top of it (only the visible ones), so a long edit stays smooth.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowLeftRight, Eye, EyeOff, Lock, LockOpen, Volume2, VolumeX } from "lucide-react";
import type { CaptionLayout, RegistryEntry } from "../api/client";
import { fadeGain, type Segment } from "./audio";
import { formatClock } from "./geometry";
import { token } from "../theme";
import { ContextMenu, IconButton, Menu, toast } from "../ui";
import { useItemMenu } from "./item-menu";
import { CANT_SPLIT } from "./keys";
import { audioTracks, captionsTrack, itemDuration, itemEnd, mainTrack, type AudioItem, type AudioTrack, type OverlayItem, type OverlayTrack, type VideoItem } from "./doc";
import CaptionLane from "./CaptionLane";
import LayerLane, { laneHeight, ROW_H } from "./LayerLane";
import { findLayer, layerLabel, overlayTracks } from "./overlay-ops";
import { clamp, dropIndex, moveItem, rulerStep, setTransition, snap, trimAtTimeline, trimTo } from "./ops";
import InsetLane, { insetLaneHeight } from "./InsetLane";
import type { PreviewEngine } from "./preview/engine";
import type { SoundInfo, Strip, Wave } from "./sources";
import SoundLane, { FadeKnob, soundLaneHeight } from "./SoundLane";
import { setFade } from "./sound-ops";
import { useEditor, type EditorStore } from "./store";

export const RULER_H = 24;
const BASE_LANES = { layers: 8 + ROW_H, video: 56, captions: 34, audio: 40, sounds: soundLaneHeight([]) } as const;
const SCROLLBAR = 14;
/** How tall the timeline is with every lane at its smallest; a taller timeline gives the video lane the room. */
export const TIMELINE_MIN = RULER_H + BASE_LANES.layers + BASE_LANES.video + BASE_LANES.captions + BASE_LANES.audio + BASE_LANES.sounds + SCROLLBAR + 2;
const HEAD_W = { simple: 88, advanced: 168, narrow: 80 } as const;
export const ZOOM_MIN = 2; // pixels per second
export const ZOOM_MAX = 400;
const SNAP_PX = 8;
const DRAG_PX = 4;
const TRANSITION_DEFAULT = 0.5;

type Drag =
  | { kind: "trim"; id: string; edge: "in" | "out"; x0: number; orig: VideoItem; group: string }
  | { kind: "move"; id: string; x0: number; dx: number; moving: boolean; index: number }
  | { kind: "scrub" }
  | { kind: "fade"; id: string; edge: "in" | "out"; x0: number; orig: number; group: string };

export default function Timeline({
  store,
  engine,
  durationOf,
  wave,
  strip,
  wordEdges,
  captions,
  transitions,
  advanced,
  height,
  soundInfos,
  speech,
  soundName,
  hasSpeech,
}: {
  store: EditorStore;
  engine: PreviewEngine;
  /** How long the video a piece plays is (the project's, or an imported one's). */
  durationOf: (it: VideoItem) => number;
  wave: Wave | null;
  strip: Strip | null;
  wordEdges: number[];
  captions: CaptionLayout | null;
  transitions: RegistryEntry[];
  advanced: boolean;
  height: number;
  soundInfos: Map<string, SoundInfo>;
  speech: Segment[];
  soundName: (it: AudioItem) => string;
  hasSpeech: boolean;
}) {
  const doc = useEditor(store, (s) => s.doc);
  const zoom = useEditor(store, (s) => s.zoom);
  const selection = useEditor(store, (s) => s.selection);
  const snapLine = useEditor(store, (s) => s.snapLine);
  const main = mainTrack(doc);
  const capt = captionsTrack(doc);
  const items = main.items;
  const fps = doc.canvas.fps;

  const scroller = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const playhead = useRef<HTMLDivElement>(null);
  const ruler = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ left: 0, width: 800 });
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const [themeTick, setThemeTick] = useState(0);
  const headW = advanced ? HEAD_W.advanced : view.width < 360 ? HEAD_W.narrow : HEAD_W.simple;
  // Layers: in Simple mode every layer shares one lane; in Advanced mode each overlay track has its own.
  const oTracks = overlayTracks(doc);
  const layerLanes: { key: string; name: string; tracks: OverlayTrack[]; items: OverlayItem[]; height: number }[] = advanced && oTracks.length
    ? oTracks.map((t) => ({ key: t.id, name: t.name || "Layers", tracks: [t], items: t.items, height: laneHeight(t.items) }))
    : [{ key: "layers", name: "Layers", tracks: oTracks, items: oTracks.filter((t) => !t.hidden).flatMap((t) => t.items), height: laneHeight(oTracks.flatMap((t) => t.items)) }];
  const layersH = layerLanes.reduce((a, l) => a + l.height, 0);
  // Music and sounds: likewise one lane in Simple mode, a lane per audio track in Advanced.
  const aTracks = audioTracks(doc);
  const entriesOf = (ts: AudioTrack[]) => ts.filter((t) => !t.hidden).flatMap((t) => t.items.map((item) => ({ item, track: t })));
  const soundLanes: { key: string; name: string; track: AudioTrack | null; entries: { item: AudioItem; track: AudioTrack }[]; height: number }[] = advanced && aTracks.length
    ? aTracks.map((t) => ({ key: t.id, name: t.name || "Sounds", track: t, entries: entriesOf([t]), height: soundLaneHeight(t.items) }))
    : [{ key: "sounds", name: "Audio", track: null, entries: entriesOf(aTracks), height: soundLaneHeight(entriesOf(aTracks).map((e) => e.item)) }];
  const soundsH = soundLanes.reduce((a, l) => a + l.height, 0);
  // Insets (picture in picture): a lane only while there are any, a row per inset track.
  const iTracks = doc.tracks.filter((t): t is typeof main => t.kind === "video" && !t.main && !t.hidden);
  const insetEntries = iTracks.flatMap((t, row) => t.items.map((item) => ({ item, row, locked: t.locked })));
  const insetsH = insetLaneHeight(iTracks.length);
  const grown = layersH - BASE_LANES.layers + insetsH + soundsH - BASE_LANES.sounds;
  const LANES = { ...BASE_LANES, video: Math.max(BASE_LANES.video, Math.min(160, height - TIMELINE_MIN + BASE_LANES.video - grown)) };
  // Many layers or sounds at once make their lanes taller; the timeline grows for them rather than squeezing lanes.
  const fullHeight = Math.max(height, TIMELINE_MIN + grown);
  const totalW = Math.max(view.width, doc.duration * zoom + 120);
  const x = (t: number) => t * zoom;
  const timeAtClient = (clientX: number) => {
    const el = scroller.current!;
    return clamp((clientX - el.getBoundingClientRect().left + el.scrollLeft) / zoom, 0, doc.duration);
  };

  // --- what's on screen ---------------------------------------------------------------------------------
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    let raf = 0;
    const read = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setView({ left: el.scrollLeft, width: el.clientWidth }));
    };
    read();
    el.addEventListener("scroll", read, { passive: true });
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => {
      cancelAnimationFrame(raf);
      el.removeEventListener("scroll", read);
      ro.disconnect();
    };
  }, []);

  useEffect(() => {
    const mo = new MutationObserver(() => setThemeTick((n) => n + 1));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);

  // Clips sit end to end, so each one's "size" is the distance to the next one's start: the virtualizer's
  // offsets are then exactly the clips' start times.
  const virtual = useVirtualizer({
    horizontal: true,
    count: items.length,
    getScrollElement: () => scroller.current,
    estimateSize: (i) => Math.max(1, ((items[i + 1]?.start ?? itemEnd(items[i])) - items[i].start) * zoom),
    getItemKey: (i) => items[i].id,
    overscan: 2,
  });
  useLayoutEffect(() => virtual.measure(), [virtual, items, zoom]);
  const visible = virtual.getVirtualItems().map((v) => items[v.index]).filter(Boolean);

  // --- zoom -----------------------------------------------------------------------------------------------
  const zoomTo = useCallback(
    (next: number, anchorClientX?: number) => {
      const el = scroller.current;
      if (!el) return;
      const z = clamp(next, ZOOM_MIN, ZOOM_MAX);
      const rect = el.getBoundingClientRect();
      const ax = anchorClientX === undefined ? x(engine.time) - el.scrollLeft : anchorClientX - rect.left;
      const t = (el.scrollLeft + ax) / store.getState().zoom;
      store.getState().set({ zoom: z });
      requestAnimationFrame(() => (el.scrollLeft = Math.max(0, t * z - ax)));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [store, engine],
  );
  const fit = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    store.getState().set({ zoom: clamp((el.clientWidth - 48) / Math.max(1, store.getState().doc.duration), ZOOM_MIN, ZOOM_MAX) });
    requestAnimationFrame(() => (el.scrollLeft = 0));
  }, [store]);
  useEffect(() => {
    const onZoom = (e: Event) => {
      const what = (e as CustomEvent<string>).detail;
      if (what === "fit") fit();
      else zoomTo(store.getState().zoom * (what === "in" ? 1.5 : 1 / 1.5));
    };
    window.addEventListener("studio-zoom", onZoom);
    return () => window.removeEventListener("studio-zoom", onZoom);
  }, [fit, zoomTo, store]);
  const fitted = useRef(false);
  useEffect(() => {
    if (!fitted.current && view.width > 100) {
      fitted.current = true;
      fit();
    }
  }, [view.width, fit]);

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault(); // trackpad pinches arrive as ctrl + wheel too
      zoomTo(store.getState().zoom * Math.exp(-e.deltaY * 0.005), e.clientX);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoomTo, store]);

  // Pinch with two fingers on a touch screen.
  const touches = useRef(new Map<number, number>());
  const pinch = useRef<{ dist: number; zoom: number } | null>(null);
  const onTouchDown = (e: RPointerEvent) => {
    if (e.pointerType !== "touch") return;
    touches.current.set(e.pointerId, e.clientX);
    if (touches.current.size === 2) {
      const [a, b] = [...touches.current.values()];
      pinch.current = { dist: Math.abs(a - b) || 1, zoom: store.getState().zoom };
    }
  };
  const onTouchMove = (e: RPointerEvent) => {
    if (e.pointerType !== "touch" || !touches.current.has(e.pointerId)) return;
    touches.current.set(e.pointerId, e.clientX);
    if (pinch.current && touches.current.size === 2) {
      const [a, b] = [...touches.current.values()];
      zoomTo((pinch.current.zoom * Math.abs(a - b)) / pinch.current.dist, (a + b) / 2);
    }
  };
  const onTouchUp = (e: RPointerEvent) => {
    touches.current.delete(e.pointerId);
    if (touches.current.size < 2) pinch.current = null;
  };

  // --- the playhead follows the clock without re-rendering the timeline ------------------------------------
  useEffect(() => {
    let follow = 0;
    return engine.subscribe((t, playing) => {
      const el = playhead.current;
      if (el) el.style.transform = `translateX(${t * store.getState().zoom}px)`;
      if (!playing && ruler.current) {
        ruler.current.setAttribute("aria-valuenow", String(Math.round(t * 10) / 10));
        ruler.current.setAttribute("aria-valuetext", formatClock(t));
      }
      const sc = scroller.current;
      if (playing && sc && performance.now() - follow > 300) {
        const px = t * store.getState().zoom;
        if (px > sc.scrollLeft + sc.clientWidth - 40 || px < sc.scrollLeft) {
          follow = performance.now();
          sc.scrollLeft = Math.max(0, px - 40);
        }
      }
    });
  }, [engine, store]);
  useLayoutEffect(() => {
    if (playhead.current) playhead.current.style.transform = `translateX(${engine.time * zoom}px)`;
  }, [zoom, engine]);

  // --- thumbnails and waveform -------------------------------------------------------------------------------
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = view.width;
    const h = LANES.video + LANES.captions + LANES.audio;
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
    c.style.transform = `translateX(${view.left}px)`;
    const ctx = c.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const t0 = view.left / zoom;
    const t1 = (view.left + w) / zoom;
    const audioColor = token("--track-audio");
    const panel = token("--raised");
    const audioTop = LANES.video + LANES.captions;
    for (const it of items) {
      const end = itemEnd(it);
      if (end < t0 || it.start > t1) continue;
      const left = it.start * zoom - view.left;
      const width = itemDuration(it) * zoom;
      // Thumbnails, one tile after another, each showing the moment under its middle.
      ctx.save();
      ctx.beginPath();
      ctx.rect(left + 1, 1, width - 2, LANES.video - 2);
      ctx.clip();
      ctx.fillStyle = panel;
      ctx.fillRect(left, 0, width, LANES.video);
      if (strip && strip.images.length) {
        const th = LANES.video - 2;
        const tw = (th * strip.tile_w) / strip.tile_h;
        const perSheet = strip.cols * strip.rows;
        const first = Math.max(0, Math.floor((0 - left) / tw));
        for (let px = left + first * tw; px < Math.min(left + width, w); px += tw) {
          const src = it.sourceIn + ((px + tw / 2 - left) / zoom) * it.speed;
          const k = clamp(Math.floor(src / strip.interval), 0, strip.count - 1);
          const img = strip.images[Math.floor(k / perSheet)];
          if (!img || !img.complete) continue;
          const inSheet = k % perSheet;
          ctx.drawImage(img, (inSheet % strip.cols) * strip.tile_w, Math.floor(inSheet / strip.cols) * strip.tile_h, strip.tile_w, strip.tile_h, px, 1, tw, th);
        }
      }
      ctx.restore();
      // The original sound: the loudest moment in each pixel column.
      ctx.save();
      ctx.beginPath();
      ctx.rect(left + 1, audioTop + 1, width - 2, LANES.audio - 2);
      ctx.clip();
      ctx.globalAlpha = main.muted || it.muted ? 0.35 : 1;
      ctx.fillStyle = audioColor;
      const dur = itemDuration(it);
      if (wave && wave.peaks.length) {
        const mid = audioTop + LANES.audio / 2;
        const from = Math.max(left, 0);
        const to = Math.min(left + width, w);
        for (let px = Math.floor(from); px < to; px++) {
          const s0 = it.sourceIn + ((px - left) / zoom) * it.speed;
          const s1 = it.sourceIn + ((px + 1 - left) / zoom) * it.speed;
          let peak = 0;
          for (let k = Math.floor(s0 / wave.step); k <= Math.floor(s1 / wave.step) && k < wave.peaks.length; k++) peak = Math.max(peak, wave.peaks[k] ?? 0);
          const bar = Math.max(1, peak * (LANES.audio - 8) * dbGain(it.volumeDb) * fadeGain((px - left) / zoom, dur, it.fadeIn, it.fadeOut));
          ctx.fillRect(px, mid - Math.min(bar, LANES.audio - 6) / 2, 1, Math.min(bar, LANES.audio - 6));
        }
      }
      ctx.restore();
    }
  }, [items, zoom, view, strip, wave, main.muted, themeTick, LANES.video]);

  // --- pointer: scrub, trim, move ---------------------------------------------------------------------------
  const setDragBoth = (d: Drag | null) => {
    dragRef.current = d;
    setDrag(d);
  };

  const onRulerDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDragBoth({ kind: "scrub" });
    engine.pause();
    engine.seek(timeAtClient(e.clientX));
  };

  const onTrimDown = (e: RPointerEvent<HTMLElement>, it: VideoItem, edge: "in" | "out") => {
    if (e.button !== 0 || main.locked) return;
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    store.getState().select([it.id]);
    setDragBoth({ kind: "trim", id: it.id, edge, x0: e.clientX, orig: structuredClone(it), group: `trim-${it.id}-${e.timeStamp}` });
  };

  const onItemDown = (e: RPointerEvent<HTMLElement>, it: VideoItem) => {
    if (e.button !== 0 || e.pointerType === "touch") return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const sel = store.getState().selection;
    if (e.shiftKey) store.getState().select(sel.includes(it.id) ? sel.filter((s) => s !== it.id) : [...sel.filter((s) => s !== "captions"), it.id]);
    else if (!sel.includes(it.id)) store.getState().select([it.id]);
    if (!main.locked) setDragBoth({ kind: "move", id: it.id, x0: e.clientX, dx: 0, moving: false, index: items.indexOf(it) });
  };

  const onMove = (e: RPointerEvent) => {
    const d = dragRef.current;
    if (!d) return;
    if (d.kind === "scrub") {
      engine.seek(timeAtClient(e.clientX));
      return;
    }
    const dt = (e.clientX - d.x0) / zoom;
    if (d.kind === "fade") {
      const edge = d.edge;
      store.getState().edit(edge === "in" ? "Changed a fade-in" : "Changed a fade-out", (doc) => setFade(doc, d.id, edge, d.orig + (edge === "in" ? dt : -dt)), d.group);
      return;
    }
    if (d.kind === "move") {
      const moving = d.moving || Math.abs(e.clientX - d.x0) > DRAG_PX;
      const it = items.find((i) => i.id === d.id);
      if (!it) return;
      const center = (it.start + itemEnd(it)) / 2 + dt;
      setDragBoth({ ...d, dx: e.clientX - d.x0, moving, index: dropIndex(items, d.id, center) });
      return;
    }
    // Trimming: worked out from where the drag started, so the edge stays under the pointer.
    const o = d.orig;
    const free = e.altKey;
    const threshold = SNAP_PX / zoom;
    const others = [engine.time, 0, ...wordEdges, ...store.getState().beats];
    let snapped: number | null = null;
    let moved: number; // how far the edge moved on the timeline
    if (d.edge === "out") {
      const end = itemEnd(o) + dt;
      const s = free ? { t: end, to: null } : snap(end, others.filter((c) => c > o.start + 0.05), threshold);
      snapped = s.to;
      moved = s.t - itemEnd(o);
    } else {
      // The start edge stays where it is and the picture moves under it: snap the moment that will start the clip.
      const virtualStart = o.start + dt;
      const s = free ? { t: virtualStart, to: null } : snap(virtualStart, others.filter((c) => c < itemEnd(o) - 0.05), threshold);
      snapped = s.to;
      moved = s.t - o.start;
    }
    if (snapped === null) moved = Math.round(moved * fps) / fps; // whole frames of the clip
    const edge = d.edge;
    const label = edge === "in" ? "Trimmed the start of a piece" : "Trimmed the end of a piece";
    // A held frame's edges set how long it is held; played backwards, the piece's start is the end of its stretch.
    const [srcEdge, srcTime]: ["in" | "out", number] = o.freeze
      ? ["out", o.sourceOut + (edge === "out" ? moved : -moved)]
      : o.reverse
        ? edge === "in" ? ["out", o.sourceOut - moved * o.speed] : ["in", o.sourceIn - moved * o.speed]
        : [edge, (edge === "in" ? o.sourceIn : o.sourceOut) + moved * o.speed];
    store.getState().edit(label, (doc) => trimTo(doc, d.id, srcEdge, srcTime, durationOf(o)), d.group);
    store.getState().set({ snapLine: snapped });
  };

  const onFadeDown = (e: RPointerEvent<HTMLElement>, it: VideoItem, edge: "in" | "out") => {
    if (e.button !== 0 || main.locked) return;
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    store.getState().select([it.id]);
    setDragBoth({ kind: "fade", id: it.id, edge, x0: e.clientX, orig: edge === "in" ? it.fadeIn : it.fadeOut, group: `fade-${it.id}-${edge}-${e.timeStamp}` });
  };
  const onFadeKey = (e: KeyboardEvent<HTMLElement>, it: VideoItem, edge: "in" | "out") => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    const dir = (e.key === "ArrowRight") === (edge === "in") ? 1 : -1;
    const v = (edge === "in" ? it.fadeIn : it.fadeOut) + dir * (e.shiftKey ? 1 : 0.1);
    store.getState().edit(edge === "in" ? "Changed a fade-in" : "Changed a fade-out", (doc) => setFade(doc, it.id, edge, v), `key-fade-${it.id}-${edge}`);
  };

  const onUp = () => {
    const d = dragRef.current;
    setDragBoth(null);
    if (!d) return;
    if (d.kind === "move" && d.moving && d.index !== items.findIndex((i) => i.id === d.id)) {
      store.getState().edit("Moved a piece", (doc) => moveItem(doc, d.id, d.index));
    }
    store.getState().endGroup();
  };

  // --- keyboard on a clip: arrows move it, Alt + arrows trim it ---------------------------------------------
  const onItemKey = (e: KeyboardEvent<HTMLElement>, it: VideoItem) => {
    const i = items.indexOf(it);
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      store.getState().select([it.id]);
      return;
    }
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    if (main.locked) return;
    const dir = e.key === "ArrowLeft" ? -1 : 1;
    store.getState().select([it.id]);
    if (e.altKey) {
      const edge = e.shiftKey ? "in" : "out";
      store.getState().edit(edge === "in" ? "Trimmed the start of a piece" : "Trimmed the end of a piece", (doc) => trimEdgeBy(doc, it.id, edge, dir / fps, durationOf), `key-trim-${it.id}-${edge}`);
      return;
    }
    const to = i + dir;
    if (to < 0 || to >= items.length) return;
    store.getState().edit("Moved a piece", (doc) => moveItem(doc, it.id, to));
    requestAnimationFrame(() => document.getElementById(`tl-item-${it.id}`)?.focus());
  };

  const onHandleKey = (e: KeyboardEvent<HTMLElement>, it: VideoItem, edge: "in" | "out") => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    if (main.locked) return;
    const step = (e.shiftKey ? 1 : 1 / fps) * (e.key === "ArrowLeft" ? -1 : 1);
    store.getState().edit(edge === "in" ? "Trimmed the start of a piece" : "Trimmed the end of a piece", (doc) => trimEdgeBy(doc, it.id, edge, step, durationOf), `key-trim-${it.id}-${edge}`);
  };

  // --- ruler ticks -------------------------------------------------------------------------------------------
  const step = rulerStep(zoom);
  const ticks = useMemo(() => {
    const out: number[] = [];
    const first = Math.floor(view.left / zoom / step) * step;
    for (let t = first; t <= (view.left + view.width) / zoom + step && t <= doc.duration + step; t += step) if (t >= 0) out.push(Math.round(t * 1000) / 1000);
    return out;
  }, [view, zoom, step, doc.duration]);

  const selectedItems = items.filter((i) => selection.includes(i.id));
  const selectedLayer = selection.length === 1 ? findLayer(doc, selection[0])?.item : undefined;
  const announce = selectedItems.length === 1
    ? `Piece ${items.indexOf(selectedItems[0]) + 1} of ${items.length} selected, from ${formatClock(selectedItems[0].start)} to ${formatClock(itemEnd(selectedItems[0]))}.`
    : selectedItems.length > 1
      ? `${selectedItems.length} pieces selected.`
      : selection.includes("captions")
        ? "Captions selected."
        : selectedLayer
          ? `${layerLabel(selectedLayer)} selected, from ${formatClock(selectedLayer.start)} to ${formatClock(selectedLayer.start + selectedLayer.duration)}.`
          : "";

  const layersTop = RULER_H;
  const insetsTop = layersTop + layersH;
  const lanesTop = insetsTop + insetsH; // the video lane
  const capTop = lanesTop + LANES.video;
  const audTop = capTop + LANES.captions;
  const soundsTop = audTop + LANES.audio;
  const trimming = drag?.kind === "trim" ? items.find((i) => i.id === drag.id) : undefined;
  // Long press (touch), right click or Shift+F10 on an item: its menu.
  const itemMenu = useItemMenu(store, engine, () => toast(CANT_SPLIT), () => setDrag(null));

  return (
    <div className="flex min-h-0 shrink-0 select-none border-t border-line bg-panel [-webkit-touch-callout:none]" style={{ height: fullHeight }} aria-label="Timeline" role="region" data-tour="timeline" {...itemMenu.handlers}>
      <p className="sr-only" aria-live="polite">{announce}</p>
      <ContextMenu at={itemMenu.at} items={itemMenu.items} label={itemMenu.label} onClose={itemMenu.close} />
      {/* Lane names (and, in Advanced mode, their switches) */}
      <div className="shrink-0 border-r border-line text-sm" style={{ width: headW }}>
        <div style={{ height: RULER_H }} className="border-b border-line" />
        {layerLanes.map((l) => {
          const t = l.tracks.length === 1 && advanced ? l.tracks[0] : null;
          return (
            <LaneHead key={l.key} height={l.height} color="var(--track-text)" name={l.name} advanced={advanced} narrow={headW === HEAD_W.narrow}
              onRename={t ? (n) => store.getState().edit("Renamed a track", (d) => {
                const tr = overlayTracks(d).find((x) => x.id === t.id);
                if (tr) tr.name = n;
              }) : undefined}>
              {t && (
                <>
                  <IconButton size="sm" label={t.hidden ? `Show ${l.name}` : `Hide ${l.name}`} icon={t.hidden ? EyeOff : Eye} pressed={t.hidden}
                    onClick={() => store.getState().edit(t.hidden ? "Showed a track" : "Hid a track", (d) => {
                      const tr = overlayTracks(d).find((x) => x.id === t.id);
                      if (tr) tr.hidden = !tr.hidden;
                    })} />
                  <IconButton size="sm" label={t.locked ? `Unlock ${l.name}` : `Lock ${l.name}`} icon={t.locked ? Lock : LockOpen} pressed={t.locked}
                    onClick={() => store.getState().edit(t.locked ? "Unlocked a track" : "Locked a track", (d) => {
                      const tr = overlayTracks(d).find((x) => x.id === t.id);
                      if (tr) tr.locked = !tr.locked;
                    })} />
                </>
              )}
            </LaneHead>
          );
        })}
        {insetsH > 0 && <LaneHead height={insetsH} color="var(--track-video)" name="Insets" advanced={advanced} narrow={headW === HEAD_W.narrow} />}
        <LaneHead height={LANES.video} color="var(--track-video)" name={main.name || "Video"} advanced={advanced} narrow={headW === HEAD_W.narrow}
          onRename={(n) => store.getState().edit("Renamed a track", (d) => void (mainTrack(d).name = n))}>
          <IconButton size="sm" label={main.locked ? "Unlock the video track" : "Lock the video track"} icon={main.locked ? Lock : LockOpen} pressed={main.locked}
            onClick={() => store.getState().edit(main.locked ? "Unlocked the video track" : "Locked the video track", (d) => void (mainTrack(d).locked = !mainTrack(d).locked))} />
        </LaneHead>
        <LaneHead height={LANES.captions} color="var(--track-captions)" name={capt?.name || "Captions"} advanced={advanced} narrow={headW === HEAD_W.narrow}
          onRename={capt ? (n) => store.getState().edit("Renamed a track", (d) => {
            const t = captionsTrack(d);
            if (t) t.name = n;
          }) : undefined}>
          {capt && (
            <IconButton size="sm" label={capt.hidden ? "Show the captions" : "Hide the captions"} icon={capt.hidden ? EyeOff : Eye} pressed={capt.hidden}
              onClick={() => store.getState().edit(capt.hidden ? "Showed the captions" : "Hid the captions", (d) => {
                const t = captionsTrack(d);
                if (t) t.hidden = !t.hidden;
              })} />
          )}
        </LaneHead>
        <LaneHead height={LANES.audio} color="var(--track-audio)" name="Sound" advanced={advanced} narrow={headW === HEAD_W.narrow}>
          <IconButton size="sm" label={main.muted ? "Turn the sound on" : "Mute the sound"} icon={main.muted ? VolumeX : Volume2} pressed={main.muted}
            onClick={() => store.getState().edit(main.muted ? "Turned the sound on" : "Muted the sound", (d) => void (mainTrack(d).muted = !mainTrack(d).muted))} />
        </LaneHead>
        {soundLanes.map((l) => {
          const t = l.track;
          return (
            <LaneHead key={l.key} height={l.height} color={t?.role === "effects" ? "var(--track-sfx)" : t?.role === "voice" ? "var(--track-audio)" : "var(--track-music)"}
              name={l.name} advanced={advanced} narrow={headW === HEAD_W.narrow}
              onRename={t ? (n) => store.getState().edit("Renamed a track", (d) => {
                const tr = audioTracks(d).find((x) => x.id === t.id);
                if (tr) tr.name = n;
              }) : undefined}>
              {t && (
                <IconButton size="sm" label={t.muted ? `Turn ${l.name} on` : `Mute ${l.name}`} icon={t.muted ? VolumeX : Volume2} pressed={t.muted}
                  onClick={() => store.getState().edit(t.muted ? "Turned a track on" : "Muted a track", (d) => {
                    const tr = audioTracks(d).find((x) => x.id === t.id);
                    if (tr) tr.muted = !tr.muted;
                  })} />
              )}
            </LaneHead>
          );
        })}
      </div>

      <div
        ref={scroller}
        className="relative min-w-0 flex-1 overflow-x-auto overflow-y-hidden"
        style={{ touchAction: "pan-x" }}
        onPointerDown={onTouchDown}
        onPointerMove={(e) => {
          onTouchMove(e);
          onMove(e);
        }}
        onPointerUp={(e) => {
          onTouchUp(e);
          onUp();
        }}
        onPointerCancel={(e) => {
          onTouchUp(e);
          onUp();
        }}
      >
        <div className="relative" style={{ width: totalW, height: fullHeight - 2 }}>
          {/* Ruler */}
          <div
            ref={ruler}
            role="slider"
            tabIndex={0}
            aria-label="Playhead"
            aria-valuemin={0}
            aria-valuemax={Math.round(doc.duration * 10) / 10}
            aria-valuenow={Math.round(engine.time * 10) / 10}
            aria-valuetext={formatClock(engine.time)}
            className="absolute inset-x-0 top-0 cursor-ew-resize border-b border-line"
            style={{ height: RULER_H }}
            onPointerDown={onRulerDown}
            onKeyDown={(e) => {
              if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
              e.preventDefault();
              engine.pause();
              engine.seek(engine.time + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 1 / fps));
            }}
          >
            {ticks.map((t) => (
              <div key={t} className="absolute top-0 h-full border-l border-line pl-1 text-xs leading-6 text-muted tabular-nums" style={{ left: x(t) }}>
                {formatClock(t, step < 1)}
              </div>
            ))}
            {/* Markers (M adds or removes one at the playhead; ↑ and ↓ stop at them). Clicking one goes there. */}
            {doc.markers.map((m) => (
              // Not a button: it sits inside the playhead slider; the keyboard reaches markers with ↑ and ↓.
              <div
                key={m.t}
                aria-hidden
                title={`Marker at ${formatClock(m.t)}`}
                className="absolute bottom-0 h-3 w-3 -translate-x-1/2 cursor-pointer bg-amber [clip-path:polygon(0_0,100%_0,50%_100%)]"
                style={{ left: x(m.t) }}
                onPointerDown={(e) => e.stopPropagation()}
                onClick={() => {
                  engine.pause();
                  engine.seek(m.t);
                }}
              />
            ))}
          </div>

          <canvas ref={canvas} aria-hidden className="pointer-events-none absolute left-0" style={{ top: lanesTop, width: view.width, height: LANES.video + LANES.captions + LANES.audio }} />

          {/* Layers: text, stickers, pictures, shapes, progress bars */}
          {layerLanes.map((l, n) => (
            <div key={l.key} className="absolute inset-x-0 border-b border-line/60" style={{ top: layersTop + layerLanes.slice(0, n).reduce((a, x) => a + x.height, 0), height: l.height }}>
              <LayerLane store={store} engine={engine} items={l.items} tracks={l.tracks} top={0} height={l.height} zoom={zoom} fps={fps}
                duration={doc.duration} selection={selection} viewLeft={view.left} viewWidth={view.width} />
            </div>
          ))}

          {insetsH > 0 && (
            <div className="absolute inset-x-0 border-b border-line/60" style={{ top: insetsTop, height: insetsH }}>
              <InsetLane store={store} engine={engine} entries={insetEntries} rows={iTracks.length} height={insetsH} zoom={zoom} fps={fps} selection={selection}
                durationOf={durationOf} name={(it) => (it.assetId === "src" ? `From ${formatClock(it.sourceIn)} in the video` : doc.assets[it.assetId]?.name ?? "Imported video")} />
            </div>
          )}

          {/* Main video track */}
          {visible.map((it) => {
            const i = items.indexOf(it);
            const sel = selection.includes(it.id);
            const moving = drag?.kind === "move" && drag.moving && drag.id === it.id;
            const left = x(it.start) + (moving ? drag.dx : 0);
            const width = Math.max(4, itemDuration(it) * zoom);
            // The visible text, in the same order, then where it comes from (a screen reader hears what is shown).
            const label = `Piece ${i + 1}, ${formatClock(itemDuration(it))}${it.speed !== 1 ? `, ${it.speed}×` : ""}${styleNote(it) ? `, ${styleNote(it)}` : ""}, from ${formatClock(it.sourceIn)} in the video`;
            return (
              <div key={it.id} className="group absolute" style={{ left, width, top: lanesTop, height: LANES.video, zIndex: moving ? 5 : sel ? 3 : 2 }}>
                <div
                  id={`tl-item-${it.id}`}
                  data-item={it.id}
              role="button"
                  tabIndex={0}
                  aria-label={label}
                  aria-pressed={sel}
                  aria-keyshortcuts="ArrowLeft ArrowRight Alt+ArrowLeft Alt+ArrowRight"
                  onPointerDown={(e) => onItemDown(e, it)}
                  onKeyDown={(e) => onItemKey(e, it)}
                  onFocus={(e) => e.currentTarget.matches(":focus-visible") && !store.getState().selection.includes(it.id) && store.getState().select([it.id])}
                  className={`absolute inset-0 rounded-md border-2 ${sel ? "border-amber" : "border-[color:var(--track-video)]"} ${moving ? "opacity-80 shadow-lg" : ""} ${main.locked ? "cursor-default" : "cursor-grab active:cursor-grabbing"}`}
                  style={{ background: "color-mix(in srgb, var(--track-video) 14%, transparent)" }}
                >
                  {width > 46 && (
                    <span className="absolute left-1.5 top-1 max-w-[calc(100%-12px)] truncate rounded bg-bay/80 px-1.5 text-xs font-medium leading-5 text-paper">
                      {i + 1} · {formatClock(itemDuration(it))}
                      {it.speed !== 1 ? ` · ${it.speed}×` : ""}
                      {styleNote(it) ? ` · ${styleNote(it)}` : ""}
                    </span>
                  )}
                </div>
                {!main.locked && (
                  <>
                    <TrimHandle edge="in" item={it} width={width} selected={sel} fps={fps} onPointerDown={(e) => onTrimDown(e, it, "in")} onKeyDown={(e) => onHandleKey(e, it, "in")} />
                    <TrimHandle edge="out" item={it} width={width} selected={sel} fps={fps} onPointerDown={(e) => onTrimDown(e, it, "out")} onKeyDown={(e) => onHandleKey(e, it, "out")} />
                  </>
                )}
              </div>
            );
          })}

          {/* Where a dragged clip will land */}
          {drag?.kind === "move" && drag.moving && (() => {
            const others = items.filter((i) => i.id !== drag.id);
            const t = drag.index < others.length ? others[drag.index].start : doc.duration;
            return <div aria-hidden className="pointer-events-none absolute w-0.5 bg-amber" style={{ left: x(t) - 1, top: lanesTop - 4, height: LANES.video + 8, zIndex: 6 }} />;
          })()}

          {/* Transition handles between clips */}
          {visible.map((it) => {
            const i = items.indexOf(it);
            const next = items[i + 1];
            if (!next || main.locked) return null;
            const tr = it.transitionOut;
            const at = tr ? next.start + tr.duration / 2 : next.start;
            const name = tr ? transitions.find((t) => t.id === tr.id)?.name ?? tr.id : null;
            const options = [
              { label: "No transition", onSelect: () => store.getState().edit("Removed a transition", (d) => setTransition(d, it.id, null)), checked: !tr },
              ...transitions.map((t) => ({
                label: t.name,
                checked: tr?.id === t.id,
                onSelect: () => store.getState().edit(`Added a ${t.name.toLowerCase()} transition`, (d) => setTransition(d, it.id, { id: t.id, duration: tr?.duration ?? TRANSITION_DEFAULT })),
              })),
            ];
            return (
              // On the top edge of the lane, clear of the trim handles in the middle.
              <div key={`tr-${it.id}`} className="absolute" style={{ left: x(at) - 11, top: lanesTop - 9, zIndex: 4 }}>
                <Menu
                  label={`Transition between pieces ${i + 1} and ${i + 2}`}
                  items={options}
                  trigger={(p) => (
                    <button
                      {...p}
                      type="button"
                      aria-label={name ? `${name} between pieces ${i + 1} and ${i + 2}. Change it` : `Add a transition between pieces ${i + 1} and ${i + 2}`}
                      title={name ?? "Add a transition"}
                      className={`flex h-[22px] w-[22px] items-center justify-center rounded-full border text-paper ${tr ? "border-amber bg-amber-fill text-amber-ink" : "border-control-edge bg-raised hover:bg-line"}`}
                      onPointerDown={(e) => e.stopPropagation()}
                    >
                      <ArrowLeftRight aria-hidden size={12} strokeWidth={2.25} />
                    </button>
                  )}
                />
              </div>
            );
          })}

          {/* Captions: the actual words, a box per caption */}
          <CaptionLane store={store} track={capt} captions={captions} top={capTop} height={LANES.captions} zoom={zoom}
            selected={selection.includes("captions")} viewLeft={view.left} viewWidth={view.width} />

          {/* The sound lane: drawn on the canvas; clicking it selects the clip above */}
          <div className="absolute inset-x-0" style={{ top: audTop, height: LANES.audio }} onPointerDown={(e) => {
            const t = timeAtClient(e.clientX);
            const it = items.find((i) => t >= i.start && t < itemEnd(i));
            if (it) store.getState().select([it.id]);
          }} />
          {/* Fade knobs on each piece's sound */}
          {!main.locked && visible.map((it) => {
            const width = itemDuration(it) * zoom;
            if (width < 30 || it.muted) return null;
            const sel = selection.includes(it.id);
            return (
              <div key={`fade-${it.id}`} className="group pointer-events-none absolute" style={{ left: x(it.start), width, top: audTop + 4, height: LANES.audio - 8, zIndex: 4 }}>
                <div className="pointer-events-auto">
                  <FadeKnob edge="in" seconds={it.fadeIn} max={itemDuration(it)} zoom={zoom} selected={sel}
                    onPointerDown={(e) => onFadeDown(e, it, "in")} onPointerMove={onMove} onPointerUp={onUp} onKeyDown={(e) => onFadeKey(e, it, "in")} />
                  <FadeKnob edge="out" seconds={it.fadeOut} max={itemDuration(it)} zoom={zoom} selected={sel}
                    onPointerDown={(e) => onFadeDown(e, it, "out")} onPointerMove={onMove} onPointerUp={onUp} onKeyDown={(e) => onFadeKey(e, it, "out")} />
                </div>
              </div>
            );
          })}

          {/* Music and sounds */}
          {soundLanes.map((l, n) => (
            <div key={l.key} className="absolute inset-x-0 border-t border-line/60" style={{ top: soundsTop + soundLanes.slice(0, n).reduce((a, x) => a + x.height, 0), height: l.height }}>
              <SoundLane store={store} engine={engine} doc={doc} entries={l.entries} top={0} height={l.height} zoom={zoom} fps={fps} selection={selection}
                viewLeft={view.left} viewWidth={view.width} infos={soundInfos} speech={speech} nameOf={soundName} speechKnown={hasSpeech} />
            </div>
          ))}

          {/* Snap line and playhead */}
          {snapLine !== null && <div aria-hidden className="pointer-events-none absolute w-px bg-amber" style={{ left: x(snapLine), top: 0, bottom: 0, zIndex: 7 }} />}
          <div ref={playhead} aria-hidden className="pointer-events-none absolute left-0 top-0 bottom-0" style={{ zIndex: 8 }}>
            <div className="absolute -left-[5px] top-0 h-0 w-0 border-x-[5px] border-t-[7px] border-x-transparent border-t-amber" />
            <div className="absolute left-0 top-0 bottom-0 w-px bg-amber" />
          </div>
          {trimming && (
            <div className="pointer-events-none absolute rounded bg-raised px-2 text-xs leading-6 text-paper shadow tabular-nums" style={{ left: x(itemEnd(trimming)) + 6, top: lanesTop + 4, zIndex: 9 }}>
              {formatClock(itemDuration(trimming))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const dbGain = (db: number) => Math.min(2, Math.pow(10, db / 20));

function LaneHead({
  height,
  color,
  name,
  advanced,
  narrow = false,
  onRename,
  children,
}: {
  height: number;
  color: string;
  name: string;
  advanced: boolean;
  narrow?: boolean;
  onRename?: (name: string) => void;
  children?: ReactNode;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const done = () => {
    if (editing !== null && editing.trim() && editing.trim() !== name) onRename?.(editing.trim().slice(0, 40));
    setEditing(null);
  };
  return (
    <div className={`flex items-center gap-1 border-b border-line ${narrow ? "px-1.5 text-[13px]" : "px-2"}`} style={{ height }}>
      <span aria-hidden className="h-3 w-1 shrink-0 rounded-full" style={{ background: color }} />
      {editing !== null ? (
        <input
          autoFocus
          aria-label="Track name"
          value={editing}
          maxLength={40}
          onChange={(e) => setEditing(e.target.value)}
          onBlur={done}
          onKeyDown={(e) => {
            if (e.key === "Enter") done();
            if (e.key === "Escape") setEditing(null);
          }}
          className="min-w-0 flex-1 rounded border border-control-edge bg-bay px-1 text-sm"
        />
      ) : advanced && onRename ? (
        <button type="button" className="min-w-0 flex-1 truncate text-left text-muted hover:text-paper" title="Rename the track" onClick={() => setEditing(name)}>
          {name}
        </button>
      ) : (
        <span className="min-w-0 flex-1 truncate text-muted">{name}</span>
      )}
      {advanced && children}
    </div>
  );
}

function TrimHandle({
  edge,
  item,
  width,
  selected,
  fps,
  onPointerDown,
  onKeyDown,
}: {
  edge: "in" | "out";
  item: VideoItem;
  /** The piece's width on screen: on a narrow piece the handles shrink, so its middle can still be clicked. */
  width: number;
  selected: boolean;
  fps: number;
  onPointerDown: (e: RPointerEvent<HTMLElement>) => void;
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => void;
}) {
  const value = edge === "in" ? item.sourceIn : item.sourceOut;
  const w = Math.max(3, Math.min(12, (width - 12) / 2)); // at least 12 px of the piece stays free to click
  return (
    <div
      role="slider"
      tabIndex={selected ? 0 : -1}
      aria-label={edge === "in" ? "Start of the piece" : "End of the piece"}
      aria-valuenow={Math.round(value * fps) / fps}
      aria-valuetext={`${formatClock(value)} in the video`}
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      className={`absolute top-0 z-10 h-full cursor-ew-resize touch-none focus-visible:outline-2 ${edge === "in" ? "left-0" : "right-0"} flex items-center justify-center`}
      style={{ width: w }}
    >
      <span aria-hidden className={`h-6 w-1 rounded-full ${selected ? "bg-amber" : "bg-paper/60 opacity-0 group-hover:opacity-100"}`} />
    </div>
  );
}

/** "held frame", "backwards", "look", "2 effects", for a piece's label on the timeline. */
function styleNote(it: VideoItem): string {
  const fx = (it.effects ?? []).filter((e) => e.enabled !== false).length;
  return [it.freeze ? "held frame" : "", it.reverse ? "backwards" : "", it.look ? "look" : "", fx ? `${fx} effect${fx === 1 ? "" : "s"}` : ""].filter(Boolean).join(", ");
}

/** Move a piece's start or end edge `by` seconds on the timeline (keyboard trimming). */
function trimEdgeBy(doc: Parameters<typeof trimAtTimeline>[0], id: string, edge: "in" | "out", by: number, durationOf: (it: VideoItem) => number): void {
  const it = mainTrack(doc).items.find((x) => x.id === id);
  if (it) trimAtTimeline(doc, id, edge, (edge === "in" ? it.start : itemEnd(it)) + by, durationOf(it));
}
