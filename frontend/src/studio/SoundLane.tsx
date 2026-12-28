// The music and sounds on the timeline: songs, sound effects and sound detached from a piece, in rows where
// they overlap. Waveforms, fades, beats and where the music gets quieter under speech are drawn on one canvas;
// the items are boxes on top. Drag a box to move it, an edge to trim it, the round knob in a top corner to fade it
// in or out; it snaps to the playhead, the cuts, the beats and the other sounds (hold Alt to place it freely).
// Arrow keys move a focused sound a frame (a second with Shift), Alt + arrows trim its end (its start with Shift).
// Sounds dragged from the Sounds drawer drop here, at the time under the pointer.
import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent, type PointerEvent as RPointerEvent } from "react";
import { duckGain, fadeGain, type Segment } from "./audio";
import { soundDuration, type AudioItem, type AudioTrack, type Doc } from "./doc";
import { formatClock } from "./geometry";
import { snap, snapPoints } from "./ops";
import type { PreviewEngine } from "./preview/engine";
import type { SoundInfo } from "./sources";
import { addMusic, addSound, itemBeats, moveSound, setFade, soundRows, trimSound } from "./sound-ops";
import type { EditorStore } from "./store";
import { token } from "../theme";

export const SOUND_ROW = 30;
const SLIM_ROW = 22; // from the third row on, rows are slimmer, so the timeline grows only a little
const MAX_ROWS = 4;
const SNAP_PX = 8;
const DRAG_PX = 3;
export const SOUND_DRAG_TYPE = "application/x-clipmaker-sound";
export type SoundDrop = { builtin: string; duration: number } | { libraryId: number; duration: number; music: boolean };

export function soundLaneHeight(items: AudioItem[]): number {
  const rows = Math.min(MAX_ROWS, Math.max(1, ...[...soundRows(items).values()].map((r) => r + 1)));
  return 8 + rows * (rows <= 2 ? SOUND_ROW : SLIM_ROW);
}

type Entry = { item: AudioItem; track: AudioTrack };
type Drag = { kind: "move" | "in" | "out" | "fadeIn" | "fadeOut"; id: string; x0: number; start: number; end: number; group: string; moved: boolean };

const ROLE_COLOR: Record<string, string> = { music: "var(--track-music)", effects: "var(--track-sfx)", voice: "var(--track-audio)" };

export default function SoundLane({ store, engine, doc, entries, top, height, zoom, fps, selection, viewLeft, viewWidth, infos, speech, nameOf, speechKnown }: {
  store: EditorStore; engine: PreviewEngine; doc: Doc; entries: Entry[]; top: number; height: number; zoom: number; fps: number; selection: string[];
  viewLeft: number; viewWidth: number; infos: Map<string, SoundInfo>; speech: Segment[]; nameOf: (it: AudioItem) => string; speechKnown: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const drag = useRef<Drag | null>(null);
  const [live, setLive] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<number | null>(null);
  const items = entries.map((e) => e.item);
  const rows = soundRows(items);
  const nRows = Math.max(1, ...[...rows.values()].map((r) => r + 1));
  const rowH = Math.min(SOUND_ROW, (height - 8) / nRows);
  const locked = new Set(entries.filter((e) => e.track.locked).map((e) => e.item.id));
  const fileLength = (it: AudioItem) => infos.get(it.assetId)?.duration ?? it.sourceOut;
  const visible = entries.filter(({ item: it }) => (it.start + soundDuration(it)) * zoom >= viewLeft - 40 && it.start * zoom <= viewLeft + viewWidth + 40);
  const [themeTick, setThemeTick] = useState(0);
  useEffect(() => {
    const mo = new MutationObserver(() => setThemeTick((n) => n + 1));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);

  // --- the canvas: waveforms, fades, the dip under speech, beats -----------------------------------------------
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(viewWidth * dpr);
    c.height = Math.round(height * dpr);
    const ctx = c.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, viewWidth, height);
    const ink = token("--paper");
    for (const { item: it, track } of visible) {
      const info = infos.get(it.assetId);
      const row = Math.min(rows.get(it.id) ?? 0, nRows - 1);
      const y0 = 4 + row * rowH + 1;
      const h = rowH - 5;
      const dur = soundDuration(it);
      const left = it.start * zoom - viewLeft;
      const width = dur * zoom;
      const color = token(track.role === "music" ? "--track-music" : track.role === "effects" ? "--track-sfx" : "--track-audio");
      ctx.save();
      ctx.beginPath();
      ctx.rect(left + 1, y0, width - 2, h);
      ctx.clip();
      ctx.globalAlpha = it.muted || track.muted ? 0.35 : 0.9;
      ctx.fillStyle = color;
      const mid = y0 + h / 2;
      const unit = it.sourceOut - it.sourceIn;
      const from = Math.max(Math.floor(left), 0);
      const to = Math.min(left + width, viewWidth);
      const vol = Math.min(2, Math.pow(10, it.volumeDb / 20));
      for (let px = from; px < to; px++) {
        const t = (px - left) / zoom; // seconds into the item
        let g = vol * fadeGain(t, dur, it.fadeIn, it.fadeOut);
        if (it.duck.enabled) g *= duckGain(it.start + t, speech, it.duck.amountDb);
        let peak = 0.25;
        if (info && info.peaks.length) {
          const s0 = (t * it.speed) % (it.loop ? unit : Infinity);
          const s1 = s0 + it.speed / zoom;
          peak = 0;
          for (let k = Math.floor((it.sourceIn + s0) / info.step); k <= Math.floor((it.sourceIn + s1) / info.step) && k < info.peaks.length; k++) peak = Math.max(peak, info.peaks[k] ?? 0);
        }
        // On a decibel scale (-42 to 0 dB), so quiet music lowered under speech still shows its shape.
        const level = peak * g;
        const bar = Math.max(1, (h - 2) * Math.max(0, Math.min(1, 1 + (20 * Math.log10(Math.max(level, 1e-5))) / 42)));
        ctx.fillRect(px, mid - bar / 2, 1, bar);
      }
      // The level line: fades and getting quieter under speech, as the export applies them.
      if (it.fadeIn > 0 || it.fadeOut > 0 || it.duck.enabled) {
        ctx.globalAlpha = 0.9;
        ctx.strokeStyle = ink;
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        const range = Math.max(6, -it.duck.amountDb);
        for (let px = from; px <= to; px += 2) {
          const t = (px - left) / zoom;
          let db = 20 * Math.log10(Math.max(1e-4, fadeGain(t, dur, it.fadeIn, it.fadeOut)));
          if (it.duck.enabled) db += 20 * Math.log10(duckGain(it.start + t, speech, it.duck.amountDb));
          const yy = y0 + 2 + Math.min(1, -db / (range * 1.6)) * (h - 4);
          if (px === from) ctx.moveTo(px, yy);
          else ctx.lineTo(px, yy);
        }
        ctx.stroke();
      }
      // Beats: small ticks along the bottom.
      if (info?.beats.length && rowH >= 18) {
        ctx.globalAlpha = 0.8;
        ctx.fillStyle = ink;
        let last = -99;
        for (const b of itemBeats(it, info.beats)) {
          const px = b * zoom - viewLeft;
          if (px < from - 1 || px > to + 1 || px - last < 4) continue;
          last = px;
          ctx.fillRect(Math.round(px), y0 + h - 5, 1, 4);
        }
      }
      ctx.restore();
    }
  }, [visible, infos, zoom, viewLeft, viewWidth, height, rowH, nRows, rows, speech, themeTick]); // eslint-disable-line react-hooks/exhaustive-deps

  // --- pointer -------------------------------------------------------------------------------------------------
  const candidates = (except: string) => {
    const s = store.getState();
    const out = [...snapPoints(s.doc, engine.time), ...s.beats];
    for (const e of entries) if (e.item.id !== except) out.push(e.item.start, e.item.start + soundDuration(e.item));
    return out;
  };

  const down = (e: RPointerEvent<HTMLElement>, it: AudioItem, kind: Drag["kind"]) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    const sel = store.getState().selection;
    if (e.shiftKey && kind === "move") store.getState().select(sel.includes(it.id) ? sel.filter((s) => s !== it.id) : [...sel.filter((s) => s !== "captions"), it.id]);
    else if (!sel.includes(it.id) || sel.length > 1) store.getState().select([it.id]);
    if (locked.has(it.id)) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { kind, id: it.id, x0: e.clientX, start: it.start, end: it.start + soundDuration(it), group: `sound-${kind}-${it.id}-${e.timeStamp}`, moved: false };
  };

  const move = (e: RPointerEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    e.stopPropagation();
    if (!d.moved && Math.abs(e.clientX - d.x0) < DRAG_PX) return;
    d.moved = true;
    setLive(d.id);
    const dt = (e.clientX - d.x0) / zoom;
    const it = entries.find((x) => x.item.id === d.id)?.item;
    if (!it) return;
    if (d.kind === "fadeIn" || d.kind === "fadeOut") {
      const edge = d.kind === "fadeIn" ? "in" : "out";
      const base = edge === "in" ? it.fadeIn : it.fadeOut;
      store.getState().edit(edge === "in" ? "Changed a fade-in" : "Changed a fade-out", (doc) => setFade(doc, d.id, edge, base + (edge === "in" ? dt : -dt)), d.group);
      d.x0 = e.clientX;
      return;
    }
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
      store.getState().edit("Moved a sound", (doc) => moveSound(doc, d.id, s), d.group);
    } else {
      let t = (d.kind === "in" ? d.start : d.end) + dt;
      if (!free) {
        const sn = snap(t, others, threshold);
        t = sn.t;
        line = sn.to;
      }
      if (line === null) t = Math.round(t * fps) / fps;
      const edge = d.kind;
      const len = fileLength(it);
      store.getState().edit(edge === "in" ? "Trimmed the start of a sound" : "Trimmed the end of a sound", (doc) => trimSound(doc, d.id, edge, t, len), d.group);
    }
    store.getState().set({ snapLine: line });
  };

  const up = () => {
    if (drag.current?.moved) store.getState().endGroup();
    drag.current = null;
    setLive(null);
    store.getState().set({ snapLine: null });
  };

  const key = (e: KeyboardEvent<HTMLElement>, it: AudioItem) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      store.getState().select([it.id]);
      return;
    }
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    if (locked.has(it.id)) return;
    store.getState().select([it.id]);
    const step = (e.shiftKey && !e.altKey ? 1 : 1 / fps) * (e.key === "ArrowLeft" ? -1 : 1);
    if (e.altKey) {
      const edge = e.shiftKey ? "in" : "out";
      const len = fileLength(it);
      store.getState().edit(edge === "in" ? "Trimmed the start of a sound" : "Trimmed the end of a sound",
        (doc) => trimSound(doc, it.id, edge, (edge === "in" ? it.start : it.start + soundDuration(it)) + step, len), `key-trim-${it.id}-${edge}`);
    } else {
      store.getState().edit("Moved a sound", (doc) => moveSound(doc, it.id, it.start + step), `key-move-${it.id}`);
    }
  };

  const fadeKey = (e: KeyboardEvent<HTMLElement>, it: AudioItem, edge: "in" | "out") => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    const dir = (e.key === "ArrowRight") === (edge === "in") ? 1 : -1; // toward the middle makes the fade longer
    const v = (edge === "in" ? it.fadeIn : it.fadeOut) + dir * (e.shiftKey ? 1 : 0.1);
    store.getState().edit(edge === "in" ? "Changed a fade-in" : "Changed a fade-out", (doc) => setFade(doc, it.id, edge, v), `key-fade-${it.id}-${edge}`);
  };

  // --- dropping a sound from the drawer ----------------------------------------------------------------------
  const timeAt = (e: DragEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.max(0, (e.clientX - r.left) / zoom);
  };
  const onDragOver = (e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes(SOUND_DRAG_TYPE)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    setDropAt(timeAt(e));
  };
  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    setDropAt(null);
    const raw = e.dataTransfer.getData(SOUND_DRAG_TYPE);
    if (!raw) return;
    e.preventDefault();
    let s: SoundDrop;
    try {
      s = JSON.parse(raw) as SoundDrop;
    } catch {
      return;
    }
    const t = timeAt(e);
    let id = "";
    if ("builtin" in s) store.getState().edit("Added a sound", (d) => void (id = addSound(d, { builtin: s.builtin }, s.duration, t)));
    else if (s.music) store.getState().edit("Added music", (d) => void (id = addMusic(d, s.libraryId, s.duration, t, speechKnown)));
    else store.getState().edit("Added a sound", (d) => void (id = addSound(d, { libraryId: s.libraryId }, s.duration, t)));
    if (id) store.getState().select([id]);
  };

  return (
    <div className="absolute inset-x-0" style={{ top, height }} onDragOver={onDragOver} onDragLeave={() => setDropAt(null)} onDrop={onDrop}>
      <canvas ref={canvas} aria-hidden className="pointer-events-none absolute top-0" style={{ left: viewLeft, width: viewWidth, height }} />
      {items.length === 0 && (
        <span className="pointer-events-none absolute top-0 text-xs leading-9 text-muted" style={{ left: viewLeft + 8 }}>Music and sounds you add show here.</span>
      )}
      {visible.map(({ item: it, track }) => {
        const sel = selection.includes(it.id);
        const row = Math.min(rows.get(it.id) ?? 0, nRows - 1);
        const dur = soundDuration(it);
        const left = it.start * zoom;
        const width = Math.max(6, Math.min(dur, Math.max(0.05, doc.duration - it.start)) * zoom);
        const color = ROLE_COLOR[track.role] ?? "var(--track-audio)";
        const isLocked = locked.has(it.id);
        const name = nameOf(it);
        const kind = track.role === "music" ? "Music" : track.role === "voice" ? "Detached sound" : "Sound";
        const extras = [it.loop ? "looping" : "", it.duck.enabled ? "quieter under speech" : "", it.muted ? "muted" : ""].filter(Boolean).join(", ");
        return (
          <div key={it.id} className="group absolute" style={{ left, width, top: 4 + row * rowH, height: rowH - 3, zIndex: sel ? 3 : 2 }}>
            <div
              id={`tl-sound-${it.id}`}
              data-item={it.id}
              role="button"
              tabIndex={0}
              aria-pressed={sel}
              aria-label={`${kind} “${name}”, from ${formatClock(it.start)} for ${formatClock(dur)}${extras ? `, ${extras}` : ""}`}
              aria-keyshortcuts="ArrowLeft ArrowRight Alt+ArrowLeft Alt+ArrowRight"
              onPointerDown={(e) => down(e, it, "move")}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={up}
              onKeyDown={(e) => key(e, it)}
              className={`absolute inset-0 overflow-hidden rounded border-2 ${sel ? "border-amber" : ""} ${isLocked ? "cursor-default" : "cursor-grab active:cursor-grabbing"} ${live === it.id ? "shadow-lg" : ""}`}
              style={{ borderColor: sel ? undefined : color, background: `color-mix(in srgb, ${color} 14%, transparent)` }}
            >
              {width > 40 && rowH >= 18 && (
                <span className="pointer-events-none absolute left-1 top-0.5 max-w-[calc(100%-8px)] truncate rounded bg-bay/75 px-1 text-[11px] font-medium leading-4 text-paper">
                  {name}
                </span>
              )}
            </div>
            {!isLocked && width > 14 && (
              <>
                <span aria-hidden className="absolute left-0 top-0 z-10 h-full w-2 cursor-ew-resize touch-none" onPointerDown={(e) => down(e, it, "in")} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
                <span aria-hidden className="absolute right-0 top-0 z-10 h-full w-2 cursor-ew-resize touch-none" onPointerDown={(e) => down(e, it, "out")} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
              </>
            )}
            {!isLocked && width > 30 && (
              <>
                <FadeKnob edge="in" seconds={it.fadeIn} max={dur} zoom={zoom} selected={sel}
                  onPointerDown={(e) => down(e, it, "fadeIn")} onPointerMove={move} onPointerUp={up} onKeyDown={(e) => fadeKey(e, it, "in")} />
                <FadeKnob edge="out" seconds={it.fadeOut} max={dur} zoom={zoom} selected={sel}
                  onPointerDown={(e) => down(e, it, "fadeOut")} onPointerMove={move} onPointerUp={up} onKeyDown={(e) => fadeKey(e, it, "out")} />
              </>
            )}
          </div>
        );
      })}
      {dropAt !== null && <div aria-hidden className="pointer-events-none absolute top-0 h-full w-0.5 bg-amber" style={{ left: dropAt * zoom - 1, zIndex: 6 }} />}
    </div>
  );
}

/** The round knob in a top corner of a sound (or of a piece's sound): drag it toward the middle to fade. */
export function FadeKnob({ edge, seconds, max, zoom, selected, onPointerDown, onPointerMove, onPointerUp, onKeyDown }: {
  edge: "in" | "out"; seconds: number; max: number; zoom: number; selected: boolean;
  onPointerDown: (e: RPointerEvent<HTMLElement>) => void; onPointerMove: (e: RPointerEvent<HTMLElement>) => void; onPointerUp: () => void;
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => void;
}) {
  const offset = Math.min(seconds, max) * zoom;
  return (
    <div
      role="slider"
      tabIndex={selected ? 0 : -1}
      aria-label={edge === "in" ? "Fade in" : "Fade out"}
      aria-valuemin={0}
      aria-valuemax={Math.round(Math.min(10, max) * 10) / 10}
      aria-valuenow={Math.round(seconds * 10) / 10}
      aria-valuetext={seconds > 0 ? `${seconds.toFixed(1)} seconds` : "No fade"}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onKeyDown={onKeyDown}
      title={edge === "in" ? "Drag to fade in" : "Drag to fade out"}
      className={`absolute -top-1 z-20 flex h-3.5 w-3.5 cursor-ew-resize touch-none items-center justify-center ${selected || seconds > 0 ? "" : "opacity-0 group-hover:opacity-100"}`}
      style={edge === "in" ? { left: Math.max(0, offset - 7) } : { right: Math.max(0, offset - 7) }}
    >
      <span aria-hidden className={`block h-2.5 w-2.5 rounded-full border ${selected ? "border-amber-ink bg-amber" : "border-bay bg-paper"}`} />
    </div>
  );
}
