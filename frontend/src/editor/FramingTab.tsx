// Framing: the clip's shape, how the picture is framed, and a box to drag for "My choice".
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { CropPlan, FramingMode, Shape } from "../api/client";
import { Segmented, Spinner } from "../ui";
import { SHAPE_LABELS } from "../format";
import type { VideoClock } from "./clock";
import type { Draft, SetDraft } from "./draft";
import { clamp, cropSize, frameAt, SHAPE_SIZES } from "./geometry";
import { VIDEO_BLACK } from "../content/colors";
import { token } from "../theme";

const MODES: { value: FramingMode; label: string; help: string }[] = [
  { value: "auto", label: "Automatic", help: "Follows the person talking, or shows the whole picture when nobody is on screen." },
  { value: "face", label: "Follow the speaker", help: "Always keeps a face in the frame." },
  { value: "center", label: "Middle", help: "Shows the middle of the picture." },
  { value: "fit", label: "Whole picture", help: "Shows everything, with a blurred copy filling the space around it." },
  { value: "split", label: "Two people", help: "One person above the other, for two people talking." },
  { value: "manual", label: "My choice", help: "Drag the box on the picture below." },
];

export default function FramingTab({
  draft,
  setDraft,
  plan,
  busy,
  failed,
  video,
  clock,
  srcW,
  srcH,
}: {
  draft: Draft;
  setDraft: SetDraft;
  plan: CropPlan;
  busy: boolean;
  failed: boolean;
  video: HTMLVideoElement | null;
  clock: VideoClock;
  srcW: number;
  srcH: number;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  const dragOffset = useRef<[number, number] | null>(null);
  const [outW, outH] = SHAPE_SIZES[draft.shape] ?? SHAPE_SIZES["9:16"];
  const height = srcW ? Math.round((width * srcH) / srcW) : 0;

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(Math.floor(el.clientWidth)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // The whole picture with the part that will show marked.
  useEffect(() => {
    const c = canvas.current;
    if (!c || !width || !height || !video) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(width * dpr);
    c.height = Math.round(height * dpr);
    const ctx = c.getContext("2d")!;
    const k = c.width / srcW;
    return clock.subscribe((time) => {
      ctx.fillStyle = VIDEO_BLACK;
      ctx.fillRect(0, 0, c.width, c.height);
      if (video.readyState >= 2) ctx.drawImage(video, 0, 0, c.width, c.height);
      const f = frameAt(plan, time, outW, outH);
      const boxes: [number, number, number, number][] =
        f.layout === "track" ? [[f.x0, f.y0, f.cw, f.ch]] : f.layout === "split" ? [f.top, f.bottom] : [];
      if (!boxes.length) return;
      ctx.save();
      ctx.fillStyle = "rgba(0,0,0,0.55)";
      ctx.beginPath();
      ctx.rect(0, 0, c.width, c.height);
      for (const [x, y, w, h] of boxes) ctx.rect(x * k, y * k, w * k, h * k);
      ctx.fill("evenodd");
      ctx.lineWidth = 3 * dpr;
      const amber = token("--amber");
      ctx.strokeStyle = amber;
      boxes.forEach(([x, y, w, h], i) => {
        ctx.strokeRect(x * k, y * k, w * k, h * k);
        if (boxes.length > 1) {
          ctx.fillStyle = amber;
          ctx.font = `bold ${14 * dpr}px system-ui, sans-serif`;
          ctx.fillText(i === 0 ? "Top" : "Bottom", x * k + 6 * dpr, y * k + 18 * dpr);
        }
      });
      ctx.restore();
    });
  }, [clock, video, plan, width, height, srcW, outW, outH]);

  const [cw, ch] = cropSize(srcW || 1, srcH || 1, outW, outH);
  const centre = (): [number, number] => {
    const f = frameAt(plan, clock.time, outW, outH);
    if (f.layout === "track") return [f.x0 + f.cw / 2, f.y0 + f.ch / 2];
    return [srcW / 2, srcH / 2];
  };
  const place = (x: number, y: number, kind: string) => {
    const cx = clamp(x, cw / 2, srcW - cw / 2);
    const cy = clamp(y, ch / 2, srcH - ch / 2);
    setDraft((d) => ({ ...d, framing_mode: "manual", manual_crop: { x: Math.round((cx / srcW) * 1e4) / 1e4, y: Math.round((cy / srcH) * 1e4) / 1e4 } }), kind);
  };
  const toSource = (e: PointerEvent<HTMLElement>): [number, number] => {
    const rect = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - rect.left) / rect.width) * srcW, ((e.clientY - rect.top) / rect.height) * srcH];
  };
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !srcW) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const [px, py] = toSource(e);
    const [cx, cy] = centre();
    const inside = Math.abs(px - cx) <= cw / 2 && Math.abs(py - cy) <= ch / 2;
    dragOffset.current = inside ? [cx - px, cy - py] : [0, 0];
    place(px + dragOffset.current[0], py + dragOffset.current[1], "crop");
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    if (!dragOffset.current) return;
    const [px, py] = toSource(e);
    place(px + dragOffset.current[0], py + dragOffset.current[1], "crop");
  };
  const up = () => {
    dragOffset.current = null;
  };
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = (e.shiftKey ? 0.1 : 0.02) * srcW;
    const moves: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const m = moves[e.key];
    if (!m) return;
    e.preventDefault();
    e.stopPropagation();
    const [cx, cy] = centre();
    place(cx + m[0], cy + m[1], "crop-key");
  };
  const cannotMove = cw >= srcW - 2 && ch >= srcH - 2;

  return (
    <div className="space-y-6">
      <Segmented<Shape>
        label="Shape"
        value={draft.shape}
        options={(["9:16", "1:1", "4:5", "16:9"] as Shape[]).map((s) => ({ value: s, label: SHAPE_LABELS[s] }))}
        onChange={(s) => setDraft((d) => ({ ...d, shape: s }))}
      />
      <fieldset>
        <legend className="mb-2 text-sm font-medium text-muted">Framing</legend>
        <div role="radiogroup" aria-label="Framing" className="grid gap-2 sm:grid-cols-2">
          {MODES.map((m) => {
            const on = draft.framing_mode === m.value;
            return (
              <button
                key={m.value}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() =>
                  setDraft((d) => ({
                    ...d,
                    framing_mode: m.value,
                    manual_crop: m.value === "manual" && !d.manual_crop ? (() => { const [cx, cy] = centre(); return { x: cx / srcW, y: cy / srcH }; })() : d.manual_crop,
                  }))
                }
                className={`rounded-lg border-2 px-4 py-3 text-left ${on ? "border-amber bg-amber-fill/10" : "border-line hover:border-muted"}`}
              >
                <span className="block font-semibold">{m.label}</span>
                <span className="mt-0.5 block text-sm text-muted">{m.help}</span>
              </button>
            );
          })}
        </div>
      </fieldset>
      <div>
        <div className="mb-2 flex items-center justify-between gap-3">
          <h2 className="font-semibold">The whole picture</h2>
          {busy && <Spinner small label="Working out the framing" />}
        </div>
        {failed && <p className="mb-2 text-sm text-muted">The framing couldn't be worked out, so the preview shows the middle. The saved clip will still be framed properly.</p>}
        <div ref={wrap} className="w-full">
          <div
            tabIndex={cannotMove ? -1 : 0}
            role="group"
            aria-label={cannotMove ? "The whole picture fits in this shape." : "The part of the picture in the clip. Drag it, or use the arrow keys, to choose what shows."}
            onPointerDown={cannotMove ? undefined : down}
            onPointerMove={move}
            onPointerUp={up}
            onPointerCancel={up}
            onKeyDown={cannotMove ? undefined : key}
            className={`relative overflow-hidden rounded-lg bg-black ${cannotMove ? "" : "cursor-move touch-none"}`}
            style={{ width: width || undefined, height: height || undefined }}
          >
            <canvas ref={canvas} className="block h-full w-full" />
          </div>
        </div>
        <p className="mt-2 text-sm text-muted">
          {cannotMove ? "The whole picture fits in this shape, so there's nothing to move." : "Drag the box to choose what shows. That switches the framing to “My choice”."}
        </p>
      </div>
    </div>
  );
}
