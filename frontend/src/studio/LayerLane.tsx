// A lane of text, stickers, pictures, shapes and progress bars on the timeline. Layers that overlap in time
// stack in rows. Drag a layer to move it in time, drag an edge to trim it; it snaps to the playhead, the cuts and
// the other layers (hold Alt to place it freely). Arrow keys move a focused layer a frame (a second with Shift),
// Alt + arrows trim its end (its start with Shift too).
import { useRef, useState, type KeyboardEvent, type PointerEvent as RPointerEvent } from "react";
import type { OverlayItem, OverlayTrack } from "./doc";
import { formatClock } from "./geometry";
import { layerLabel, moveLayerTo, overlayTracks, packRows, trimLayer } from "./overlay-ops";
import { snap, snapPoints } from "./ops";
import type { PreviewEngine } from "./preview/engine";
import type { EditorStore } from "./store";

export const ROW_H = 20;
export const MAX_ROWS = 5; // more layers at once than this share the lane's height
const SNAP_PX = 8;
const DRAG_PX = 3;

/** How tall a lane holding these layers is. */
export function laneHeight(items: OverlayItem[]): number {
  const rows = Math.max(1, ...[...packRows(items).values()].map((r) => r + 1));
  return 8 + Math.min(MAX_ROWS, rows) * ROW_H;
}

type Drag = { kind: "move" | "in" | "out"; id: string; x0: number; start: number; end: number; group: string; moved: boolean };

export default function LayerLane({ store, engine, items, tracks, top, height, zoom, fps, duration, selection, viewLeft, viewWidth }: {
  store: EditorStore; engine: PreviewEngine; items: OverlayItem[]; tracks: OverlayTrack[]; top: number; height: number; zoom: number; fps: number;
  duration: number; selection: string[]; viewLeft: number; viewWidth: number;
}) {
  const drag = useRef<Drag | null>(null);
  const [live, setLive] = useState<string | null>(null);
  const rows = packRows(items);
  const nRows = Math.max(1, ...[...rows.values()].map((r) => r + 1));
  const rowH = Math.min(ROW_H, (height - 8) / nRows);
  const lockedIds = new Set(tracks.filter((t) => t.locked).flatMap((t) => t.items.map((i) => i.id)));

  const candidates = (except: string) => {
    const doc = store.getState().doc;
    const out = snapPoints(doc, engine.time);
    for (const it of overlayTracks(doc).flatMap((t) => t.items)) if (it.id !== except) out.push(it.start, it.start + it.duration);
    return out;
  };

  const down = (e: RPointerEvent<HTMLElement>, it: OverlayItem, kind: Drag["kind"]) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    const sel = store.getState().selection;
    if (e.shiftKey && kind === "move") store.getState().select(sel.includes(it.id) ? sel.filter((s) => s !== it.id) : [...sel.filter((s) => s !== "captions"), it.id]);
    else if (!sel.includes(it.id) || sel.length > 1) store.getState().select([it.id]);
    if (lockedIds.has(it.id)) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { kind, id: it.id, x0: e.clientX, start: it.start, end: it.start + it.duration, group: `layer-${kind}-${it.id}-${e.timeStamp}`, moved: false };
  };

  const move = (e: RPointerEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    e.stopPropagation();
    if (!d.moved && Math.abs(e.clientX - d.x0) < DRAG_PX) return;
    d.moved = true;
    setLive(d.id);
    const dt = (e.clientX - d.x0) / zoom;
    const threshold = SNAP_PX / zoom;
    const others = candidates(d.id);
    const free = e.altKey;
    let line: number | null = null;
    if (d.kind === "move") {
      const len = d.end - d.start;
      let s = d.start + dt;
      if (!free) {
        const a = snap(s, others, threshold);
        const b = snap(s + len, others, threshold);
        if (a.to !== null && (b.to === null || Math.abs(a.t - s) <= Math.abs(b.t - (s + len)))) {
          s = a.t;
          line = a.to;
        } else if (b.to !== null) {
          s = b.t - len;
          line = b.to;
        }
      }
      if (line === null) s = Math.round(s * fps) / fps;
      store.getState().edit("Moved a layer in time", (doc) => moveLayerTo(doc, d.id, s), d.group);
    } else {
      let t = (d.kind === "in" ? d.start : d.end) + dt;
      if (!free) {
        const sn = snap(t, others, threshold);
        t = sn.t;
        line = sn.to;
      }
      if (line === null) t = Math.round(t * fps) / fps;
      const edge = d.kind;
      store.getState().edit(edge === "in" ? "Trimmed the start of a layer" : "Trimmed the end of a layer", (doc) => trimLayer(doc, d.id, edge, t), d.group);
    }
    store.getState().set({ snapLine: line });
  };

  const up = () => {
    if (drag.current?.moved) store.getState().endGroup();
    drag.current = null;
    setLive(null);
    store.getState().set({ snapLine: null });
  };

  const key = (e: KeyboardEvent<HTMLElement>, it: OverlayItem) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      store.getState().select([it.id]);
      return;
    }
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation(); // the arrows move it in time here, not on the picture
    if (lockedIds.has(it.id)) return;
    store.getState().select([it.id]);
    const step = (e.shiftKey && !e.altKey ? 1 : 1 / fps) * (e.key === "ArrowLeft" ? -1 : 1);
    if (e.altKey) {
      const edge = e.shiftKey ? "in" : "out";
      store.getState().edit(edge === "in" ? "Trimmed the start of a layer" : "Trimmed the end of a layer",
        (doc) => trimLayer(doc, it.id, edge, (edge === "in" ? it.start : it.start + it.duration) + step), `key-trim-${it.id}-${edge}`);
    } else {
      store.getState().edit("Moved a layer in time", (doc) => moveLayerTo(doc, it.id, it.start + step), `key-move-${it.id}`);
    }
  };

  return (
    <div className="absolute inset-x-0" style={{ top, height }}>
      {items.length === 0 && (
        <span className="absolute left-2 top-0 text-xs leading-7 text-muted">Text and stickers you add show here.</span>
      )}
      {items.filter((it) => (it.start + it.duration) * zoom >= viewLeft - 40 && it.start * zoom <= viewLeft + viewWidth + 40).map((it) => {
        const sel = selection.includes(it.id);
        const row = Math.min(rows.get(it.id) ?? 0, nRows - 1);
        const left = it.start * zoom;
        const width = Math.max(6, Math.min(it.duration, duration - it.start) * zoom);
        const color = it.type === "text" ? "var(--track-text)" : "var(--track-stickers)";
        const locked = lockedIds.has(it.id);
        const label = layerLabel(it);
        return (
          <div key={it.id} className="group absolute" style={{ left, width, top: 4 + row * rowH, height: rowH - 3, zIndex: sel ? 3 : 2 }}>
            <div
              id={`tl-layer-${it.id}`}
              data-item={it.id}
              role="button"
              tabIndex={0}
              aria-pressed={sel}
              aria-label={`${it.type === "text" ? "Text" : it.type === "sticker" ? "Sticker" : it.type === "image" ? "Picture" : it.type === "shape" ? "Shape" : "Progress bar"} “${label}”, from ${formatClock(it.start)} for ${formatClock(it.duration)}`}
              aria-keyshortcuts="ArrowLeft ArrowRight Alt+ArrowLeft Alt+ArrowRight"
              onPointerDown={(e) => down(e, it, "move")}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={up}
              onKeyDown={(e) => key(e, it)}
              className={`absolute inset-0 flex items-center overflow-hidden rounded border-2 px-1.5 text-xs font-medium ${sel ? "border-amber" : ""} ${locked ? "cursor-default" : "cursor-grab active:cursor-grabbing"} ${live === it.id ? "shadow-lg" : ""}`}
              style={{ borderColor: sel ? undefined : color, background: `color-mix(in srgb, ${color} 22%, transparent)` }}
            >
              {width > 28 && <span className="truncate">{label}</span>}
            </div>
            {!locked && width > 14 && (
              <>
                <span aria-hidden className="absolute left-0 top-0 z-10 h-full w-2 cursor-ew-resize touch-none" onPointerDown={(e) => down(e, it, "in")} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
                <span aria-hidden className="absolute right-0 top-0 z-10 h-full w-2 cursor-ew-resize touch-none" onPointerDown={(e) => down(e, it, "out")} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}
