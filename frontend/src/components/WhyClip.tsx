// "Why this clip" (brief section 6.3): what a clip's score is made of, in plain words, with the words each part is
// about highlighted in the transcript, and the weak points named. No mysterious numbers: the parts add up.
import { useEffect, useMemo, useState } from "react";
import { api, toFriendly, type ClipOut, type FriendlyError, type TranscriptWindow, type Why, type WhyPart } from "../api/client";
import { Button, Dialog, ErrorPanel, Spinner } from "../ui";
import { ScoreMeter } from "./ClipCard";
import { Swatch, speakerLabel } from "./Speakers";

const SOURCE: Record<string, string> = {
  free: "Measured by ClipMaker from the words and the sound of the video.",
  ai: "Judged by the AI from the transcript: how the clip opens, how it pays off, and whether it makes sense on its own.",
  visual: "This video has no talking, so the clip was picked by what you see and hear.",
};

function signed(n: number): string {
  const r = Math.round(n * 10) / 10;
  const s = Number.isInteger(r) ? String(Math.abs(r)) : Math.abs(r).toFixed(1);
  return `${r < 0 ? "−" : "+"}${s}`;
}

function PartRow({ part, active, onActivate }: { part: WhyPart; active: boolean; onActivate: () => void }) {
  const weak = part.kind === "weak";
  const share = part.max_points > 0 ? Math.max(0, Math.min(1, part.points / part.max_points)) : 0;
  const hasWords = (part.spans ?? []).length > 0;
  const body = (
    <>
      <span className={`tabular w-12 shrink-0 text-right text-base font-semibold ${weak && part.points < 0 ? "text-danger" : part.points > 0 ? "text-paper" : "text-muted"}`}>
        {part.points !== 0 ? signed(part.points) : "·"}
      </span>
      <span className="min-w-0 flex-1">
        <span className={`block text-base font-semibold ${part.kind === "info" ? "text-muted" : ""}`}>{part.label}</span>
        {part.detail && <span className="mt-0.5 block text-sm text-muted">{part.detail}</span>}
      </span>
      {part.max_points > 0 && (
        <span className="mt-2 hidden h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-raised sm:block" title={`${Math.round(part.points)} of ${Math.round(part.max_points)} points`}>
          <span className={`block h-full rounded-full ${weak ? "bg-danger" : "bg-amber"}`} style={{ width: `${share * 100}%` }} />
        </span>
      )}
    </>
  );
  if (!hasWords) return <li className="flex items-start gap-3 rounded-md px-2 py-2">{body}</li>;
  return (
    <li>
      <button
        type="button"
        aria-pressed={active}
        onClick={onActivate}
        className={`flex w-full items-start gap-3 rounded-md px-2 py-2 text-left hover:bg-raised ${active ? "bg-raised outline-1 outline-amber" : ""}`}
        title="Show these words in the transcript"
      >
        {body}
      </button>
    </li>
  );
}

function Words({ window: w, parts, active }: { window: TranscriptWindow; parts: WhyPart[]; active: number | null }) {
  const spans = (active === null ? parts : [parts[active]]).flatMap((p) => (p.spans ?? []).map(([a, b]) => ({ a, b, weak: p.kind === "weak" })));
  const byId = new Map((w.speakers ?? []).map((s) => [s.id, s]));
  let lastSpeaker: number | null | undefined;
  return (
    <p className="text-base leading-relaxed">
      {w.words.map((word) => {
        const hit = spans.find((s) => word.end > s.a + 0.02 && word.start < s.b - 0.02);
        const sp = word.speaker != null ? byId.get(word.speaker) : undefined;
        const newVoice = sp && word.speaker !== lastSpeaker;
        lastSpeaker = word.speaker;
        return (
          <span key={word.i}>
            {newVoice && (
              <span className="mr-1 inline-flex translate-y-[-1px] items-center gap-1 rounded-full bg-raised px-2 py-0.5 text-xs font-semibold">
                <Swatch color={sp!.color} size={7} />
                {speakerLabel(sp!)}
              </span>
            )}
            <span className={hit ? (hit.weak ? "rounded-sm bg-danger/25 text-paper underline decoration-danger decoration-wavy underline-offset-4" : "rounded-sm bg-amber/25 text-paper") : "text-muted"}>{word.text}</span>{" "}
          </span>
        );
      })}
    </p>
  );
}

export function WhyDialog({ clip, open, onClose }: { clip: ClipOut; open: boolean; onClose: () => void }) {
  const [why, setWhy] = useState<Why | null>(clip.why ?? null);
  const [words, setWords] = useState<TranscriptWindow | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    if (!open) return;
    let live = true;
    setError(null);
    (clip.why ? Promise.resolve(clip.why) : api.why(clip.id))
      .then((w) => live && setWhy(w))
      .catch((e) => live && setError(toFriendly(e)));
    api.words(clip.project_id, clip.start, clip.end)
      .then((w) => live && setWords(w))
      .catch(() => live && setWords(null));
    return () => {
      live = false;
    };
  }, [open, clip.id, clip.why, clip.project_id, clip.start, clip.end]);

  const { main, weak } = useMemo(() => {
    const parts = why?.parts ?? [];
    return {
      main: parts.map((p, n) => ({ p, n })).filter(({ p }) => p.kind !== "weak" || p.max_points > 0),
      weak: parts.map((p, n) => ({ p, n })).filter(({ p }) => p.kind === "weak" && p.max_points === 0),
    };
  }, [why]);
  const sum = (why?.parts ?? []).reduce((a, p) => a + p.points, 0);
  const title = clip.title || `Clip ${clip.rank}`;

  return (
    <Dialog open={open} title="Why this clip" onClose={onClose} wide actions={<Button onClick={onClose}>Close</Button>}>
      <p className="text-base font-semibold">{title}</p>
      {error && <ErrorPanel compact error={error} />}
      {!why && !error && (
        <div className="py-8">
          <Spinner label="Working out why" />
        </div>
      )}
      {why && (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
            <ScoreMeter score={why.total} large />
            <span className="text-sm text-muted">
              {why.measured
                ? "The score this clip was given when it was picked."
                : why.capped
                  ? `The parts add up to ${Math.round(sum)}; a score stays between 0 and 100.`
                  : "The parts below add up to this score."}
            </span>
          </div>
          {why.learned && <p className="mt-3 rounded-md bg-panel px-3 py-2 text-base">{why.learned}</p>}
          <ul className="mt-4 space-y-0.5" aria-label="What the score is made of">
            {main.map(({ p, n }) => (
              <PartRow key={n} part={p} active={active === n} onActivate={() => setActive(active === n ? null : n)} />
            ))}
          </ul>
          {weak.length > 0 && (
            <>
              <h3 className="mt-5 px-2 text-sm font-semibold uppercase tracking-wide text-muted">Weak points</h3>
              <ul className="mt-1 space-y-0.5" aria-label="Weak points">
                {weak.map(({ p, n }) => (
                  <PartRow key={n} part={p} active={active === n} onActivate={() => setActive(active === n ? null : n)} />
                ))}
              </ul>
            </>
          )}
          <p className="mt-4 px-2 text-sm text-muted">
            {SOURCE[why.source] ?? SOURCE.free}
            {why.measured && " It was picked before ClipMaker explained its picks, so these parts were measured afterwards."}
          </p>
          {words && words.words.length > 0 && (
            <section className="mt-5 rounded-lg bg-panel p-4" aria-label="The clip's words">
              <h3 className="mb-2 text-sm font-semibold text-muted">
                {active === null ? "What is said, with the words each part is about" : `Words for “${why.parts[active].label}”`}
              </h3>
              <Words window={words} parts={why.parts} active={active} />
            </section>
          )}
        </>
      )}
    </Dialog>
  );
}
