import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import type { ProjectDetail } from "../api/client";
import type { StripInfo } from "../editor/Timeline";

const TILE_MIN = 96; // narrowest picture, in px

/**
 * A strip of pictures from the video that fills in as the work goes on: blank while the video is being
 * fetched, pictures once it's ready, lit up left to right while it's being listened to (that part really
 * goes in time order), and amber brackets over the moments once they're found.
 */
export default function ProgressStrip({ project }: { project: ProjectDetail }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [strip, setStrip] = useState<StripInfo | null>(null);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!project.strip_url || strip) return;
    let live = true;
    fetch(project.strip_url)
      .then((r) => (r.ok ? r.json() : null))
      .then((s: StripInfo | null) => live && s && setStrip(s))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [project.strip_url, strip]);

  const duration = Math.max(project.duration || project.media?.duration || 0, 1);
  const n = Math.max(4, Math.floor(width / TILE_MIN));
  const tileW = width ? width / n : 0;
  const ratio = strip ? strip.tile_h / strip.tile_w : 9 / 16;
  const tileH = Math.round(tileW * ratio) || 40;
  const base = project.strip_url ? project.strip_url.replace(/strip\.json(\?.*)?$/, "") : "";

  // How much of the video has been listened to, in seconds. Only part of it is used when a range was chosen.
  const from = project.options.range_start ?? 0;
  const to = Math.min(project.options.range_end ?? duration, duration);
  const stage = project.stage;
  const listenedTo =
    stage === "transcribe" ? from + (to - from) * (project.job?.stage_progress ?? 0) : stage === "select" || stage === "clips" || stage === "done" ? to : from;
  const listening = stage === "transcribe";
  const found = project.clips.filter((c) => c.end > c.start);

  return (
    <div ref={box} className="relative w-full overflow-hidden rounded-md bg-raised" style={{ height: tileH }} aria-hidden>
      {width > 0 &&
        Array.from({ length: n }, (_, i) => {
          const t = ((i + 0.5) / n) * duration;
          const lit = !listening && stage !== "fetch" && stage !== "prepare" ? t >= from && t <= to : t >= from && t <= listenedTo;
          // Once moments are found, the rest of the video steps back so the brackets stand out.
          const outside = found.length > 0 && !found.some((c) => t + duration / n / 2 >= c.start && t - duration / n / 2 <= c.end);
          let style: CSSProperties = { left: i * tileW, width: Math.ceil(tileW) };
          if (strip && base) {
            const idx = Math.min(Math.max(Math.floor(t / strip.interval), 0), strip.count - 1);
            const per = strip.cols * strip.rows;
            const sheet = strip.sheets[Math.floor(idx / per)];
            const within = idx % per;
            const sc = tileW / strip.tile_w;
            style = {
              ...style,
              backgroundImage: sheet ? `url(${base}${sheet})` : undefined,
              backgroundSize: `${strip.cols * strip.tile_w * sc}px ${strip.rows * strip.tile_h * sc}px`,
              backgroundPosition: `${-(within % strip.cols) * tileW}px ${-Math.floor(within / strip.cols) * strip.tile_h * sc}px`,
            };
          }
          return (
            <div
              key={i}
              className={`absolute top-0 h-full border-r border-bay/60 transition-[opacity,filter] duration-200 ease-out ${
                strip ? (!lit ? "opacity-35 grayscale" : outside ? "opacity-40" : "") : ""
              }`}
              style={style}
            />
          );
        })}
      {listening && width > 0 && (
        <div className="absolute top-0 h-full w-0.5 bg-amber" style={{ left: `${(listenedTo / duration) * 100}%` }} />
      )}
      {found.map((c) => {
        const left = (c.start / duration) * 100;
        const w = Math.max(((c.end - c.start) / duration) * 100, 0.8);
        return (
          <div key={c.id} className="absolute inset-y-0" style={{ left: `${left}%`, width: `${w}%`, minWidth: 10 }}>
            <span className="absolute inset-y-0 left-0 w-2 rounded-l-sm border-y-4 border-l-4 border-amber" />
            <span className="absolute inset-y-0 right-0 w-2 rounded-r-sm border-y-4 border-r-4 border-amber" />
          </div>
        );
      })}
    </div>
  );
}
