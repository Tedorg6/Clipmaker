// The insets (picture in picture) on the timeline: one row per inset track, shown only when there are insets.
// Drag an inset to move it in time, drag an edge to trim it; it snaps to the playhead, the cuts and the other
// insets (hold Alt to place it freely). Arrow keys move a focused inset a frame (a second with Shift), Alt + arrows
// trim its end (its start with Shift too).
import { useRef, useState, type KeyboardEvent, type PointerEvent as RPointerEvent } from "react";
import { itemDuration, itemEnd, type VideoItem } from "./doc";
import { formatClock } from "./geometry";
import { insetItems, moveInset, trimInset } from "./motion-ops";
import { snap, snapPoints } from "./ops";
import type { PreviewEngine } from "./preview/engine";
import type { EditorStore } from "./store";

export const INSET_ROW_H = 22;
const SNAP_PX = 8;
const DRAG_PX = 3;

/** How tall the lane is: nothing without insets. */
export function insetLaneHeight(rows: number): number {
  return rows ? 8 + Math.min(3, rows) * INSET_ROW_H : 0;
}

type Drag = { kind: "move" | "in" | "out"; id: string; x0: number; start: number; end: number; group: string; moved: boolean };

export default function InsetLane({ store, engine, entries, rows, height, zoom, fps, selection, durationOf, name }: {
  store: EditorStore; engine: PreviewEngine; entries: { item: VideoItem; row: number; locked: boolean }[]; rows: number; height: number;
  zoom: number; fps: number; selection: string[]; durationOf: (it: VideoItem) => number; name: (it: VideoItem) => string;
}) {
  const drag = useRef<Drag | null>(null);
  const [live, setLive] = useState<string | null>(null);
  const rowH = Math.min(INSET_ROW_H, (height - 8) / Math.max(1, rows));

  const candidates = (except: string) => {
    const doc = store.getState().doc;
    const out = snapPoints(doc, engine.time);
    for (const { item } of insetItems(doc)) if (item.id !== except) out.push(item.start, itemEnd(item));
    return out;
  };

  const down = (e: RPointerEvent<HTMLElement>, it: VideoItem, locked: boolean, kind: Drag["kind"]) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    store.getState().select([it.id]);
    if (locked) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { kind, id: it.id, x0: e.clientX, start: it.start, end: itemEnd(it), group: `inset-${kind}-${it.id}-${e.timeStamp}`, moved: false };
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
    let line: number | null = null;
    if (d.kind === "move") {
      const len = d.end - d.start;
      let s = d.start + dt;
      if (!e.altKey) {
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
      store.getState().edit("Moved an inset in time", (doc) => moveInset(doc, d.id, s), d.group);
    } else {
      let t = (d.kind === "in" ? d.start : d.end) + dt;
      if (!e.altKey) {
        const sn = snap(t, others, threshold);
        t = sn.t;
        line = sn.to;
      }
      if (line === null) t = Math.round(t * fps) / fps;
      const edge = d.kind;
      const it = entries.find((x) => x.item.id === d.id)?.item;
      if (!it) return;
      store.getState().edit(edge === "in" ? "Trimmed the start of an inset" : "Trimmed the end of an inset", (doc) => trimInset(doc, d.id, edge, t, durationOf(it)), d.group);
    }
    store.getState().set({ snapLine: line });
  };

  const up = () => {
    if (drag.current?.moved) store.getState().endGroup();
    drag.current = null;
    setLive(null);
    store.getState().set({ snapLine: null });
  };

  const key = (e: KeyboardEvent<HTMLElement>, it: VideoItem, locked: boolean) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      store.getState().select([it.id]);
      return;
    }
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    if (locked) return;
    store.getState().select([it.id]);
    const step = (e.shiftKey && !e.altKey ? 1 : 1 / fps) * (e.key === "ArrowLeft" ? -1 : 1);
    if (e.altKey) {
      const edge = e.shiftKey ? "in" : "out";
      store.getState().edit(edge === "in" ? "Trimmed the start of an inset" : "Trimmed the end of an inset",
        (doc) => trimInset(doc, it.id, edge, (edge === "in" ? it.start : itemEnd(it)) + step, durationOf(it)), `key-trim-${it.id}-${edge}`);
    } else {
      store.getState().edit("Moved an inset in time", (doc) => moveInset(doc, it.id, it.start + step), `key-move-${it.id}`);
    }
  };

  return (
    <div className="absolute inset-x-0" style={{ top: 0, height }}>
      {entries.map(({ item: it, row, locked }) => {
        const sel = selection.includes(it.id);
        const left = it.start * zoom;
        const width = Math.max(6, itemDuration(it) * zoom);
        const label = name(it);
        return (
          <div key={it.id} className="group absolute" style={{ left, width, top: 4 + Math.min(row, 2) * rowH, height: rowH - 3, zIndex: sel ? 3 : 2 }}>
            <div
              id={`tl-inset-${it.id}`}
              data-item={it.id}
              role="button"
              tabIndex={0}
              aria-pressed={sel}
              aria-label={`Inset, ${label}, from ${formatClock(it.start)} for ${formatClock(itemDuration(it))}`}
              aria-keyshortcuts="ArrowLeft ArrowRight Alt+ArrowLeft Alt+ArrowRight"
              onPointerDown={(e) => down(e, it, locked, "move")}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={up}
              onKeyDown={(e) => key(e, it, locked)}
              className={`absolute inset-0 flex items-center overflow-hidden rounded border-2 px-1.5 text-xs font-medium ${sel ? "border-amber" : "border-[color:var(--track-video)]"} ${locked ? "cursor-default" : "cursor-grab active:cursor-grabbing"} ${live === it.id ? "shadow-lg" : ""}`}
              style={{ background: "color-mix(in srgb, var(--track-video) 22%, transparent)" }}
            >
              {width > 28 && <span className="truncate">{label}</span>}
            </div>
            {!locked && width > 14 && (
              <>
                <span aria-hidden className="absolute left-0 top-0 z-10 h-full w-2 cursor-ew-resize touch-none" onPointerDown={(e) => down(e, it, locked, "in")} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
                <span aria-hidden className="absolute right-0 top-0 z-10 h-full w-2 cursor-ew-resize touch-none" onPointerDown={(e) => down(e, it, locked, "out")} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}
