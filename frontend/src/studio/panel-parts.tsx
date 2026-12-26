// Parts the inspector's panels share: a titled section, a time field with frame steps, and the framing names.
import { useState, type KeyboardEvent, type ReactNode } from "react";
import type { FramingMode } from "../api/client";
import { Button } from "../ui";
import { formatClock } from "./geometry";

export const FRAMINGS: { value: FramingMode; label: string; help: string }[] = [
  { value: "auto", label: "Automatic", help: "Follows the person talking, or shows the whole picture when nobody is on screen." },
  { value: "face", label: "Follow the speaker", help: "Always keeps a face in the frame." },
  { value: "center", label: "Middle", help: "Shows the middle of the picture." },
  { value: "fit", label: "Whole picture", help: "Shows everything, with the space around it filled." },
  { value: "split", label: "Two people", help: "One person above the other, for two people talking." },
  { value: "manual", label: "My choice", help: "Drag the picture on the preview to frame it." },
];


export function Section({ title, children, aside }: { title: string; children?: ReactNode; aside?: ReactNode }) {
  return (
    <section className="border-b border-line px-4 py-4 last:border-b-0">
      <div className={`${children ? "mb-3 " : ""}flex items-center gap-2`}>
        <h2 className="flex-1 font-display text-base font-semibold">{title}</h2>
        {aside}
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

/** A time in the video, typed as seconds (m:ss.f also works), with buttons for one frame earlier or later. */
export function TimeField({ label, value, fps, onChange }: { label: string; value: number; fps: number; onChange: (t: number, group?: string) => void }) {
  const [text, setText] = useState<string | null>(null);
  const shown = text ?? formatClock(value);
  const commit = () => {
    if (text === null) return;
    const m = text.trim().match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
    if (m) onChange((m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]));
    setText(null);
  };
  const id = label.replace(/\W+/g, "-").toLowerCase();
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="flex-1 text-sm text-muted">
        {label}
      </label>
      <Button size="sm" variant="quiet" aria-label={`${label}: one frame earlier`} onClick={() => onChange(value - 1 / fps, `frame-${id}`)}>
        −
      </Button>
      <input
        id={id}
        value={shown}
        inputMode="decimal"
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
          if (e.key === "Enter") commit();
          if (e.key === "Escape") setText(null);
        }}
        className="h-8 w-24 rounded-md border border-control-edge bg-bay px-2 text-right text-sm tabular-nums"
      />
      <Button size="sm" variant="quiet" aria-label={`${label}: one frame later`} onClick={() => onChange(value + 1 / fps, `frame-${id}`)}>
        +
      </Button>
    </div>
  );
}
