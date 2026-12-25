// Captions: pick a style from pictures, where it sits, its size and colors, and fix words.
import { useState, type KeyboardEvent } from "react";
import type { CaptionStyle, WindowWord } from "../api/client";
import { Segmented } from "../ui";
import { CAPTION_LABELS } from "../format";
import type { Draft, SetDraft } from "./draft";
import { CAPTION_HIGHLIGHTS, CAPTION_HIGHLIGHT_DEFAULT, CAPTION_TEXT_COLORS, CAPTION_TEXT_DEFAULT } from "../content/colors";

const PRESETS = ["bold", "pop", "box", "clean", "minimal", "none"] as const;
function Swatches({ label, value, options, onChange }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void }) {
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-medium text-muted">{label}</legend>
      <div role="radiogroup" aria-label={label} className="flex flex-wrap items-center gap-2">
        {options.map((o) => {
          const on = o.value.toUpperCase() === value.toUpperCase();
          return (
            <button
              key={o.value}
              type="button"
              role="radio"
              aria-checked={on}
              aria-label={o.label}
              title={o.label}
              onClick={() => onChange(o.value)}
              className={`h-9 w-9 rounded-full border-2 ${on ? "border-paper ring-2 ring-amber ring-offset-2 ring-offset-panel" : "border-line"}`}
              style={{ background: o.value }}
            />
          );
        })}
        <label className="ml-1 flex items-center gap-2 text-sm text-muted">
          <input type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} className="h-9 w-11 cursor-pointer rounded-md border border-line bg-panel p-1" />
          Other
        </label>
      </div>
    </fieldset>
  );
}

export default function CaptionsTab({ draft, setDraft, clipWords, hasSpeech }: { draft: Draft; setDraft: SetDraft; clipWords: WindowWord[]; hasSpeech: boolean }) {
  const style = draft.caption_style;
  const setStyle = (patch: Partial<CaptionStyle>, kind = "") => setDraft((d) => ({ ...d, caption_style: { ...d.caption_style, ...patch } }), kind);
  const [editing, setEditing] = useState<{ i: number; value: string } | null>(null);

  if (!hasSpeech) {
    return <p className="text-muted">No one talks in this video, so there are no captions to show.</p>;
  }

  const commit = () => {
    if (!editing) return;
    const original = clipWords.find((w) => w.i === editing.i)?.text.trim() ?? "";
    const value = editing.value.trim();
    setDraft((d) => {
      const words = { ...d.caption_words };
      if (value === original) delete words[String(editing.i)];
      else words[String(editing.i)] = value;
      return { ...d, caption_words: words };
    });
    setEditing(null);
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      commit();
    } else if (e.key === "Escape") {
      e.preventDefault();
      setEditing(null);
    }
  };
  const off = style.preset === "none";

  return (
    <div className="space-y-6">
      <fieldset>
        <legend className="mb-2 text-sm font-medium text-muted">Style</legend>
        <div role="radiogroup" aria-label="Caption style" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {PRESETS.map((p) => {
            const on = style.preset === p;
            return (
              <button
                key={p}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => setStyle({ preset: p, uppercase: p === "bold" || p === "pop" })}
                className={`overflow-hidden rounded-lg border-2 text-left ${on ? "border-amber" : "border-line hover:border-muted"}`}
              >
                {p === "none" ? (
                  <div className="flex aspect-[9/5] items-center justify-center bg-raised text-sm text-muted">No words on screen</div>
                ) : (
                  <img src={`/caption-styles/${p}.jpg`} alt="" className="block aspect-[9/5] w-full object-cover" />
                )}
                <span className={`block px-3 py-2 text-sm ${on ? "font-semibold" : ""}`}>{CAPTION_LABELS[p]}</span>
              </button>
            );
          })}
        </div>
      </fieldset>

      {!off && (
        <>
          <div className="flex flex-wrap gap-6">
            <Segmented
              label="Where"
              value={style.position ?? "low"}
              options={[
                { value: "high", label: "Top" },
                { value: "middle", label: "Middle" },
                { value: "low", label: "Bottom" },
              ]}
              onChange={(v) => setStyle({ position: v })}
            />
            <div className="min-w-48 flex-1">
              <label htmlFor="caption-size" className="mb-2 block text-sm font-medium text-muted">
                Size <span className="text-paper tabular-nums">{Math.round((style.size ?? 1) * 100)}%</span>
              </label>
              <input
                id="caption-size"
                type="range"
                min={60}
                max={160}
                step={5}
                value={Math.round((style.size ?? 1) * 100)}
                onChange={(e) => setStyle({ size: Number(e.target.value) / 100 }, "size")}
                className="w-full"
              />
            </div>
          </div>
          <label className="flex items-center gap-3">
            <input type="checkbox" className="h-5 w-5" checked={!!style.uppercase} onChange={(e) => setStyle({ uppercase: e.target.checked })} />
            <span>Capital letters</span>
          </label>
          <div className="flex flex-wrap gap-6">
            <Swatches label="Word being said" value={style.highlight_color ?? CAPTION_HIGHLIGHT_DEFAULT} options={CAPTION_HIGHLIGHTS} onChange={(v) => setStyle({ highlight_color: v }, "highlight")} />
            <Swatches label="Other words" value={style.text_color ?? CAPTION_TEXT_DEFAULT} options={CAPTION_TEXT_COLORS} onChange={(v) => setStyle({ text_color: v }, "text")} />
          </div>
        </>
      )}

      <div>
        <h2 className="font-semibold">Fix a word</h2>
        <p className="mt-1 text-sm text-muted">Click a word to change its spelling. It stays at the same moment. Leave it empty to hide it.</p>
        {clipWords.length === 0 ? (
          <p className="mt-3 text-muted">No words were heard in this clip.</p>
        ) : (
          <div className="mt-3 max-h-[20rem] overflow-y-auto rounded-lg border border-line p-4 leading-9">
            {clipWords.map((w) => {
              const key = String(w.i);
              const fixed = key in draft.caption_words;
              const shown = fixed ? draft.caption_words[key] : w.text.trim();
              if (editing?.i === w.i) {
                return (
                  <input
                    key={key}
                    autoFocus
                    aria-label={`New spelling for “${w.text.trim()}”`}
                    value={editing.value}
                    onChange={(e) => setEditing({ i: w.i, value: e.target.value })}
                    onKeyDown={onKey}
                    onBlur={commit}
                    maxLength={60}
                    className="mr-1 rounded-sm border border-amber bg-panel px-1 py-0.5"
                    style={{ width: `${Math.max(4, editing.value.length + 2)}ch` }}
                  />
                );
              }
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setEditing({ i: w.i, value: shown })}
                  title={fixed ? `Heard as “${w.text.trim()}”` : undefined}
                  aria-label={fixed ? (shown ? `${shown}, changed from ${w.text.trim()}` : `${w.text.trim()}, hidden`) : undefined}
                  className={`mr-1 rounded-sm px-0.5 hover:outline hover:outline-2 hover:outline-amber ${
                    fixed ? (shown ? "underline decoration-amber decoration-2 underline-offset-4" : "text-muted line-through") : ""
                  }`}
                >
                  {shown || w.text.trim()}
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
