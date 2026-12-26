// The captions on the timeline, one box per caption with its words. Click to select the captions;
// double-click a caption to fix its words in place. While the captions are selected, drag a caption's edge to
// change when it starts or ends, and use its menu to split it or join it to the next or previous one.
import { useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { MoreHorizontal } from "lucide-react";
import type { CaptionLayout } from "../api/client";
import { Menu, type MenuItem } from "../ui";
import { breakAt, fixCaption, joinAt, retimeWord, sourceOf } from "./caption-ops";
import type { CaptionsTrack } from "./doc";
import type { EditorStore } from "./store";

type Edge = { group: number; edge: "in" | "out"; x0: number; t0: number; min: number; max: number; t: number; key: string };

export default function CaptionLane({ store, track, captions, top, height, zoom, selected, viewLeft, viewWidth }: {
  store: EditorStore; track: CaptionsTrack | undefined; captions: CaptionLayout | null; top: number; height: number; zoom: number;
  selected: boolean; viewLeft: number; viewWidth: number;
}) {
  const [typing, setTyping] = useState<{ group: number; value: string } | null>(null);
  const [edge, setEdge] = useState<Edge | null>(null);
  const edgeRef = useRef<Edge | null>(null);
  const textOf = (lay: CaptionLayout, gi: number) => lay.groups[gi].lines.map((l) => l.words.map((w) => lay.texts[String(w)] ?? "").join(" ")).join(" ");

  if (!track || !captions || track.hidden || track.style.preset === "none") {
    return (
      <div className="absolute inset-x-0" style={{ top, height }}>
        <button type="button" tabIndex={-1} onClick={() => store.getState().select(["captions"])} className="absolute left-2 top-1 text-xs leading-6 text-muted hover:text-paper">
          {track?.hidden ? "Captions are hidden" : track?.style.preset === "none" ? "Captions are off" : captions === null ? "No captions" : ""}
        </button>
      </div>
    );
  }
  const lay = captions;
  const groups = lay.groups;

  const startEdge = (e: RPointerEvent<HTMLElement>, gi: number, which: "in" | "out") => {
    if (e.button !== 0 || track.locked) return;
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    const g = groups[gi];
    const times = g.word_times;
    const prev = groups[gi - 1];
    const next = groups[gi + 1];
    const t0 = which === "in" ? times[0][1] : times[times.length - 1][2];
    const min = which === "in" ? (prev ? prev.end : 0) : times[times.length - 1][1] + 0.1;
    const max = which === "in" ? times[0][2] - 0.1 : next ? next.start : g.end + 5;
    const d = { group: gi, edge: which, x0: e.clientX, t0, min, max, t: t0, key: `caption-edge-${gi}-${which}-${e.timeStamp}` };
    edgeRef.current = d;
    setEdge(d);
  };
  const moveEdge = (e: RPointerEvent<HTMLElement>) => {
    const d = edgeRef.current;
    if (!d) return;
    e.stopPropagation();
    const t = Math.min(d.max, Math.max(d.min, d.t0 + (e.clientX - d.x0) / zoom));
    const next = { ...d, t };
    edgeRef.current = next;
    setEdge(next);
  };
  const endEdge = () => {
    const d = edgeRef.current;
    edgeRef.current = null;
    setEdge(null);
    if (!d || Math.abs(d.t - d.t0) < 0.01) return;
    const times = groups[d.group].word_times;
    const [n, s, e] = d.edge === "in" ? times[0] : times[times.length - 1];
    const i = sourceOf(lay, n);
    if (i === null) return;
    store.getState().edit(d.edge === "in" ? "Moved the start of a caption" : "Moved the end of a caption", (doc) =>
      retimeWord(doc, i, d.edge === "in" ? d.t : s, d.edge === "out" ? d.t : e));
  };

  const commitTyping = () => {
    if (!typing) return;
    const { group, value } = typing;
    setTyping(null);
    if (value.trim() === textOf(lay, group).trim()) return;
    store.getState().edit("Fixed a caption", (doc) => void fixCaption(doc, lay, group, value));
  };

  const menuFor = (gi: number): MenuItem[] => {
    const words = groups[gi].lines.flatMap((l) => l.words);
    const out: MenuItem[] = [{ label: "Fix the words", onSelect: () => setTyping({ group: gi, value: textOf(lay, gi) }) }];
    for (const n of words.slice(1, 9)) {
      const i = sourceOf(lay, n);
      if (i !== null) out.push({ label: `Split before “${lay.texts[String(n)]}”`, onSelect: () => store.getState().edit("Split a caption", (doc) => breakAt(doc, i)) });
    }
    const next = groups[gi + 1];
    const nextFirst = next ? sourceOf(lay, next.lines[0]?.words[0]) : null;
    if (nextFirst !== null) out.push({ label: "Join with the next caption", onSelect: () => store.getState().edit("Joined two captions", (doc) => joinAt(doc, nextFirst)) });
    const first = sourceOf(lay, words[0]);
    if (gi > 0 && first !== null) out.push({ label: "Join with the caption before", onSelect: () => store.getState().edit("Joined two captions", (doc) => joinAt(doc, first)) });
    return out;
  };

  return (
    <div className="absolute inset-x-0" style={{ top, height }}>
      {groups.map((g, gi) => ({ g, gi }))
        .filter(({ g }) => g.end * zoom >= viewLeft - 50 && g.start * zoom <= viewLeft + viewWidth + 50)
        .map(({ g, gi }) => {
          let start = g.start;
          let end = g.end;
          if (edge && edge.group === gi) {
            if (edge.edge === "in") start = edge.t;
            else end = edge.t;
          }
          const width = Math.max(4, (end - start) * zoom - 2);
          const text = textOf(lay, gi);
          if (typing?.group === gi) {
            return (
              <input
                key={`${g.start}-${gi}`}
                autoFocus
                aria-label="Words of this caption"
                value={typing.value}
                maxLength={300}
                onChange={(e) => setTyping({ group: gi, value: e.target.value })}
                onBlur={commitTyping}
                onKeyDown={(e) => {
                  e.stopPropagation();
                  if (e.key === "Enter") commitTyping();
                  if (e.key === "Escape") setTyping(null);
                }}
                className="absolute top-1 z-10 rounded border-2 border-amber bg-bay px-1 text-xs leading-5"
                style={{ left: start * zoom, width: Math.max(160, width), height: height - 8 }}
              />
            );
          }
          return (
            <div key={`${g.start}-${gi}`} className="group absolute top-1" style={{ left: start * zoom, width, height: height - 8 }}>
              <button
                type="button"
                tabIndex={-1}
                onPointerDown={(e) => e.stopPropagation()}
                onClick={() => store.getState().select(["captions"])}
                onDoubleClick={() => !track.locked && setTyping({ group: gi, value: text })}
                title={`${text}\nDouble-click to fix the words`}
                className={`absolute inset-0 truncate rounded border px-1 text-left text-xs leading-6 ${selected ? "border-amber" : "border-[color:var(--track-captions)]"}`}
                style={{ background: "color-mix(in srgb, var(--track-captions) 18%, transparent)" }}
              >
                {width > 40 ? text : ""}
              </button>
              {selected && !track.locked && width > 18 && (
                <>
                  <span aria-hidden className="absolute left-0 top-0 h-full w-1.5 cursor-ew-resize touch-none rounded-l bg-amber/70" onPointerDown={(e) => startEdge(e, gi, "in")} onPointerMove={moveEdge} onPointerUp={endEdge} onPointerCancel={endEdge} />
                  <span aria-hidden className="absolute right-0 top-0 h-full w-1.5 cursor-ew-resize touch-none rounded-r bg-amber/70" onPointerDown={(e) => startEdge(e, gi, "out")} onPointerMove={moveEdge} onPointerUp={endEdge} onPointerCancel={endEdge} />
                </>
              )}
              {selected && !track.locked && width > 48 && (
                <div className="absolute right-2 top-0.5 opacity-0 focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
                  <Menu
                    label={`Caption “${text}”`}
                    items={menuFor(gi)}
                    align="end"
                    trigger={(p) => (
                      <button {...p} type="button" aria-label={`Change the caption “${text}”`} onPointerDown={(e) => e.stopPropagation()}
                        className="flex h-5 w-5 items-center justify-center rounded bg-panel/90 text-paper hover:bg-raised">
                        <MoreHorizontal aria-hidden size={14} />
                      </button>
                    )}
                  />
                </div>
              )}
            </div>
          );
        })}
    </div>
  );
}
