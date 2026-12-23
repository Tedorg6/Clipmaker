// Trim: drag the handles, nudge by a tenth of a second, or click words in the transcript.
import type { WindowWord } from "../api/client";
import { Button } from "../components/ui";
import type { VideoClock } from "./clock";
import { snapToWord, wordInside, type Draft, type SetDraft } from "./draft";
import { clamp, formatClock } from "./geometry";
import Timeline, { MAX_LENGTH, MIN_LENGTH, type StripInfo, type Wave } from "./Timeline";

export default function TrimTab({
  draft,
  setDraft,
  view,
  words,
  sentenceStarts,
  wave,
  strip,
  stripBase,
  clock,
  duration,
  onSeek,
  onTooShort,
}: {
  draft: Draft;
  setDraft: SetDraft;
  view: [number, number];
  words: WindowWord[] | null;
  sentenceStarts: number[];
  wave: Wave | null;
  strip: StripInfo | null;
  stripBase: string;
  clock: VideoClock;
  duration: number;
  onSeek: (t: number) => void;
  onTooShort: (message: string) => void;
}) {
  const { start, end } = draft;
  const all = words ?? [];

  const setEdge = (edge: "start" | "end", t: number, kind: string) => {
    setDraft((d) => {
      if (edge === "start") return { ...d, start: Math.round(clamp(t, Math.max(0, d.end - MAX_LENGTH), d.end - MIN_LENGTH) * 1000) / 1000 };
      return { ...d, end: Math.round(clamp(t, d.start + MIN_LENGTH, Math.min(duration, d.start + MAX_LENGTH)) * 1000) / 1000 };
    }, kind);
  };

  const onTrim = (edge: "start" | "end", t: number, done: boolean) => {
    // While dragging follow the pointer; on letting go, don't cut a word in half.
    setEdge(edge, done ? snapToWord(all, t) : t, `drag-${edge}`);
    if (done) onSeek(edge === "start" ? snapToWord(all, t) : Math.max(start, snapToWord(all, t) - 1.5));
  };

  const nudge = (edge: "start" | "end", by: number) => {
    setEdge(edge, (edge === "start" ? start : end) + by, `nudge-${edge}`);
    onSeek(edge === "start" ? start + by : Math.max(start, end + by - 1.5));
  };

  const clickWord = (w: WindowWord) => {
    let edge: "start" | "end";
    if (w.end <= start + 0.01) edge = "start";
    else if (w.start >= end - 0.01) edge = "end";
    else edge = w.start - start < end - w.end ? "start" : "end";
    const t = edge === "start" ? w.start : w.end;
    const length = edge === "start" ? end - t : t - start;
    if (length < MIN_LENGTH) {
      onTooShort(`A clip needs to be at least ${MIN_LENGTH} seconds long.`);
      return;
    }
    if (length > MAX_LENGTH) {
      onTooShort(`A clip can be at most ${MAX_LENGTH / 60} minutes long.`);
      return;
    }
    setEdge(edge, t, "");
    onSeek(edge === "start" ? t : Math.max(start, t - 1.5));
  };

  const startInside = wordInside(all, start);
  const endInside = wordInside(all, end);

  // Words in paragraphs (a new one where a sentence starts), only those in view.
  const shown = all.filter((w) => w.end >= view[0] && w.start <= view[1]);
  const starts = new Set(sentenceStarts.map((t) => Math.round(t * 100)));
  const paragraphs: WindowWord[][] = [];
  for (const w of shown) {
    if (!paragraphs.length || starts.has(Math.round(w.start * 100))) paragraphs.push([]);
    paragraphs[paragraphs.length - 1].push(w);
  }

  const edgeControls = (edge: "start" | "end") => {
    const value = edge === "start" ? start : end;
    const name = edge === "start" ? "Start" : "End";
    return (
      <div className="flex items-center gap-2">
        <span className="w-12 text-sm font-medium text-muted">{name}</span>
        <span className="w-16 font-semibold tabular-nums">{formatClock(value)}</span>
        <Button size="sm" onClick={() => nudge(edge, -0.1)}>
          −0.1 s<span className="sr-only">: {name.toLowerCase()} 0.1 seconds earlier</span>
        </Button>
        <Button size="sm" onClick={() => nudge(edge, 0.1)}>
          +0.1 s<span className="sr-only">: {name.toLowerCase()} 0.1 seconds later</span>
        </Button>
      </div>
    );
  };

  return (
    <div className="space-y-5">
      <Timeline view={view} start={start} end={end} wave={wave} strip={strip} stripBase={stripBase} clock={clock} onSeek={onSeek} onTrim={onTrim} />
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        {edgeControls("start")}
        {edgeControls("end")}
        <span className="text-sm text-muted">
          Length <span className="font-semibold text-ink tabular-nums">{(end - start).toFixed(1)} s</span>
        </span>
      </div>
      {(startInside || endInside) && (
        <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-accent/50 bg-accent/10 px-4 py-3 text-sm">
          <span>
            {startInside && endInside
              ? "Both ends cut through a word."
              : startInside
                ? `The start cuts through the word “${startInside.text.trim()}”.`
                : `The end cuts through the word “${endInside!.text.trim()}”.`}
          </span>
          <Button
            size="sm"
            onClick={() =>
              setDraft((d) => ({
                ...d,
                start: startInside ? startInside.start : d.start,
                end: endInside ? endInside.end : d.end,
              }))
            }
          >
            Keep whole words
          </Button>
        </div>
      )}
      <div>
        <h2 className="font-semibold">What's said</h2>
        {words === null ? (
          <p className="mt-2 text-muted">Loading the words…</p>
        ) : shown.length === 0 ? (
          <p className="mt-2 text-muted">No words were heard here, so use the handles above to choose the start and end.</p>
        ) : (
          <>
            <p className="mt-1 text-sm text-muted">Click a word to start or end the clip there. Words in the clip are highlighted.</p>
            <div className="mt-3 max-h-[22rem] space-y-3 overflow-y-auto rounded-2xl border border-line p-4 leading-8">
              {paragraphs.map((para, i) => (
                <p key={i}>
                  {para.map((w) => {
                    const inClip = (w.start + w.end) / 2 >= start && (w.start + w.end) / 2 <= end;
                    return (
                      <button
                        key={w.i}
                        type="button"
                        onClick={() => clickWord(w)}
                        title={formatClock(w.start)}
                        className={`mr-1 rounded-md px-0.5 transition-colors hover:outline hover:outline-2 hover:outline-accent-strong ${
                          inClip ? "bg-accent/30 text-ink" : "text-muted"
                        }`}
                      >
                        {w.text.trim()}
                      </button>
                    );
                  })}
                </p>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
