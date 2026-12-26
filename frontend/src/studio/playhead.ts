// The playhead's time for panels that show values at it (keyframed position, held frames). While playing it is
// passed on a few times a second, not on every frame: a panel has no need to redraw sixty times a second.
import { useEffect, useState } from "react";
import type { PreviewEngine } from "./preview/engine";

const WHILE_PLAYING_MS = 250;

export function usePlayhead(engine: PreviewEngine | null): number {
  const [t, setT] = useState(engine?.time ?? 0);
  useEffect(() => {
    if (!engine) return;
    let last = 0;
    setT(engine.time);
    return engine.subscribe((time, playing) => {
      const now = performance.now();
      if (playing && now - last < WHILE_PLAYING_MS) return;
      last = now;
      setT(time);
    });
  }, [engine]);
  return t;
}
