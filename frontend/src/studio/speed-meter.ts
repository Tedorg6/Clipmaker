// The editor's part of "Speed on this computer" (Settings): how long a clip took to open, how fast clicks and
// keys showed on screen, the frame rate while playing and while dragging on the timeline, and memory.
import { useEffect } from "react";
import { framesPerSecond, noteSpeed, percentile } from "../speed";
import { allLayers } from "./overlay-ops";
import { mainTrack, type Doc } from "./doc";
import type { PreviewEngine } from "./preview/engine";
import type { EditorStore } from "./store";

type EventEntry = PerformanceEntry & { interactionId?: number; duration: number };

function itemCount(doc: Doc): number {
  return doc.tracks.reduce((n, t) => n + ("items" in t ? t.items.length : 0), 0);
}

/** `openedAt`: performance.now() when the editor started loading the clip. */
export function useSpeedMeter(store: EditorStore, engine: PreviewEngine | null, openedAt: number): void {
  // Opening: until the first picture is drawn.
  useEffect(() => {
    if (!engine) return;
    let done = false;
    const off = engine.onFrame(() => {
      if (done) return;
      done = true;
      const seconds = (performance.now() - openedAt) / 1000;
      const clipSeconds = store.getState().doc.duration;
      noteSpeed((s) => void (s.open = [{ seconds: Math.round(seconds * 100) / 100, clipSeconds: Math.round(clipSeconds * 10) / 10, at: Date.now() }, ...(s.open ?? [])].slice(0, 5)));
      off();
    });
    return () => void off();
  }, [engine, openedAt, store]);

  // Playing: frames drawn while it plays, kept when a play of 2 s or more stops.
  useEffect(() => {
    if (!engine) return;
    let frames: number[] = [];
    let was = false;
    const offFrame = engine.onFrame(() => {
      if (engine.playing) frames.push(performance.now());
    });
    const offTime = engine.subscribe((_t, playing) => {
      if (was && !playing && frames.length > 1 && frames[frames.length - 1] - frames[0] >= 2000) {
        const doc = store.getState().doc;
        const fps = framesPerSecond(frames);
        noteSpeed((s) => void (s.playback = {
          fps: Math.round(fps * 10) / 10,
          overlays: allLayers(doc).length,
          effects: mainTrack(doc).items.reduce((n, it) => n + (it.effects?.length ?? 0), 0),
          videos: doc.tracks.filter((t) => t.kind === "video").reduce((n, t) => n + t.items.length, 0),
          at: Date.now(),
        }));
      }
      if (playing && !was) frames = [];
      was = playing;
    });
    return () => {
      offFrame();
      offTime();
    };
  }, [engine, store]);

  // Dragging on the timeline: screen frames from pressing to letting go.
  useEffect(() => {
    let raf = 0;
    let frames: number[] = [];
    let moved = false;
    const tick = (t: number) => {
      frames.push(t);
      raf = requestAnimationFrame(tick);
    };
    const down = (e: PointerEvent) => {
      if (!(e.target instanceof Element) || !e.target.closest('[data-tour="timeline"]')) return;
      frames = [];
      moved = false;
      raf = requestAnimationFrame(tick);
    };
    const move = () => void (moved = true);
    const up = () => {
      if (!raf) return;
      cancelAnimationFrame(raf);
      raf = 0;
      if (moved && frames.length > 1 && frames[frames.length - 1] - frames[0] >= 500) {
        const fps = framesPerSecond(frames);
        const items = itemCount(store.getState().doc);
        noteSpeed((s) => void (s.drag = { fps: Math.round(fps * 10) / 10, items, at: Date.now() }));
      }
    };
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("pointermove", move, true);
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", up, true);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", up, true);
    };
  }, [store]);

  // Clicks and keys: the browser's Event Timing gives, for each one that took 16 ms or more, the time from the
  // press to the next picture on screen; the quicker ones are counted at 8 ms. And memory.
  useEffect(() => {
    const slow = new Map<number, number>(); // interaction -> its longest event
    let presses = 0;
    let worstMb = 0;
    let observer: PerformanceObserver | null = null;
    try {
      observer = new PerformanceObserver((list) => {
        for (const e of list.getEntries() as EventEntry[]) if (e.interactionId) slow.set(e.interactionId, Math.max(slow.get(e.interactionId) ?? 0, e.duration));
      });
      observer.observe({ type: "event", durationThreshold: 16 } as PerformanceObserverInit);
    } catch {
      observer = null; // a browser without Event Timing: nothing measured
    }
    const press = () => void presses++;
    window.addEventListener("pointerdown", press, true);
    window.addEventListener("keydown", press, true);
    const save = () => {
      const mem = (performance as Performance & { memory?: { usedJSHeapSize: number } }).memory;
      if (mem) worstMb = Math.max(worstMb, mem.usedJSHeapSize / 1048576);
      const times = [...slow.values()];
      const all = [...times, ...new Array<number>(Math.max(0, presses - times.length)).fill(8)];
      noteSpeed((s) => {
        if (observer && all.length) s.response = { p95: Math.round(percentile(all, 0.95)), worst: Math.round(Math.max(...all)), count: all.length, at: Date.now() };
        if (worstMb) s.memory = { mb: Math.round(worstMb), at: Date.now() };
      });
    };
    const every = window.setInterval(save, 10_000);
    window.addEventListener("pagehide", save);
    return () => {
      save();
      window.clearInterval(every);
      window.removeEventListener("pagehide", save);
      window.removeEventListener("pointerdown", press, true);
      window.removeEventListener("keydown", press, true);
      observer?.disconnect();
    };
  }, []);
}
