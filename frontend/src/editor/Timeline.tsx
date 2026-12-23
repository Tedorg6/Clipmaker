// The trim timeline: thumbnails, the sound as a waveform, the clip as a highlighted stretch with two
// handles, and a playhead. Shows some video before and after the clip so it can be made longer.
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { VideoClock } from "./clock";
import { clamp, formatClock } from "./geometry";

export type StripInfo = { interval: number; tile_w: number; tile_h: number; cols: number; rows: number; count: number; sheets: string[] };
export type Wave = { step: number; peaks: number[] };

export const MIN_LENGTH = 3;
export const MAX_LENGTH = 180;
const STRIP_H = 44;
const WAVE_H = 56;
const RULER_H = 18;

function niceStep(span: number, width: number): number {
  const steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
  const most = Math.max(1, Math.floor(width / 70));
  return steps.find((s) => span / s <= most) ?? 900;
}

function cssVar(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

export default function Timeline({
  view,
  start,
  end,
  wave,
  strip,
  stripBase,
  clock,
  onSeek,
  onTrim,
}: {
  view: [number, number];
  start: number;
  end: number;
  wave: Wave | null;
  strip: StripInfo | null;
  stripBase: string;
  clock: VideoClock;
  onSeek: (t: number) => void;
  onTrim: (edge: "start" | "end", t: number, done: boolean) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const waveCanvas = useRef<HTMLCanvasElement>(null);
  const playhead = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const drag = useRef<"start" | "end" | null>(null);
  const [ws, we] = view;
  const span = Math.max(0.1, we - ws);
  const x = (t: number) => ((t - ws) / span) * width;
  const timeAt = (clientX: number) => {
    const rect = box.current!.getBoundingClientRect();
    return ws + clamp((clientX - rect.left) / rect.width, 0, 1) * span;
  };

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // The waveform: the loudest moment in each pixel column, brighter inside the clip.
  useEffect(() => {
    const c = waveCanvas.current;
    if (!c || !width) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(width * dpr);
    c.height = Math.round(WAVE_H * dpr);
    const ctx = c.getContext("2d")!;
    ctx.clearRect(0, 0, c.width, c.height);
    if (!wave || !wave.peaks.length) return;
    const inside = cssVar("--color-accent-strong", "#f2b000");
    const outside = cssVar("--color-muted", "#888");
    const mid = c.height / 2;
    for (let px = 0; px < c.width; px++) {
      const t0 = ws + (px / c.width) * span;
      const t1 = ws + ((px + 1) / c.width) * span;
      const i0 = Math.floor(t0 / wave.step);
      const i1 = Math.max(i0 + 1, Math.ceil(t1 / wave.step));
      let peak = 0;
      for (let i = i0; i < i1 && i < wave.peaks.length; i++) peak = Math.max(peak, wave.peaks[i] ?? 0);
      const h = Math.max(1, Math.sqrt(Math.min(1, peak)) * mid * 0.95);
      const t = (t0 + t1) / 2;
      ctx.fillStyle = t >= start && t <= end ? inside : outside;
      ctx.fillRect(px, mid - h, 1, h * 2);
    }
  }, [wave, width, ws, span, start, end]);

  useEffect(
    () =>
      clock.subscribe((time) => {
        const el = playhead.current;
        if (!el || !width) return;
        const visible = time >= ws && time <= we;
        el.style.display = visible ? "block" : "none";
        el.style.transform = `translateX(${x(time)}px)`;
      }),
    [clock, ws, we, width],
  );

  const startDrag = (edge: "start" | "end") => (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    drag.current = edge;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const limit = (edge: "start" | "end", t: number) =>
    edge === "start" ? clamp(t, Math.max(ws, end - MAX_LENGTH), end - MIN_LENGTH) : clamp(t, start + MIN_LENGTH, Math.min(we, start + MAX_LENGTH));
  const moveDrag = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    onTrim(drag.current, limit(drag.current, timeAt(e.clientX)), false);
  };
  const endDrag = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    const edge = drag.current;
    drag.current = null;
    onTrim(edge, limit(edge, timeAt(e.clientX)), true);
  };
  const keyMove = (edge: "start" | "end") => (e: KeyboardEvent<HTMLDivElement>) => {
    const stepBy = e.shiftKey ? 1 : 0.1;
    const now = edge === "start" ? start : end;
    let next: number | null = null;
    if (e.key === "ArrowLeft" || e.key === "ArrowDown") next = now - stepBy;
    if (e.key === "ArrowRight" || e.key === "ArrowUp") next = now + stepBy;
    if (e.key === "PageDown") next = now - 1;
    if (e.key === "PageUp") next = now + 1;
    if (next === null) return;
    e.preventDefault();
    e.stopPropagation();
    const bounded = edge === "start" ? clamp(next, Math.max(0, end - MAX_LENGTH), end - MIN_LENGTH) : clamp(next, start + MIN_LENGTH, start + MAX_LENGTH);
    onTrim(edge, Math.round(bounded * 10) / 10, true);
  };

  const step = niceStep(span, width);
  const ticks: number[] = [];
  for (let t = Math.ceil(ws / step) * step; t <= we; t += step) ticks.push(t);

  const tiles: { left: number; w: number; idx: number }[] = [];
  if (strip && width) {
    const tileW = (STRIP_H * strip.tile_w) / strip.tile_h;
    const n = Math.ceil(width / tileW);
    for (let j = 0; j < n; j++) {
      const t = ws + ((j + 0.5) * tileW * span) / width;
      tiles.push({ left: j * tileW, w: tileW, idx: clamp(Math.floor(t / strip.interval), 0, strip.count - 1) });
    }
  }
  const handle = (edge: "start" | "end") => {
    const value = edge === "start" ? start : end;
    return (
      <div
        role="slider"
        tabIndex={0}
        aria-label={edge === "start" ? "Start of the clip" : "End of the clip"}
        aria-valuemin={0}
        aria-valuemax={Math.round(we * 10) / 10}
        aria-valuenow={Math.round(value * 10) / 10}
        aria-valuetext={formatClock(value)}
        onPointerDown={startDrag(edge)}
        onPointerMove={moveDrag}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onKeyDown={keyMove(edge)}
        className="absolute top-0 z-10 flex h-full w-5 -translate-x-1/2 cursor-ew-resize touch-none items-center justify-center"
        style={{ left: x(value) }}
      >
        <div className="flex h-full w-3 items-center justify-center rounded-md bg-accent-strong shadow">
          <div className="h-6 w-0.5 rounded bg-accent-ink/60" />
        </div>
      </div>
    );
  };

  return (
    <div className="select-none">
      <div
        ref={box}
        className="relative w-full cursor-pointer overflow-hidden rounded-2xl border border-line bg-surface-2"
        style={{ height: RULER_H + STRIP_H + WAVE_H }}
        onPointerDown={(e) => {
          if (e.button === 0) onSeek(timeAt(e.clientX));
        }}
      >
        <div className="absolute inset-x-0 top-0 text-[11px] text-muted" style={{ height: RULER_H }} aria-hidden>
          {ticks.map((t) => (
            <span key={t} className="absolute top-0.5 -translate-x-1/2 tabular-nums" style={{ left: x(t) }}>
              {formatClock(t, step < 1)}
            </span>
          ))}
        </div>
        <div className="absolute inset-x-0 overflow-hidden" style={{ top: RULER_H, height: STRIP_H }} aria-hidden>
          {strip &&
            tiles.map((tile, j) => {
              const per = strip.cols * strip.rows;
              const sheet = strip.sheets[Math.floor(tile.idx / per)];
              const within = tile.idx % per;
              const col = within % strip.cols;
              const row = Math.floor(within / strip.cols);
              const sc = STRIP_H / strip.tile_h;
              return (
                <div
                  key={j}
                  className="absolute top-0"
                  style={{
                    left: tile.left,
                    width: tile.w,
                    height: STRIP_H,
                    backgroundImage: sheet ? `url(${stripBase}${sheet})` : undefined,
                    backgroundSize: `${strip.cols * strip.tile_w * sc}px ${strip.rows * strip.tile_h * sc}px`,
                    backgroundPosition: `${-col * strip.tile_w * sc}px ${-row * strip.tile_h * sc}px`,
                  }}
                />
              );
            })}
        </div>
        <canvas ref={waveCanvas} className="absolute inset-x-0 w-full" style={{ top: RULER_H + STRIP_H, height: WAVE_H }} aria-hidden />
        {/* Dim what's outside the clip */}
        <div className="pointer-events-none absolute bottom-0 left-0 bg-black/45" style={{ top: RULER_H, width: Math.max(0, x(start)) }} />
        <div className="pointer-events-none absolute bottom-0 right-0 bg-black/45" style={{ top: RULER_H, width: Math.max(0, width - x(end)) }} />
        <div className="pointer-events-none absolute border-y-2 border-accent-strong" style={{ top: RULER_H, bottom: 0, left: x(start), width: Math.max(0, x(end) - x(start)) }} />
        <div ref={playhead} className="pointer-events-none absolute bottom-0 left-0 z-20 w-0.5 bg-ink" style={{ top: 0, display: "none" }} />
        <div className="absolute inset-x-0 bottom-0" style={{ top: RULER_H }}>
          {handle("start")}
          {handle("end")}
        </div>
      </div>
    </div>
  );
}
