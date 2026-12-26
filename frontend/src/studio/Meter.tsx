// The sound meter beside the play button: how loud the preview is right now (a bar for the level and a line
// for the peak), on a decibel scale from -48 to 0. Still and empty when nothing is playing; left out when the
// row of play controls is too narrow for it.
import { useEffect, useRef } from "react";
import type { PreviewEngine } from "./preview/engine";

const FLOOR = -48;
const toFrac = (v: number) => Math.max(0, Math.min(1, (20 * Math.log10(Math.max(v, 1e-6)) - FLOOR) / -FLOOR));

export default function Meter({ engine, playing }: { engine: PreviewEngine | null; playing: boolean }) {
  const bar = useRef<HTMLDivElement>(null);
  const peak = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!engine || !playing) {
      if (bar.current) bar.current.style.transform = "scaleX(0)";
      if (peak.current) peak.current.style.opacity = "0";
      return;
    }
    let raf = 0;
    let held = 0;
    let heldAt = 0;
    const tick = (now: number) => {
      const l = engine.level();
      if (l && bar.current && peak.current) {
        const p = toFrac(l.peak);
        if (p >= held || now - heldAt > 900) {
          held = p;
          heldAt = now;
        }
        bar.current.style.transform = `scaleX(${toFrac(l.rms * Math.SQRT2)})`;
        peak.current.style.left = `calc(${held * 100}% - 1px)`;
        peak.current.style.opacity = "1";
        peak.current.dataset.hot = held > 0.97 ? "1" : "";
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [engine, playing]);
  return (
    <div aria-hidden title="Sound level" className="relative h-2 w-10 shrink-0 overflow-hidden rounded-full bg-line @max-[22rem]:hidden sm:w-16 lg:w-20">
      <div ref={bar} className="absolute inset-y-0 left-0 w-full origin-left rounded-full bg-[color:var(--track-audio)]" style={{ transform: "scaleX(0)" }} />
      <div ref={peak} className="absolute inset-y-0 w-0.5 bg-paper opacity-0 data-[hot=1]:bg-danger" />
    </div>
  );
}
