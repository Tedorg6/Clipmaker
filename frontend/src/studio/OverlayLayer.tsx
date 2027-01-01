// Text, stickers, pictures, shapes and progress bars on the preview, and the handles to change them.
//
// Two canvases follow every frame the video draws: one under the captions (the layers, in the export's order)
// and one over them (the emoji above captions, which the export also draws last). On top sits the selected
// layer's frame: drag inside it to move, a corner to scale, the round handle to turn. Lines show when the
// layer lines up with the middle of the picture or with another layer. Double-click a text to type in place.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import type { CaptionLayout } from "../api/client";
import { bank } from "./assets";
import { itemDuration, type Doc, type OverlayItem, type OverlayTrack, type TextItem, type VideoItem } from "./doc";
import { channelAt, findVideo, insetItems, setChannel, type Placed } from "./motion-ops";
import { boxOf, drawCaptionEmoji, drawOverlays, insetBoxOf, inside, itemsInOrder, type Box, type Env } from "./overlay-draw";
import { findLayer, updateLayer } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import { shownDoc, useEditor, type EditorStore } from "./store";

const SNAP_PX = 6; // screen pixels
const HANDLE = 12;

type Drag =
  | { kind: "scale"; id: string; d0: number; s0: number; cx: number; cy: number; group: string }
  | { kind: "turn"; id: string; a0: number; r0: number; cx: number; cy: number; group: string };

/** The two drawing canvases. */
export function OverlayCanvases({ store, engine, env, width, height, captions, extra }: {
  store: EditorStore; engine: PreviewEngine; env: Env; width: number; height: number; captions: CaptionLayout | null;
  /** Layers the server adds at export (the second caption language), drawn on top; not part of the edit. */
  extra?: OverlayTrack | null;
}) {
  const under = useRef<HTMLCanvasElement>(null);
  const over = useRef<HTMLCanvasElement>(null);
  const capRef = useRef(captions);
  capRef.current = captions;
  const envRef = useRef(env);
  envRef.current = env;
  const extraRef = useRef(extra);
  extraRef.current = extra;

  const draw = useCallback((t: number) => {
    const a = under.current;
    const b = over.current;
    if (!a || !b) return;
    const edited = shownDoc(store.getState());
    const doc = extraRef.current ? { ...edited, tracks: [...edited.tracks, extraRef.current] } : edited;
    const k = a.width / doc.canvas.width;
    drawOverlays(a.getContext("2d")!, doc, t, { ...envRef.current, video: (id) => engine.insetVideo(id) }, k);
    drawCaptionEmoji(b.getContext("2d")!, doc, capRef.current, t, envRef.current, k);
  }, [store, engine]);

  useLayoutEffect(() => {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    for (const c of [under.current, over.current]) {
      if (!c) continue;
      c.width = Math.max(1, Math.round(width * dpr));
      c.height = Math.max(1, Math.round(height * dpr));
    }
    draw(engine.time);
  }, [width, height, engine, draw]);

  useEffect(() => engine.onFrame(draw), [engine, draw]);
  useEffect(() => bank.onChange(() => draw(engine.time)), [engine, draw]);
  useEffect(() => draw(engine.time), [captions, env, engine, draw, extra]);

  return (
    <>
      <canvas ref={under} aria-hidden data-layer="overlays" className="pointer-events-none absolute inset-0 h-full w-full" />
      <OverCaptions canvas={over} />
    </>
  );
}

/** Kept separate so the caller can put it above the captions. */
function OverCaptions({ canvas }: { canvas: React.RefObject<HTMLCanvasElement | null> }) {
  return <canvas ref={canvas} aria-hidden className="pointer-events-none absolute inset-0 z-[2] h-full w-full" />;
}

/** The topmost layer under a point (clip pixels) at time `t`. */
export function layerAt(doc: Doc, env: Env, t: number, x: number, y: number, slack: number): string | null {
  const items = itemsInOrder(doc);
  for (let i = items.length - 1; i >= 0; i--) {
    const it = items[i];
    const f = findLayer(doc, it.id);
    if (!f || f.track.locked) continue;
    const b = boxOf(it, doc, env, t);
    if (b && inside(b, x, y, slack)) return it.id;
  }
  return null;
}

export type Guide = { x?: number; y?: number };

/** Moving a layer by dragging it (started from the preview, which handles the pointer). */
export type MoveDrag = { id: string; x0: number; y0: number; tx: number; ty: number; box: Box; group: string };

export function beginMove(doc: Doc, env: Env, t: number, id: string, x: number, y: number, stamp: number): MoveDrag | null {
  const f = findLayer(doc, id);
  const v = f ? null : findVideo(doc, id);
  const target = f ?? (v && !v.track.main ? v : null);
  if (!target || target.track.locked) return null;
  const box = f ? boxOf(f.item, doc, env, t, true) : insetBoxOf(v!.item, doc, env, t, true);
  if (!box || !box.movable) return null;
  const it = target.item as Placed;
  return { id, x0: x, y0: y, tx: channelAt(it, "x", t), ty: channelAt(it, "y", t), box, group: `move-${id}-${stamp}` };
}

/** Move to the pointer (clip pixels), lining up with the middle of the picture or of another layer showing
 * now (hold Alt to place freely). Returns the guides to show. */
export function dragMove(store: EditorStore, env: Env, t: number, d: MoveDrag, x: number, y: number, free: boolean, k: number): Guide[] {
  const doc = store.getState().doc;
  const W = doc.canvas.width;
  const H = doc.canvas.height;
  let dx = x - d.x0;
  let dy = y - d.y0;
  const snap = SNAP_PX / k;
  const xs = [W / 2];
  const ys = [H / 2];
  for (const other of itemsInOrder(doc)) {
    if (other.id === d.id) continue;
    const b = boxOf(other, doc, env, t);
    if (b && b.movable) {
      xs.push(b.cx);
      ys.push(b.cy);
    }
  }
  const g: Guide[] = [];
  const cx = d.box.cx + dx;
  const cy = d.box.cy + dy;
  const nx = xs.reduce((best, v) => (Math.abs(v - cx) < Math.abs(best - cx) ? v : best), Infinity);
  const ny = ys.reduce((best, v) => (Math.abs(v - cy) < Math.abs(best - cy) ? v : best), Infinity);
  if (!free && Math.abs(nx - cx) <= snap) {
    dx += nx - cx;
    g.push({ x: nx });
  }
  if (!free && Math.abs(ny - cy) <= snap) {
    dy += ny - cy;
    g.push({ y: ny });
  }
  const nxv = Math.round(Math.min(1.2, Math.max(-0.2, d.tx + dx / W)) * 1e5) / 1e5;
  const nyv = Math.round(Math.min(1.2, Math.max(-0.2, d.ty + dy / H)) * 1e5) / 1e5;
  const fps = doc.canvas.fps;
  store.getState().edit(findLayer(doc, d.id) ? "Moved a layer" : "Moved an inset", (doc2) => {
    const f = findLayer(doc2, d.id) ?? findVideo(doc2, d.id);
    if (!f) return;
    setChannel(f.item as Placed, "x", nxv, t, fps);
    setChannel(f.item as Placed, "y", nyv, t, fps);
  }, d.group);
  return g;
}

/** The selected layer's frame and handles, the guides, and typing in place. */
export function LayerChrome({ store, engine, env, width, editing, setEditing, guides }: {
  store: EditorStore; engine: PreviewEngine; env: Env; width: number;
  editing: string | null; setEditing: (id: string | null) => void; guides: Guide[];
}) {
  const doc = useEditor(store, shownDoc);
  const selection = useEditor(store, (s) => s.selection);
  const [t, setT] = useState(engine.time);
  const drag = useRef<Drag | null>(null);
  useEffect(() => engine.onFrame((time) => setT(time)), [engine]);
  useEffect(() => bank.onChange(() => setT(engine.time + 0)), [engine]);

  const id = selection.length === 1 ? selection[0] : null;
  const layer = id ? findLayer(doc, id) : null;
  const vid = !layer && id ? findVideo(doc, id) : null;
  const inset = vid && !vid.track.main ? vid : null;
  const found = layer ?? inset;
  if (!found) return null;
  const item: OverlayItem | VideoItem = found.item;
  const W = doc.canvas.width;
  const k = width / W;
  const box = layer ? boxOf(layer.item, doc, env, t, true) : insetBoxOf(inset!.item, doc, env, t, true);
  if (!box) return null;
  const visible = t >= item.start && t < item.start + (layer ? layer.item.duration : itemDuration(inset!.item));
  const locked = found.track.locked;
  const what = layer ? "a layer" : "an inset";
  const fps = doc.canvas.fps;
  /** A value at the playhead: on a channel with keys, the key there. */
  const change = (label: string, ch: "scale" | "rotation", v: number, group: string) =>
    store.getState().edit(label, (doc2) => {
      const f = findLayer(doc2, item.id) ?? findVideo(doc2, item.id);
      if (f) setChannel(f.item as Placed, ch, v, t, fps);
    }, group);

  const toClip = (e: { clientX: number; clientY: number }, el: Element) => clipPoint(doc, e, el.closest("[data-preview-frame]") as HTMLElement);

  const start = (kind: Drag["kind"], e: RPointerEvent<HTMLElement>) => {
    if (e.button !== 0 || locked) return;
    e.stopPropagation();
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    engine.pause();
    const [x, y] = toClip(e, e.currentTarget);
    const group = `${kind}-${item.id}-${e.timeStamp}`;
    if (kind === "scale") drag.current = { kind, id: item.id, d0: Math.max(4, Math.hypot(x - box.cx, y - box.cy)), s0: channelAt(item as Placed, "scale", t), cx: box.cx, cy: box.cy, group };
    else drag.current = { kind, id: item.id, a0: Math.atan2(y - box.cy, x - box.cx), r0: channelAt(item as Placed, "rotation", t), cx: box.cx, cy: box.cy, group };
  };

  const move = (e: RPointerEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    const [x, y] = toClip(e, e.currentTarget);
    if (d.kind === "scale") {
      const s = Math.min(20, Math.max(0.05, (d.s0 * Math.hypot(x - d.cx, y - d.cy)) / d.d0));
      change(`Resized ${what}`, "scale", Math.round(s * 1000) / 1000, d.group);
    } else {
      let r = d.r0 + ((Math.atan2(y - d.cy, x - d.cx) - d.a0) * 180) / Math.PI;
      r = ((((r + 180) % 360) + 360) % 360) - 180;
      const near = Math.round(r / 45) * 45;
      if (!e.altKey && Math.abs(r - near) < 3) r = near; // settles on straight and diagonal
      if (e.shiftKey) r = Math.round(r / 15) * 15;
      change(`Turned ${what}`, "rotation", Math.round(r * 10) / 10, d.group);
    }
  };

  const end = () => {
    if (drag.current) store.getState().endGroup();
    drag.current = null;
  };

  const left = box.cx * k;
  const top = box.cy * k;
  const bw = Math.max(16, box.w * k);
  const bh = Math.max(16, box.h * k);
  const corners: [number, number, string][] = [[-1, -1, "nwse-resize"], [1, -1, "nesw-resize"], [1, 1, "nwse-resize"], [-1, 1, "nesw-resize"]];

  return (
    <div className="pointer-events-none absolute inset-0 z-[3]">
      {guides.map((g, i) => (
        <div key={i} aria-hidden className="absolute bg-amber" style={g.x !== undefined ? { left: g.x * k, top: 0, bottom: 0, width: 1 } : { top: (g.y ?? 0) * k, left: 0, right: 0, height: 1 }} />
      ))}
      <div
        className="absolute"
        style={{ left, top, width: bw, height: bh, transform: `translate(-50%, -50%) rotate(${box.rot}deg)` }}
      >
        <div aria-hidden className={`absolute inset-0 rounded-sm border-2 ${visible ? "border-amber" : "border-dashed border-amber/70"}`} />
        {box.movable && !locked && editing !== item.id && (
          <>
            {corners.map(([sx, sy, cursor], i) => (
              <span
                key={i}
                aria-hidden
                className="pointer-events-auto absolute rounded-sm border-2 border-amber bg-paper"
                style={{ width: HANDLE, height: HANDLE, left: `calc(${(sx + 1) * 50}% - ${HANDLE / 2}px)`, top: `calc(${(sy + 1) * 50}% - ${HANDLE / 2}px)`, cursor }}
                onPointerDown={(e) => start("scale", e)}
                onPointerMove={move}
                onPointerUp={end}
                onPointerCancel={end}
              />
            ))}
            <span aria-hidden className="absolute left-1/2 w-0.5 -translate-x-1/2 bg-amber" style={{ top: -22, height: 22 }} />
            <span
              aria-hidden
              title="Drag to turn"
              className="pointer-events-auto absolute left-1/2 -translate-x-1/2 cursor-grab rounded-full border-2 border-amber bg-paper"
              style={{ top: -22 - HANDLE, width: HANDLE + 2, height: HANDLE + 2 }}
              onPointerDown={(e) => start("turn", e)}
              onPointerMove={move}
              onPointerUp={end}
              onPointerCancel={end}
            />
          </>
        )}
      </div>
      {editing === item.id && item.type === "text" && (
        <InlineText store={store} item={item} left={left} top={top} width={bw} height={bh} rot={box.rot} onDone={() => setEditing(null)} />
      )}
    </div>
  );
}

function InlineText({ store, item, left, top, width, height, rot, onDone }: {
  store: EditorStore; item: TextItem; left: number; top: number; width: number; height: number; rot: number; onDone: () => void;
}) {
  const [value, setValue] = useState(item.text);
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);
  const commit = () => {
    const v = value.replace(/\r/g, "").slice(0, 500);
    if (v.trim() && v !== item.text) store.getState().edit("Changed a text", (d) => updateLayer<TextItem>(d, item.id, (it) => void (it.text = v)));
    onDone();
  };
  return (
    <textarea
      ref={ref}
      aria-label="Text"
      value={value}
      onChange={(e) => setValue(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Escape") onDone();
        else if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          commit();
        }
      }}
      className="pointer-events-auto absolute resize-none rounded-md border-2 border-amber bg-bay/95 p-2 text-center text-base leading-snug text-ink shadow-lg"
      style={{ left, top, width: Math.max(180, width), height: Math.max(64, height), transform: `translate(-50%, -50%) rotate(${rot}deg)` }}
    />
  );
}

/** For the preview's pointer handling: the layer a click lands on, so it can be selected and dragged. */
/** The inset video under a point (clip pixels): the selected one first, then the top one. */
export function insetAt(doc: Doc, env: Env, t: number, x: number, y: number, slack: number, selected: string | null): string | null {
  const all = insetItems(doc).filter(({ track }) => !track.locked && !track.hidden);
  const sel = all.find(({ item }) => item.id === selected);
  for (const { item } of sel ? [sel, ...all.reverse()] : all.reverse()) {
    const b = insetBoxOf(item, doc, env, t);
    if (b && inside(b, x, y, slack)) return item.id;
  }
  return null;
}

export function hitLayer(store: EditorStore, engine: PreviewEngine, env: Env, e: { clientX: number; clientY: number }, frame: HTMLElement): OverlayItem | null {
  const doc = store.getState().doc;
  const r = frame.getBoundingClientRect();
  const x = ((e.clientX - r.left) / r.width) * doc.canvas.width;
  const y = ((e.clientY - r.top) / r.height) * doc.canvas.height;
  const slack = 6 * (doc.canvas.width / r.width);
  const sel = store.getState().selection;
  if (sel.length === 1) {
    const f = findLayer(doc, sel[0]);
    const b = f && !f.track.locked ? boxOf(f.item, doc, env, engine.time, true) : null;
    if (f && b && inside(b, x, y, slack)) return f.item;
  }
  const id = layerAt(doc, env, engine.time, x, y, slack);
  return id ? findLayer(doc, id)?.item ?? null : null;
}

/** A pointer position in clip pixels. */
export function clipPoint(doc: Doc, e: { clientX: number; clientY: number }, frame: HTMLElement): [number, number] {
  const r = frame.getBoundingClientRect();
  return [((e.clientX - r.left) / r.width) * doc.canvas.width, ((e.clientY - r.top) / r.height) * doc.canvas.height];
}
