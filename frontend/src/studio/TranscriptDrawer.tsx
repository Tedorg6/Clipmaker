// Edit by text: the words of the clip in the order they were said. Select words (click, then Shift-click or
// drag to the last one) and press Delete to cut them out of the video; cut words stay in the list, struck
// through, so they can be brought back. Selected words can also be marked as key words (shown in the key word
// colour in the captions).
import { Fragment, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { Speaker, WindowWord } from "../api/client";
import { RenameDialog, Swatch, speakerLabel } from "../components/Speakers";
import { Button, toast } from "../ui";
import { clipWords, cutSource, isKept, restoreSource, spanOf } from "./caption-ops";
import { captionsTrack, mainTrack, speaks } from "./doc";
import { timelineTimeOf } from "./ops";
import type { PreviewEngine } from "./preview/engine";
import { useEditor, type EditorStore } from "./store";
import { addText, TEXT_PRESETS } from "./overlay-ops";
import { DrawerEmpty } from "./DrawerEmpty";
import { selectAdded } from "./keys";

export default function TranscriptDrawer({ store, engine, words, hasSpeech, projectId, speakers: initialSpeakers = [] }: {
  store: EditorStore; engine: PreviewEngine | null; words: WindowWord[]; hasSpeech: boolean; projectId?: number; speakers?: Speaker[];
}) {
  const doc = useEditor(store, (s) => s.doc);
  // Who is speaking (brief section 6.1): a chip where each voice starts, which renames that voice.
  const [speakers, setSpeakers] = useState<Speaker[]>(initialSpeakers);
  const [renaming, setRenaming] = useState<Speaker | null>(null);
  const voices = new Map((speakers.length > 1 ? speakers : []).map((sp) => [sp.id, sp]));
  const list = useMemo(() => clipWords(doc, words), [doc, words]);
  const kept = useMemo(() => list.map((w) => isKept(doc, w)), [doc, list]);
  const [sel, setSel] = useState<[number, number] | null>(null);
  const anchor = useRef<number | null>(null);
  const dragging = useRef(false);
  const box = useRef<HTMLDivElement>(null);

  if (!hasSpeech) {
    const addTitle = () => {
      let id = "";
      store.getState().edit("Added a text: Title", (d) => void (id = addText(d, TEXT_PRESETS[0], engine?.time ?? 0)));
      selectAdded(store, engine, id ? [id] : []);
    };
    return (
      <div className="px-4 py-3">
        <DrawerEmpty title="No words were heard in this video," action="Add a title instead" onAction={addTitle}>so there's nothing to edit by text. Text on the picture can say it instead.</DrawerEmpty>
      </div>
    );
  }
  if (!list.length) return <p className="px-4 py-3 text-sm text-muted">Loading the words…</p>;

  const range = sel ? [Math.min(...sel), Math.max(...sel)] as const : null;
  const inSel = (k: number) => !!range && k >= range[0] && k <= range[1];
  const selKept = range ? kept.slice(range[0], range[1] + 1) : [];
  const anyKept = selKept.some(Boolean);
  const anyCut = selKept.some((k) => !k);
  const track = captionsTrack(doc);
  const keySet = new Set(track?.keywords ?? []);
  const selHeard = range ? list.slice(range[0], range[1] + 1).filter((_, j) => kept[range[0] + j]) : [];
  const allKey = selHeard.length > 0 && selHeard.every((w) => keySet.has(w.i));

  const markKey = () => {
    const ids = selHeard.map((w) => w.i);
    const n = ids.length;
    const label = allKey ? (n === 1 ? "Unmarked a key word" : `Unmarked ${n} key words`) : n === 1 ? "Marked a key word" : `Marked ${n} key words`;
    store.getState().edit(label, (d) => {
      const t = captionsTrack(d);
      if (!t) return;
      t.keywords = allKey ? t.keywords.filter((k) => !ids.includes(k)) : [...new Set([...t.keywords, ...ids])].sort((a, b) => a - b);
    });
  };

  const seekTo = (w: WindowWord) => {
    if (!engine) return;
    const it = mainTrack(store.getState().doc).items.find((i) => speaks(i) && w.start >= i.sourceIn - 0.01 && w.start <= i.sourceOut);
    if (it) {
      engine.pause();
      engine.seek(Math.max(0, timelineTimeOf(it, Math.max(w.start, it.sourceIn))));
    }
  };

  const cut = () => {
    if (!range) return;
    // Cut each run of words still in the clip; words already cut stay as they are.
    const runs: [number, number][] = [];
    for (let k = range[0]; k <= range[1]; k++) {
      if (!kept[k]) continue;
      const last = runs[runs.length - 1];
      if (last && last[1] === k - 1) last[1] = k;
      else runs.push([k, k]);
    }
    if (!runs.length) return;
    let ok = true;
    const n = runs.reduce((a, [x, y]) => a + y - x + 1, 0);
    store.getState().edit(n === 1 ? "Cut a word" : `Cut ${n} words`, (d) => {
      for (const [a, b] of [...runs].reverse()) {
        const [s0, s1] = spanOf(list, a, b);
        if (!cutSource(d, s0, s1)) ok = false;
      }
    });
    if (!ok) toast("A clip needs at least a moment of video, so not everything was cut.");
    // The cut words stay selected, so Bring back is right there.
  };

  const bringBack = () => {
    if (!range) return;
    const runs: [number, number][] = [];
    for (let k = range[0]; k <= range[1]; k++) {
      if (kept[k]) continue;
      const last = runs[runs.length - 1];
      if (last && last[1] === k - 1) last[1] = k;
      else runs.push([k, k]);
    }
    if (!runs.length) return;
    const n = runs.reduce((a, [x, y]) => a + y - x + 1, 0);
    store.getState().edit(n === 1 ? "Brought back a word" : `Brought back ${n} words`, (d) => {
      for (const [a, b] of runs) {
        const [s0, s1] = spanOf(list, a, b);
        restoreSource(d, s0, s1);
      }
    });
    setSel(null);
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if ((e.key === "Delete" || e.key === "Backspace") && range) {
      e.preventDefault();
      e.stopPropagation();
      if (anyKept) cut();
      else bringBack();
    } else if (e.key === "Escape" && range) {
      e.stopPropagation();
      setSel(null);
    }
  };

  return (
    <div className="px-4 pb-6 pt-3">
      <p className="mb-3 text-sm text-muted">
        Select words and press Delete to cut them from the video. Click a word to jump to it.
        {kept.some((k) => !k) && " Crossed-out words are cut: select them to bring them back."}
      </p>
      <div
        ref={box}
        role="listbox"
        aria-multiselectable="true"
        aria-label="Words in this clip"
        tabIndex={0}
        onKeyDown={onKey}
        onPointerUp={() => (dragging.current = false)}
        onPointerLeave={() => (dragging.current = false)}
        className="max-h-[calc(100dvh-16rem)] overflow-y-auto rounded-md px-1 leading-8 outline-none focus-visible:ring-2 focus-visible:ring-amber"
      >
        {list.map((w, k) => {
          const voice = w.speaker != null ? voices.get(w.speaker) : undefined;
          const turn = voice && (k === 0 || list[k - 1].speaker !== w.speaker);
          return (
          <Fragment key={w.i}>
          {turn && (
            <button
              type="button"
              onPointerDown={(e) => e.stopPropagation()}
              onClick={() => projectId !== undefined && setRenaming(voice!)}
              className={`mr-1.5 inline-flex translate-y-[-1px] items-center gap-1.5 rounded-full bg-raised px-2.5 py-0.5 align-middle text-xs font-semibold leading-5 hover:bg-line ${k > 0 ? "ml-0.5" : ""}`}
              title={`Rename ${speakerLabel(voice!)}`}
              aria-label={`${speakerLabel(voice!)} speaks. Rename`}
            >
              <Swatch color={voice!.color} size={8} />
              {speakerLabel(voice!)}
            </button>
          )}
          <span
            role="option"
            aria-selected={inSel(k)}
            aria-label={kept[k] ? `${w.text.trim()}${keySet.has(w.i) ? ", key word" : ""}` : `${w.text.trim()}, cut`}
            onPointerDown={(e) => {
              if (e.button !== 0) return;
              box.current?.focus({ preventScroll: true });
              if (e.shiftKey && anchor.current !== null) setSel([anchor.current, k]);
              else {
                anchor.current = k;
                setSel([k, k]);
                if (kept[k]) seekTo(w);
              }
              dragging.current = true;
            }}
            onPointerEnter={() => dragging.current && anchor.current !== null && setSel([anchor.current, k])}
            className={`mr-1 inline-block cursor-pointer rounded-sm px-0.5 leading-7 ${inSel(k) ? "bg-amber-fill text-amber-ink" : "hover:bg-raised"} ${kept[k] ? (keySet.has(w.i) ? "font-bold underline decoration-amber decoration-2 underline-offset-4" : "") : inSel(k) ? "line-through" : "text-muted line-through"}`}
          >
            {w.text.trim()}
          </span>
          </Fragment>
          );
        })}
      </div>
      {renaming && projectId !== undefined && (
        <RenameDialog projectId={projectId} speaker={renaming} onClose={() => setRenaming(null)} onSaved={setSpeakers} />
      )}
      {range && (
        // Kept in view at the foot of the drawer, however long the words are.
        <div className="sticky bottom-0 -mx-4 mt-3 flex flex-wrap gap-2 border-t border-line bg-panel px-4 py-3">
          {anyKept && <Button size="sm" variant="primary" onClick={cut}>Cut {range[1] - range[0] + 1 === 1 ? "this word" : "these words"}</Button>}
          {anyCut && <Button size="sm" onClick={bringBack}>Bring back</Button>}
          {track && selHeard.length > 0 && <Button size="sm" onClick={markKey}>{allKey ? "Not a key word" : "Key word"}</Button>}
          <Button size="sm" variant="quiet" onClick={() => setSel(null)}>Clear</Button>
        </div>
      )}
    </div>
  );
}
