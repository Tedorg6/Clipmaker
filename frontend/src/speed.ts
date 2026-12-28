// Speed on this computer: what the editor measures while you work, kept in this browser for Settings to show
// next to the targets. Nothing leaves the computer.
import { formatClock } from "./studio/geometry";

export type SpeedLog = {
  /** From opening a clip to its first picture, newest first. */
  open?: { seconds: number; clipSeconds: number; at: number }[];
  /** How long clicks and key presses took to show on screen (the browser's own measure), in milliseconds. */
  response?: { p95: number; worst: number; count: number; at: number };
  /** Frames a second while dragging on the timeline, and how many items it had. */
  drag?: { fps: number; items: number; at: number };
  /** Frames a second of the preview while playing, and what was on it. */
  playback?: { fps: number; overlays: number; effects: number; videos: number; at: number };
  /** The most memory the editor's own scripts used (Chrome and Edge only; video decoding is counted apart). */
  memory?: { mb: number; at: number };
};

const KEY = "clipmaker-speed";

export function readSpeed(): SpeedLog {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}") as SpeedLog;
  } catch {
    return {};
  }
}

export function noteSpeed(change: (s: SpeedLog) => void): void {
  const s = readSpeed();
  change(s);
  try {
    localStorage.setItem(KEY, JSON.stringify(s));
  } catch {
    /* full or private: the numbers just aren't kept */
  }
}

export function clearSpeed(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* nothing kept */
  }
}

/** The value below which `p` of the numbers fall (0 to 1). */
export function percentile(values: number[], p: number): number {
  if (!values.length) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(p * sorted.length) - 1))];
}

/** Frames a second from the times of frames drawn (milliseconds), or 0 with fewer than two. */
export function framesPerSecond(times: number[]): number {
  if (times.length < 2) return 0;
  return ((times.length - 1) * 1000) / (times[times.length - 1] - times[0]);
}

// --- the targets (the brief's speed section) next to what was measured ----------------------------------------

export type Exported = { quality: string; clip_seconds: number; seconds: number; finished_at: number };
export type Row = { what: string; target: string; got: string | null; met: boolean | null; how: string };

const clock = (s: number) => formatClock(Math.round(s), false);

export function speedRows(log: SpeedLog, exports: Exported[]): Row[] {
  const open = log.open?.[0];
  const draft = exports.find((e) => e.quality === "draft");
  const ratio = draft ? draft.seconds / draft.clip_seconds : 0;
  return [
    {
      what: "Opening a clip in the editor", target: "under 2 s for a 60-second clip",
      got: open ? `${open.seconds.toFixed(1)} s for a ${clock(open.clipSeconds)} clip` : null,
      met: open ? open.seconds < 2 : null, how: "Open a clip in the editor.",
    },
    {
      what: "Clicks and key presses", target: "on screen within 100 ms",
      got: log.response ? `95% within ${log.response.p95} ms (slowest ${log.response.worst} ms, of ${log.response.count})` : null,
      met: log.response ? log.response.p95 <= 100 : null, how: "Edit for a minute in Chrome or Edge.",
    },
    {
      what: "Dragging on the timeline", target: "near 60 frames a second, with 300 items",
      got: log.drag ? `${Math.round(log.drag.fps)} frames a second with ${log.drag.items} items` : null,
      met: log.drag ? log.drag.fps >= 50 : null, how: "Drag a piece or the playhead on the timeline.",
    },
    {
      what: "The preview while playing", target: "30 frames a second or more, with one video, three layers and one effect",
      got: log.playback ? `${Math.round(log.playback.fps)} frames a second with ${log.playback.overlays} ${log.playback.overlays === 1 ? "layer" : "layers"} and ${log.playback.effects} ${log.playback.effects === 1 ? "effect" : "effects"}` : null,
      met: log.playback ? log.playback.fps >= 29 : null, how: "Play a clip for a few seconds.",
    },
    {
      what: "Memory", target: "under about 1.5 GB",
      got: log.memory ? `${log.memory.mb} MB for the editor's scripts (video decoding not counted)` : null,
      met: log.memory ? log.memory.mb < 1536 : null, how: "Edit for a minute in Chrome or Edge.",
    },
    {
      what: "A Draft export", target: "under 3 times the clip's length",
      got: draft ? `${clock(draft.clip_seconds)} clip in ${clock(draft.seconds)} (${ratio.toFixed(1)} times its length)` : null,
      met: draft ? ratio < 3 : null, how: "Export a clip as Draft.",
    },
  ];
}

export function speedTable(rows: Row[], when: Date, browser: string): string {
  const line = (cells: string[]) => `| ${cells.join(" | ")} |`;
  return [
    `Measured on this computer on ${when.toLocaleDateString()} (${browser}).`,
    "",
    line(["", "Target", "Measured", ""]),
    line(["---", "---", "---", "---"]),
    ...rows.map((r) => line([r.what, r.target, r.got ?? "not measured yet", r.met === null ? "" : r.met ? "met" : "slower"])),
  ].join("\n");
}
