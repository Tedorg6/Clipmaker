// The phone-shaped preview: the light preview copy, cut and framed in the browser the way the render
// will do it, with the captions drawn on top.
import { useEffect, useRef, useState } from "react";
import type { CaptionLayout, CaptionStyle, CropPlan } from "../api/client";
import { Spinner } from "../ui";
import CaptionOverlay from "./CaptionOverlay";
import type { VideoClock } from "./clock";
import { frameAt } from "./geometry";
import { VIDEO_BLACK } from "../content/colors";

const canFilter = typeof CanvasRenderingContext2D !== "undefined" && "filter" in CanvasRenderingContext2D.prototype;

function drawFrame(ctx: CanvasRenderingContext2D, video: HTMLVideoElement, plan: CropPlan, time: number, outW: number, outH: number, scratch: HTMLCanvasElement) {
  const W = ctx.canvas.width;
  const H = ctx.canvas.height;
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  ctx.fillStyle = VIDEO_BLACK;
  ctx.fillRect(0, 0, W, H);
  if (!vw || !vh || video.readyState < 2) return;
  const sx = vw / plan.src_w;
  const sy = vh / plan.src_h;
  const f = frameAt(plan, time, outW, outH);
  if (f.layout === "track") {
    ctx.drawImage(video, f.x0 * sx, f.y0 * sy, f.cw * sx, f.ch * sy, 0, 0, W, H);
  } else if (f.layout === "split") {
    const half = H / 2;
    const [ax, ay, aw, ah] = f.top;
    const [bx, by, bw, bh] = f.bottom;
    ctx.drawImage(video, ax * sx, ay * sy, aw * sx, ah * sy, 0, 0, W, half);
    ctx.drawImage(video, bx * sx, by * sy, bw * sx, bh * sy, 0, half, W, H - half);
  } else {
    // Whole picture over a blurred, slightly darker copy (the render blurs a quarter-size copy, sigma 10).
    const small = 8;
    scratch.width = Math.max(2, Math.round(W / small));
    scratch.height = Math.max(2, Math.round(H / small));
    const s = scratch.getContext("2d")!;
    const cover = Math.max(scratch.width / vw, scratch.height / vh);
    const cw = vw * cover;
    const ch = vh * cover;
    if (canFilter) s.filter = `blur(${((40 / outW) * W) / small}px)`;
    s.drawImage(video, (scratch.width - cw) / 2, (scratch.height - ch) / 2, cw, ch);
    s.filter = "none";
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(scratch, 0, 0, W, H);
    ctx.fillStyle = "rgba(0,0,0,0.06)";
    ctx.fillRect(0, 0, W, H);
    const fit = Math.min(W / vw, H / vh);
    const fw = vw * fit;
    const fh = vh * fit;
    ctx.drawImage(video, (W - fw) / 2, (H - fh) / 2, fw, fh);
  }
}

export default function PhonePreview({
  video,
  clock,
  plan,
  outW,
  outH,
  layout,
  layoutStart,
  style,
  clipStart,
  clipEnd,
  ready,
  maxHeight,
}: {
  video: HTMLVideoElement | null;
  clock: VideoClock;
  plan: CropPlan;
  outW: number;
  outH: number;
  layout: CaptionLayout | null;
  layoutStart: number;
  style: CaptionStyle;
  clipStart: number;
  clipEnd: number;
  ready: boolean;
  maxHeight: number;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scratch = useRef<HTMLCanvasElement | null>(null);
  const [width, setWidth] = useState(0);
  const [outside, setOutside] = useState(false);
  const aspect = outW / outH;

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(Math.floor(Math.min(el.clientWidth, maxHeight * aspect))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [aspect, maxHeight]);

  const height = Math.round(width / aspect);

  useEffect(() => {
    const c = canvas.current;
    if (!c || !width || !video) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(width * dpr);
    c.height = Math.round(height * dpr);
    const ctx = c.getContext("2d");
    if (!ctx) return;
    if (!scratch.current) scratch.current = document.createElement("canvas");
    const sc = scratch.current;
    return clock.subscribe((time) => {
      drawFrame(ctx, video, plan, time, outW, outH, sc);
      const out = time < clipStart - 0.02 || time > clipEnd + 0.02;
      setOutside((prev) => (prev === out ? prev : out));
    });
  }, [clock, video, plan, width, height, outW, outH, clipStart, clipEnd]);

  return (
    <div ref={wrap} className="flex w-full justify-center">
      <div
        className="relative overflow-hidden rounded-[1.75rem] bg-black ring-8 ring-line"
        style={{ width: width || undefined, height: height || undefined, aspectRatio: width ? undefined : `${outW} / ${outH}` }}
      >
        <canvas ref={canvas} className="block h-full w-full" role="img" aria-label="Preview of the clip" />
        {layout && width > 0 && (
          <CaptionOverlay layout={layout} style={style} width={width} clock={clock} layoutStart={layoutStart} clipStart={clipStart} clipEnd={clipEnd} />
        )}
        {outside && (
          <div className="pointer-events-none absolute inset-0 flex items-start justify-center bg-black/45 pt-4">
            <span className="rounded-full bg-black/70 px-3 py-1 text-sm font-medium text-white">Outside the clip</span>
          </div>
        )}
        {!ready && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/60 text-white">
            <Spinner label="Loading the preview" />
          </div>
        )}
      </div>
    </div>
  );
}
