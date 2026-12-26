// Boxes drawn over a still of the video, to choose which parts of the picture a layout shows: the facecam and the
// game in Facecam + gameplay, the left and right parts side by side, or the part of the video in an inset. Drag a
// box to move it, drag its corner to resize it. A box that fills a slot of the frame keeps that slot's shape,
// so what is inside the box is exactly what shows. Arrow keys move a focused box (Shift: further), Alt + arrows
// resize it.
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent as RPointerEvent } from "react";
import { fitRegion, type Region } from "./layouts";

export type Box = { region: Region; label: string; /** width / height in source pixels, or null for any shape */ aspect: number | null };

const MIN = 0.06;

export default function RegionEditor({ src, time, srcW, srcH, boxes, onChange, onCommit }: {
  /** The video's address and the moment to show. */
  src: string;
  time: number;
  srcW: number;
  srcH: number;
  boxes: Box[];
  onChange: (i: number, r: Region) => void;
  onCommit: () => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const drag = useRef<{ i: number; kind: "move" | "size"; x0: number; y0: number; r: Region } | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    const seek = () => {
      v.currentTime = Math.max(0, time);
    };
    if (v.readyState >= 1) seek();
    else v.addEventListener("loadedmetadata", seek, { once: true });
  }, [time, src]);

  // Fractions of the source's width and height, so a box of a given shape in pixels: h = w * srcW / (aspect * srcH).
  const shaped = (r: Region, w: number, aspect: number | null): Region => (aspect ? { ...r, w, h: (w * srcW) / (aspect * srcH) } : { ...r, w });

  const down = (e: RPointerEvent<HTMLElement>, i: number, kind: "move" | "size") => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { i, kind, x0: e.clientX, y0: e.clientY, r: boxes[i].region };
  };
  const move = (e: RPointerEvent<HTMLElement>) => {
    const d = drag.current;
    const el = frame.current;
    if (!d || !el) return;
    const rect = el.getBoundingClientRect();
    const dx = (e.clientX - d.x0) / rect.width;
    const dy = (e.clientY - d.y0) / rect.height;
    const box = boxes[d.i];
    if (d.kind === "move") onChange(d.i, fitRegion({ ...d.r, x: d.r.x + dx, y: d.r.y + dy }));
    else {
      let w = Math.max(MIN, Math.min(1 - d.r.x, d.r.w + dx));
      let r = shaped(d.r, w, box.aspect);
      if (!box.aspect) r = { ...r, h: Math.max(MIN, Math.min(1 - d.r.y, d.r.h + dy)) };
      else if (d.r.y + r.h > 1) {
        // Too tall for what is left below: as tall as fits, still in its shape.
        w = ((1 - d.r.y) * box.aspect * srcH) / srcW;
        r = shaped(d.r, w, box.aspect);
      }
      onChange(d.i, fitRegion(r));
    }
  };
  const up = () => {
    if (drag.current) onCommit();
    drag.current = null;
  };
  const key = (e: KeyboardEvent<HTMLElement>, i: number) => {
    const dirs: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const d = dirs[e.key];
    if (!d) return;
    e.preventDefault();
    const step = e.shiftKey ? 0.05 : 0.01;
    const r = boxes[i].region;
    if (e.altKey) {
      const grow = (d[0] || -d[1]) * step;
      onChange(i, fitRegion(boxes[i].aspect ? shaped(r, Math.max(MIN, r.w + grow), boxes[i].aspect) : { ...r, w: Math.max(MIN, r.w + d[0] * step), h: Math.max(MIN, r.h + d[1] * step) }));
    } else onChange(i, fitRegion({ ...r, x: r.x + d[0] * step, y: r.y + d[1] * step }));
    onCommit();
  };

  return (
    <div ref={frame} className="relative w-full overflow-hidden rounded-md border border-line bg-bay" style={{ aspectRatio: `${srcW} / ${srcH}` }}>
      <video ref={video} src={src} muted playsInline preload="auto" aria-hidden onSeeked={() => setReady(true)}
        className={`absolute inset-0 h-full w-full object-fill transition-opacity ${ready ? "opacity-100" : "opacity-0"}`} />
      {boxes.map((b, i) => (
        <div
          key={b.label}
          role="slider"
          tabIndex={0}
          aria-label={`${b.label} box`}
          aria-valuetext={`${Math.round(b.region.x * 100)}% across, ${Math.round(b.region.y * 100)}% down, ${Math.round(b.region.w * 100)}% wide`}
          aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown Alt+ArrowLeft Alt+ArrowRight"
          onPointerDown={(e) => down(e, i, "move")}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={up}
          onKeyDown={(e) => key(e, i)}
          className={`absolute cursor-move touch-none border-2 outline-offset-2 ${i === 0 ? "border-amber" : "border-paper"}`}
          style={{ left: `${b.region.x * 100}%`, top: `${b.region.y * 100}%`, width: `${b.region.w * 100}%`, height: `${b.region.h * 100}%` }}
        >
          <span className={`absolute left-0 top-0 rounded-br px-1.5 text-xs font-semibold leading-5 ${i === 0 ? "bg-amber-fill text-amber-ink" : "bg-paper text-bay"}`}>{b.label}</span>
          <span aria-hidden onPointerDown={(e) => down(e, i, "size")} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
            className={`absolute -bottom-1.5 -right-1.5 h-4 w-4 cursor-nwse-resize touch-none rounded-sm border-2 border-bay ${i === 0 ? "bg-amber-fill" : "bg-paper"}`} />
        </div>
      ))}
    </div>
  );
}
