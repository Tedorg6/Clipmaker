// Smart tools: take out filler words, shorten pauses, fit the clip to a length, zoom at every other cut, and
// (with an Anthropic key) title ideas and key words. Every tool shows what it would do first; nothing changes
// until you apply it, and one Undo takes it back.
import { useEffect, useMemo, useRef, useState } from "react";
import { Wand2 } from "lucide-react";
import { api, toFriendly, type FillerOut, type FitOut, type PauseOut, type SwearOut, type WindowWord } from "../api/client";
import { Button, Segmented, Slider, Toggle, toast } from "../ui";
import LengthWheel from "../wheel/LengthWheel";
import { TARGET_VALUES, type WheelValue } from "../wheel/physics";
import { dollars, useAi, type Ai } from "./ai";
import { clipWords, cutSentences, cutSource, cutWordNumbers } from "./caption-ops";
import { KeyWordHighlights } from "./CaptionsPanel";
import type { Doc } from "./doc";
import { formatClock } from "./geometry";
import { findHook, setHook, TEXT_PRESETS } from "./overlay-ops";
import { Section } from "./panel-parts";
import type { PreviewEngine } from "./preview/engine";
import { useEditor, type EditorStore } from "./store";
import { selectAdded } from "./keys";
import { addTeaser, removeTeaser, teaserLength, teaserPiece } from "./teaser";

type Props = { store: EditorStore; engine: PreviewEngine | null; clipId: number; words: WindowWord[]; hasSpeech: boolean; swears?: SwearOut | null };

/** Something found for a doc: when the clip changes, the list no longer fits it and goes. */
function useFound<T>(doc: Doc): [T | null, (v: T | null) => void] {
  const [found, setFound] = useState<{ v: T; doc: Doc } | null>(null);
  return [found && found.doc === doc ? found.v : null, (v) => setFound(v === null ? null : { v, doc })];
}

const seconds = (s: number) => `${s < 10 ? s.toFixed(1) : Math.round(s)} s`;

function Problem({ text }: { text: string | null }) {
  return text ? <p className="text-sm text-danger" role="alert">{text}</p> : null;
}

const friendly = (e: unknown) => {
  const f = toFriendly(e);
  return f.message ? `${f.title} ${f.message}` : f.title;
};

export default function SmartDrawer({ store, engine, clipId, words, hasSpeech, swears = null }: Props) {
  const doc = useEditor(store, (s) => s.doc);
  const ai = useAi();
  if (!hasSpeech) {
    return (
      <div className="px-4 pb-6 pt-3">
        <p className="text-sm text-muted">These tools work from what is said, and no one speaks in this video.</p>
        <JumpZoom store={store} doc={doc} />
      </div>
    );
  }
  return (
    <div className="pb-6">
      <Fillers store={store} engine={engine} clipId={clipId} words={words} doc={doc} />
      <Pauses store={store} engine={engine} clipId={clipId} doc={doc} />
      <FitToLength store={store} clipId={clipId} words={words} doc={doc} ai={ai} />
      <Section title="Jump-cut zoom"><JumpZoom store={store} doc={doc} /></Section>
      <Teaser store={store} engine={engine} clipId={clipId} doc={doc} />
      <Swears store={store} engine={engine} swears={swears} />
      <HookTitles store={store} engine={engine} clipId={clipId} words={words} doc={doc} ai={ai} />
      <AiHelpers store={store} clipId={clipId} words={words} doc={doc} ai={ai} />
    </div>
  );
}

// --- swear words (brief section 6.5) -------------------------------------------------------------------------

const SWEAR_SOUND: { value: "leave" | "mute" | "bleep"; label: string }[] = [
  { value: "leave", label: "Leave" },
  { value: "mute", label: "Mute" },
  { value: "bleep", label: "Bleep" },
];

function Swears({ store, engine, swears }: { store: EditorStore; engine: PreviewEngine | null; swears: SwearOut | null }) {
  // The clip's own choice is read from the edit itself (the server's answer comes a moment later).
  const own = useEditor(store, (s) => s.doc.clean);
  if (!swears) return null;
  const found = swears.words;
  const now = own ?? { audio: swears.audio, stars: swears.stars };
  const choose = (audio: "leave" | "mute" | "bleep", stars: boolean) => {
    const label = audio === "leave" ? (stars ? "Starred swear words in the captions" : "Left swear words as they are")
      : `${audio === "mute" ? "Muted" : "Bleeped"} swear words${stars ? " and starred them" : ""}`;
    store.getState().edit(label, (d) => void (d.clean = { audio, stars }));
  };
  const follow = () => store.getState().edit("Swear words follow the settings", (d) => void (d.clean = null));
  return (
    <Section title="Swear words">
      {found.length === 0 ? (
        <p className="text-sm text-muted">No word from your swear word list is said in this clip. Change the list in Settings.</p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm">
            {found.length === 1 ? "1 swear word" : `${found.length} swear words`} in this clip:{" "}
            {found.map(([t, , word], n) => (
              <span key={n}>
                {n > 0 && ", "}
                <button type="button" className="tabular font-semibold underline-offset-4 hover:underline" onClick={() => engine?.seek(Math.max(0, t - 0.6))}>
                  “{word.replace(/^[^\p{L}\p{N}*]+|[^\p{L}\p{N}*]+$/gu, "")}” at {formatClock(t)}
                </button>
              </span>
            ))}
          </p>
          <Segmented
            label="In the sound"
            value={now.audio}
            options={SWEAR_SOUND}
            onChange={(v) => choose(v as "leave" | "mute" | "bleep", now.stars)}
          />
          <Toggle label="Star them in the captions" hint="“f***” in the captions and the subtitles file." checked={now.stars} onChange={(v) => choose(now.audio, v)} />
          <p className="text-sm text-muted">
            {own ? (
              <>
                This clip's own choice.{" "}
                <button type="button" className="font-semibold text-paper underline underline-offset-4" onClick={follow}>Use the settings instead</button>
              </>
            ) : (
              "From your settings for downloads. A change here is for this clip only."
            )}
          </p>
        </div>
      )}
    </Section>
  );
}

// --- teaser opening (brief section 6.2) ---------------------------------------------------------------------

type TeaserFound = { text: string; t: number; s0: number; s1: number; reasons: string[] } | false;

function Teaser({ store, engine, clipId, doc }: { store: EditorStore; engine: PreviewEngine | null; clipId: number; doc: Doc }) {
  const [found, setFound] = useFound<TeaserFound>(doc);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stopAt = useRef<(() => void) | null>(null);
  useEffect(() => () => stopAt.current?.(), []);
  const piece = teaserPiece(doc);

  const find = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.teaser(clipId, store.getState().doc);
      setFound(r.found ? { text: r.text, t: r.t, s0: r.source_start, s1: r.source_end, reasons: r.reasons } : false);
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };
  /** Play a stretch of the timeline, then stop. */
  const listen = (from: number, length: number) => {
    if (!engine) return;
    stopAt.current?.();
    engine.seek(from);
    engine.play();
    let started = false;
    const off = engine.subscribe((t, playing) => {
      if (playing) started = true;
      if ((started && !playing) || t >= from + length) {
        if (playing) engine.pause();
        off();
        stopAt.current = null;
      }
    });
    stopAt.current = off;
  };
  const add = () => {
    if (!found) return;
    let ok = false;
    store.getState().edit("Added a teaser opening", (d) => void (ok = addTeaser(d, found.s0, found.s1)));
    if (!ok) setError("That moment isn't in the clip as it is now. Find a teaser again.");
    else {
      toast("The clip now opens with the teaser. Undo takes it out.");
      listen(0, teaserLength(store.getState().doc) + 1.5);
    }
  };
  const remove = () => {
    store.getState().edit("Removed the teaser opening", (d) => void removeTeaser(d));
  };

  return (
    <Section title="Teaser opening">
      {piece ? (
        <div className="space-y-3">
          <p className="text-sm">The clip opens with a teaser from later on, then starts from the beginning.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => listen(0, teaserLength(doc) + 1.5)} disabled={!engine}>Play the opening</Button>
            <Button size="sm" variant="quiet" onClick={remove}>Remove teaser</Button>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-muted">Show the best two or three seconds of the payoff first, as a taste of what's coming, then play the clip from the start. You choose whether to use it.</p>
          {found === null && <Button size="sm" onClick={find} busy={busy} icon={Wand2}>Suggest a teaser</Button>}
          {found === false && (
            <p className="text-sm text-muted">
              No short, complete line in the second half of this clip would work as a teaser.{" "}
              <button type="button" className="font-semibold text-paper underline underline-offset-4" onClick={find}>Look again</button>
            </p>
          )}
          {found && (
            <div className="rounded-md bg-raised p-3">
              <p className="text-base font-semibold">“{found.text}”</p>
              <p className="tabular mt-1 text-sm text-muted">
                At {formatClock(found.t)}, {seconds(found.s1 - found.s0)}
                {found.reasons.length > 0 && ` · ${found.reasons.join(", ")}`}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button size="sm" onClick={() => listen(found.t, found.s1 - found.s0 + 0.2)} disabled={!engine}>Listen</Button>
                <Button size="sm" variant="primary" onClick={add}>Open with this</Button>
                <Button size="sm" variant="quiet" onClick={() => setFound(null)}>Not this</Button>
              </div>
            </div>
          )}
          <Problem text={error} />
        </div>
      )}
    </Section>
  );
}

// --- filler words --------------------------------------------------------------------------------------------

function Fillers({ store, engine, clipId, words, doc }: Omit<Props, "hasSpeech"> & { doc: Doc }) {
  const [found, setFound] = useFound<FillerOut[]>(doc);
  const [off, setOff] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const find = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.findFillers(clipId, store.getState().doc);
      setFound(r.fillers);
      setOff(new Set());
      if (!r.fillers.length) toast("No filler words or stumbles found.");
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };
  const chosen = (found ?? []).filter((_, n) => !off.has(n));
  const apply = () => {
    let n = 0;
    const label = chosen.length === 1 ? "Removed a filler word" : `Removed ${chosen.length} filler words`;
    store.getState().edit(label, (d) => void (n = cutWordNumbers(d, clipWords(d, words), chosen.flatMap((f) => f.words))));
    if (n === 0) setError("A clip needs at least a moment of video, so these can't all go.");
    else toast(`${label}. Undo puts ${chosen.length === 1 ? "it" : "them"} back.`);
  };
  return (
    <Section title="Remove filler words">
      <p className="text-sm text-muted">Finds “um”, “uh”, “er”, “ah”, “hmm” and words said twice by mistake. “Like” and “so” are never taken out for you.</p>
      {found && found.length > 0 ? (
        <>
          <ul className="max-h-60 space-y-1 overflow-y-auto" aria-label="Filler words found">
            {found.map((f, n) => (
              <li key={`${f.t}-${n}`} className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-amber-fill" checked={!off.has(n)} aria-label={`Remove “${f.text}” at ${formatClock(f.t)}`}
                  onChange={(e) => setOff((o) => {
                    const s = new Set(o);
                    if (e.target.checked) s.delete(n);
                    else s.add(n);
                    return s;
                  })} />
                <button type="button" className="w-12 shrink-0 text-left tabular-nums text-muted underline-offset-2 hover:underline" onClick={() => engine?.seek(Math.max(0, f.t - 0.6))}
                  aria-label={`Play from ${formatClock(f.t)}`}>{formatClock(f.t)}</button>
                <span className="min-w-0">
                  <span className="text-muted">{f.before} </span>
                  <span className={`rounded-sm px-0.5 font-semibold ${off.has(n) ? "" : "bg-amber-fill text-amber-ink line-through"}`}>{f.text}</span>
                  <span className="text-muted"> {f.after}</span>
                  {f.kind === "repeat" && <span className="ml-1 text-xs text-muted">(said twice)</span>}
                </span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" disabled={!chosen.length} onClick={apply}>
              {chosen.length === 1 ? "Remove 1" : `Remove ${chosen.length}`}
            </Button>
            <Button size="sm" variant="quiet" onClick={() => setFound(null)}>Cancel</Button>
          </div>
        </>
      ) : (
        <Button size="sm" busy={busy} onClick={() => void find()}>Find filler words</Button>
      )}
      <Problem text={error} />
    </Section>
  );
}

// --- pauses ----------------------------------------------------------------------------------------------------

function Pauses({ store, engine, clipId, doc }: { store: EditorStore; engine: PreviewEngine | null; clipId: number; doc: Doc }) {
  const [minLength, setMinLength] = useState(0.6);
  const [found, setFound] = useFound<PauseOut[]>(doc);
  const [off, setOff] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const find = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.findPauses(clipId, store.getState().doc, minLength);
      setFound(r.pauses);
      setOff(new Set());
      if (!r.pauses.length) toast(`No pauses longer than ${minLength.toFixed(1)} seconds.`);
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };
  const chosen = (found ?? []).filter((_, n) => !off.has(n));
  const saves = chosen.reduce((a, p) => a + p.saves, 0);
  const apply = () => {
    const label = chosen.length === 1 ? "Shortened a pause" : `Shortened ${chosen.length} pauses`;
    const cuts = chosen.flatMap((p) => p.cuts).sort((a, b) => b[0] - a[0]);
    store.getState().edit(label, (d) => {
      for (const [a, b] of cuts) cutSource(d, a, b);
    });
    toast(`${label}: the clip is ${seconds(saves)} shorter.`);
  };
  const where = (p: PauseOut) => (p.where === "start" ? "Before the first word" : p.where === "end" ? "After the last word" : `“…${p.before}” → “${p.after}…”`);
  return (
    <Section title="Remove pauses">
      <Slider label="Pauses longer than" value={minLength} min={0.3} max={2} step={0.1} unit="s" onChange={setMinLength} />
      {found && found.length > 0 ? (
        <>
          <p className="text-sm text-muted">Each one is shortened to a natural gap. A pause that was cut over stays a single pause.</p>
          <ul className="max-h-60 space-y-1 overflow-y-auto" aria-label="Pauses found">
            {found.map((p, n) => (
              <li key={`${p.t}-${n}`} className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-amber-fill" checked={!off.has(n)} aria-label={`Shorten the ${p.length.toFixed(1)} second pause at ${formatClock(p.t)}`}
                  onChange={(e) => setOff((o) => {
                    const s = new Set(o);
                    if (e.target.checked) s.delete(n);
                    else s.add(n);
                    return s;
                  })} />
                <button type="button" className="w-12 shrink-0 text-left tabular-nums text-muted underline-offset-2 hover:underline" onClick={() => engine?.seek(Math.max(0, p.t - 0.8))}
                  aria-label={`Play from ${formatClock(p.t)}`}>{formatClock(p.t)}</button>
                <span className="min-w-0 flex-1 truncate text-muted">{where(p)}</span>
                <span className="shrink-0 tabular-nums">{p.length.toFixed(1)} s</span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="primary" disabled={!chosen.length} onClick={apply}>
              {chosen.length === 1 ? "Shorten 1 pause" : `Shorten ${chosen.length} pauses`}
            </Button>
            <Button size="sm" variant="quiet" onClick={() => setFound(null)}>Cancel</Button>
            {chosen.length > 0 && <span className="text-sm text-muted">Saves {seconds(saves)}</span>}
          </div>
        </>
      ) : (
        <Button size="sm" busy={busy} onClick={() => void find()}>Find pauses</Button>
      )}
      <Problem text={error} />
    </Section>
  );
}

// --- fit to length ------------------------------------------------------------------------------------------------

function FitToLength({ store, clipId, words, doc, ai }: { store: EditorStore; clipId: number; words: WindowWord[]; doc: Doc; ai: Ai }) {
  const duration = doc.duration;
  const values = useMemo<WheelValue[]>(() => TARGET_VALUES.filter((v) => v === "auto" || v < duration - 0.5), [duration]);
  const [index, setIndex] = useState(0);
  const [found, setFound] = useFound<FitOut>(doc);
  const [drop, setDrop] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState<"free" | "ai" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const shown = useRef<HTMLDivElement>(null);
  useEffect(() => setIndex((i) => Math.min(i, values.length - 1)), [values.length]);
  const target = values[index] ?? "auto";
  const wordCount = useMemo(() => clipWords(doc, words).length, [doc, words]);

  const suggest = async (useAi: boolean) => {
    setBusy(useAi ? "ai" : "free");
    setError(null);
    try {
      const r = await api.fitLength(clipId, store.getState().doc, target === "auto" ? null : target, useAi);
      setFound(r);
      setDrop(new Set(r.sentences.filter((s) => s.drop).map((s) => s.n)));
      setTimeout(() => shown.current?.focus(), 0);
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(null);
    }
  };
  const after = found ? duration - found.sentences.filter((s) => drop.has(s.n)).reduce((a, s) => a + s.saves, 0) : duration;
  const apply = () => {
    if (!found) return;
    const gone = found.sentences.filter((s) => drop.has(s.n));
    const label = gone.length === 1 ? "Fit to length: dropped a sentence" : `Fit to length: dropped ${gone.length} sentences`;
    let n = 0;
    store.getState().edit(label, (d) => void (n = cutSentences(d, clipWords(d, words), gone.map((s) => s.words))));
    if (n) toast(`${label}. The clip is now ${seconds(store.getState().doc.duration)}.`);
  };

  return (
    <Section title="Fit to length">
      {values.length < 2 ? (
        <p className="text-sm text-muted">This clip is already as short as the wheel goes.</p>
      ) : found ? (
        <>
          <div ref={shown} tabIndex={-1} className="outline-none">
            <p className="text-sm">
              <span className="font-semibold tabular-nums">{seconds(duration)} → {seconds(after)}</span>
              <span className="text-muted">{found.source === "ai" ? ` · chosen by the AI${found.cost_usd ? ` ($${found.cost_usd.toFixed(4)})` : ""}.` : "."} Click a sentence to keep or drop it.</span>
            </p>
            {found.note && <p className="mt-1 text-sm text-muted">{found.note}</p>}
          </div>
          <ol className="max-h-72 space-y-1 overflow-y-auto" aria-label="Sentences in this clip">
            {found.sentences.map((s) => {
              const gone = drop.has(s.n);
              return (
                <li key={s.n}>
                  <button type="button" disabled={!!s.fixed} aria-pressed={!s.fixed ? !gone : undefined}
                    aria-label={`${s.text}${s.fixed ? `, the ${s.fixed}, always kept` : gone ? ", dropped" : ", kept"}`}
                    onClick={() => setDrop((d) => {
                      const x = new Set(d);
                      if (x.has(s.n)) x.delete(s.n);
                      else x.add(s.n);
                      return x;
                    })}
                    className={`w-full rounded-md px-2 py-1 text-left text-sm ${s.fixed ? "cursor-default" : "hover:bg-raised"} ${gone ? "text-muted line-through" : ""}`}>
                    {s.fixed && <span className="mr-1 rounded-sm bg-raised px-1 text-xs font-semibold text-muted no-underline">{s.fixed === "hook" ? "Hook" : "Payoff"}</span>}
                    {s.text}
                  </button>
                </li>
              );
            })}
          </ol>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" disabled={!drop.size} onClick={apply}>
              {drop.size === 1 ? "Drop 1 sentence" : `Drop ${drop.size} sentences`}
            </Button>
            <Button size="sm" variant="quiet" onClick={() => setFound(null)}>Cancel</Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-muted">Spin to a length. ClipMaker suggests sentences to drop, keeping the opening and the ending, and shows them struck through before anything changes.</p>
          <div className="flex items-center gap-4">
            <LengthWheel values={values} index={index} onChange={setIndex} label="Fit this clip to" width="w-32" />
            <p className="text-sm text-muted">Now <span className="font-semibold text-ink tabular-nums">{seconds(duration)}</span>{target === "auto" && <><br />Auto keeps 20 to 60 seconds and drops only what adds little.</>}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" icon={Wand2} busy={busy === "free"} disabled={!!busy} onClick={() => void suggest(false)}>Suggest what to drop</Button>
            {ai.on && <Button size="sm" busy={busy === "ai"} disabled={!!busy} onClick={() => void suggest(true)}>Ask the AI</Button>}
          </div>
          {ai.on && <p className="text-sm text-muted">The AI reads this clip's words; it costs {dollars(ai.estimate(2 * wordCount))} on your Anthropic account.</p>}
        </>
      )}
      <Problem text={error} />
    </Section>
  );
}

// --- jump-cut zoom -------------------------------------------------------------------------------------------------

function JumpZoom({ store, doc }: { store: EditorStore; doc: Doc }) {
  return (
    <Toggle label="Zoom in at every other cut" checked={!!doc.jumpZoom}
      hint="Pieces 2, 4, 6… are 8% closer, so each cut feels meant. Good after taking out fillers and pauses."
      onChange={(on) => store.getState().edit(on ? "Jump-cut zoom on" : "Jump-cut zoom off", (d) => void (d.jumpZoom = on))} />
  );
}

// --- hook titles ---------------------------------------------------------------------------------------------------

/** Three hook ideas for this clip: written by the AI in AI mode, otherwise made from the clip's own strongest lines
 * (free). Either way they stay true to what the clip says; each can name the clip or go on the video as its Hook. */
function HookTitles({ store, engine, clipId, words, doc, ai }: { store: EditorStore; engine: PreviewEngine | null; clipId: number; words: WindowWord[]; doc: Doc; ai: Ai }) {
  const [titles, setTitles] = useState<{ list: string[]; cost: number; source: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wordCount = useMemo(() => clipWords(doc, words).length, [doc, words]);
  const current = findHook(doc);
  if (!ai.ready) return null;
  const ask = async (free = false) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.hookTitles(clipId, store.getState().doc, free);
      setTitles({ list: r.titles, cost: r.cost_usd, source: r.source });
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };
  const hook = TEXT_PRESETS.find((p) => p.id === "hook")!;
  return (
    <Section title="Hook titles">
      <div className="space-y-2">
        {titles ? (
          <>
            <ul className="space-y-2" aria-label="Hook title ideas">
              {titles.list.map((t) => (
                <li key={t} className="rounded-md border border-line p-2">
                  <p className="mb-2 text-sm font-medium">{t}</p>
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" disabled={current?.text === t} onClick={() => {
                      let id = "";
                      store.getState().edit(current ? "Changed the hook title" : "Added a hook title", (d) => void (id = setHook(d, hook, t)));
                      selectAdded(store, engine, id ? [id] : []);
                    }}>{current?.text === t ? "On the video" : current ? "Use this instead" : "Put it on the video"}</Button>
                    <Button size="sm" variant="quiet" onClick={() => {
                      const before = store.getState().title;
                      store.setState({ title: t });
                      toast("The clip has a new name.", { label: "Undo", onClick: () => store.setState({ title: before }) });
                    }}>Name the clip this</Button>
                  </div>
                </li>
              ))}
            </ul>
            <p className="text-sm text-muted">
              {titles.source === "ai" ? `Written by the AI. Cost $${titles.cost.toFixed(4)}. ` : "Made from this clip's own words. "}
              <button type="button" className="underline underline-offset-2" onClick={() => void ask(titles.source === "free")}>
                {titles.source === "ai" ? "Three more" : "Again"}
              </button>
            </p>
          </>
        ) : (
          <>
            <Button size="sm" icon={Wand2} busy={busy} onClick={() => void ask()}>Suggest 3 hook titles</Button>
            <p className="text-sm text-muted">
              {ai.on ? (
                <>
                  The AI writes them from this clip's words, for {dollars(ai.estimate(1.4 * wordCount))} on your account.{" "}
                  <button type="button" className="underline underline-offset-2" onClick={() => void ask(true)}>Free ideas instead</button>
                </>
              ) : (
                "Made from this clip's strongest lines, so they only say what the clip says. Free."
              )}
            </p>
          </>
        )}
        <p className="text-sm text-muted">A hook is big words at the top for the first 3 seconds. Check it matches what's said before you post.</p>
        <Problem text={error} />
      </div>
    </Section>
  );
}

// --- AI helpers ----------------------------------------------------------------------------------------------------

function AiHelpers({ store, doc, words, clipId, ai }: { store: EditorStore; clipId: number; words: WindowWord[]; doc: Doc; ai: Ai }) {
  if (!ai.ready) return null;
  if (!ai.on) {
    return (
      <Section title="AI helpers">
        <p className="text-sm text-muted">The AI's choice of key words and of sentences to drop show up here when AI picking is on in Settings and an Anthropic key is saved.</p>
      </Section>
    );
  }
  return (
    <Section title="AI helpers">
      <KeyWordHighlights store={store} doc={doc} words={words} clipId={clipId} compact />
    </Section>
  );
}
