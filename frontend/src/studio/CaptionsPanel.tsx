// The inspector for the captions: the style, its font, colors, outline, box and size, where they sit (drag
// them on the preview), how many words show at once, emoji above them, looks you saved, and fixing words.
import { useEffect, useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { api, toFriendly, type CaptionLook, type EmojiSuggestion, type RegistryEntry, type WindowWord } from "../api/client";
import { CAPTION_HIGHLIGHTS, CAPTION_HIGHLIGHT_DEFAULT, CAPTION_TEXT_COLORS, CAPTION_TEXT_DEFAULT, LAYER, LAYER_SWATCHES } from "../content/colors";
import { CAPTION_LABELS } from "../format";
import { Button, ColorPicker, IconButton, Input, Segmented, Select, Slider, Toggle, toast } from "../ui";
import { captionsTrack, mainTrack, speaks, type CaptionStyleDoc, type Doc } from "./doc";
import { Section } from "./panel-parts";
import { useLibrary } from "./library";
import { fontAsset } from "./overlay-ops";
import { peek, type EditorStore } from "./store";

const PRESETS = ["bold", "pop", "karaoke", "typewriter", "box", "clean", "minimal", "none"] as const;
// The outline each preset draws (pixels at 1080), as captions.PRESETS has it: the slider starts there.
const PRESET_OUTLINE: Record<string, number> = { bold: 7, pop: 6, box: 14, clean: 3, karaoke: 6, typewriter: 5, minimal: 3, none: 3 };
const PRESET_WORDS: Record<string, number> = { bold: 3, pop: 2, box: 7, clean: 8, karaoke: 5, typewriter: 6, minimal: 10, none: 8 };

export default function CaptionsPanel({ store, doc, words, registry, projectId, clipId }: {
  store: EditorStore; doc: Doc; words: WindowWord[]; registry: RegistryEntry[]; projectId: number; clipId: number;
}) {
  const track = captionsTrack(doc);
  const edit = store.getState().edit;
  const lib = useLibrary(projectId);
  if (!track) return <Section title="Captions"><p className="text-muted">This clip has no captions track.</p></Section>;
  const style = track.style;
  const off = style.preset === "none" || track.hidden;
  const fonts = registry.filter((e) => e.kind === "font");
  const setStyle = (label: string, patch: Partial<CaptionStyleDoc>, group?: string) =>
    edit(label, (d) => {
      const t = captionsTrack(d);
      if (t) Object.assign(t.style, patch);
    }, group);
  const end = () => store.getState().endGroup();
  const peekStyle = (patch: Partial<CaptionStyleDoc> | null) =>
    peek(store, patch && ((d) => {
      const t = captionsTrack(d);
      if (t) Object.assign(t.style, patch);
    }));
  const fontValue = style.font && doc.assets[style.font]?.kind === "font" ? `lib:${doc.assets[style.font].libraryId}` : style.font ?? "";

  // The words heard in the clip, in the order they play.
  const heard: WindowWord[] = [];
  for (const it of mainTrack(doc).items) for (const w of words) {
    const mid = (w.start + w.end) / 2;
    if (speaks(it) && mid >= it.sourceIn && mid <= it.sourceOut) heard.push(w);
  }

  return (
    <div>
      <Section title="Caption style">
        {track.hidden && (
          <div className="flex items-center gap-3 rounded-md bg-raised px-3 py-2 text-sm">
            <span className="flex-1">The captions are hidden.</span>
            <Button size="sm" onClick={() => edit("Showed the captions", (d) => void (captionsTrack(d)!.hidden = false))}>Show them</Button>
          </div>
        )}
        <div role="radiogroup" aria-label="Caption style" className="grid grid-cols-2 gap-2" onPointerLeave={() => peekStyle(null)}>
          {PRESETS.map((p) => {
            const on = style.preset === p;
            const patch = { preset: p, uppercase: p === "bold" || p === "pop" };
            return (
              <button
                key={p}
                type="button"
                role="radio"
                aria-checked={on}
                onPointerEnter={() => !on && peekStyle(patch)}
                onFocus={() => !on && peekStyle(patch)}
                onBlur={() => peekStyle(null)}
                onClick={() => setStyle(`Caption style: ${CAPTION_LABELS[p]}`, patch)}
                className={`overflow-hidden rounded-md border-2 text-left ${on ? "border-amber" : "border-line hover:border-control-edge"}`}
              >
                {p === "none" ? <div aria-hidden className="aspect-[9/5] bg-raised" /> : <img src={`/caption-styles/${p}.jpg`} alt="" className="block aspect-[9/5] w-full object-cover" />}
                <span className={`block px-2 py-1.5 text-sm ${on ? "font-semibold" : ""}`}>{CAPTION_LABELS[p]}</span>
              </button>
            );
          })}
        </div>
      </Section>
      {!off && (
        <>
          <Section title="Words">
            <div>
              <label htmlFor="caption-font" className="mb-1.5 block text-sm font-semibold">Font</label>
              <Select id="caption-font" value={fontValue} onChange={(e) => {
                const v = e.target.value;
                if (v.startsWith("lib:")) {
                  const id = Number(v.slice(4));
                  const fam = lib.fonts.find((f) => f.id === id);
                  edit("Changed the caption font", (d) => {
                    const key = fontAsset(d, id, fam?.family || fam?.name || "Imported font");
                    const t = captionsTrack(d);
                    if (t) t.style.font = key;
                  });
                } else setStyle("Changed the caption font", { font: v || null });
              }}>
                <option value="">The style's own font</option>
                {fonts.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                {lib.fonts.length > 0 && (
                  <optgroup label="My fonts">
                    {lib.fonts.map((f) => <option key={f.id} value={`lib:${f.id}`}>{f.family || f.name}</option>)}
                  </optgroup>
                )}
              </Select>
            </div>
            <Slider label="Size" value={Math.round(style.size * 100)} min={60} max={160} step={5} defaultValue={100} unit="%"
              onChange={(v) => setStyle("Changed the caption size", { size: v / 100 }, "caption-size")} onCommit={end} />
            <Toggle label="Capital letters" checked={style.uppercase} onChange={(v) => setStyle(v ? "Captions in capitals" : "Captions in normal letters", { uppercase: v })} />
            <div>
              <label htmlFor="caption-words" className="mb-1.5 block text-sm font-semibold">Words at once</label>
              <Select id="caption-words" value={style.wordsPerGroup ?? ""} onChange={(e) => setStyle("Changed how many words show at once", { wordsPerGroup: e.target.value ? Number(e.target.value) : null })}>
                <option value="">The style's own ({PRESET_WORDS[style.preset] ?? 3})</option>
                {[1, 2, 3, 4, 5, 6, 8, 10].map((n) => <option key={n} value={n}>{n === 1 ? "One word" : `Up to ${n} words`}</option>)}
              </Select>
            </div>
          </Section>
          <Section title="Colors">
            <ColorPicker label={style.preset === "karaoke" ? "Words already said" : "Word being said"} value={style.highlightColor || CAPTION_HIGHLIGHT_DEFAULT} swatches={CAPTION_HIGHLIGHTS}
              onChange={(c) => setStyle("Changed the highlight color", { highlightColor: c.toUpperCase() }, "caption-highlight")} />
            <ColorPicker label="Other words" value={style.textColor || CAPTION_TEXT_DEFAULT} swatches={CAPTION_TEXT_COLORS}
              onChange={(c) => setStyle("Changed the caption color", { textColor: c.toUpperCase() }, "caption-text")} />
            <Slider label="Outline" value={style.outline ?? PRESET_OUTLINE[style.preset] ?? 6} min={0} max={20} step={0.5} defaultValue={PRESET_OUTLINE[style.preset]} unit="px"
              onChange={(v) => setStyle("Changed the caption outline", { outline: v }, "caption-outline")} onCommit={end} />
            <ColorPicker label="Outline color" value={style.outlineColor} swatches={LAYER_SWATCHES}
              onChange={(c) => setStyle("Changed the outline color", { outlineColor: c.toUpperCase() }, "caption-outline-color")} />
            <Toggle label="Box behind the words" checked={!!style.background} onChange={(v) => setStyle(v ? "Added a box behind the captions" : "Removed the caption box", { background: v ? LAYER.black : null })} />
            {style.background && (
              <>
                <ColorPicker label="Box color" value={style.background} swatches={LAYER_SWATCHES} onChange={(c) => setStyle("Changed the caption box", { background: c.toUpperCase() }, "caption-bg")} />
                <Slider label="Box opacity" value={Math.round(style.backgroundOpacity * 100)} min={10} max={100} step={5} defaultValue={75} unit="%"
                  onChange={(v) => setStyle("Changed the caption box", { backgroundOpacity: v / 100 }, "caption-bg-op")} onCommit={end} />
              </>
            )}
          </Section>
          <Section title="Where">
            <Segmented
              label="Where"
              hideLabel
              value={style.y != null ? "custom" : style.position}
              options={[
                { value: "high", label: "Top" },
                { value: "middle", label: "Middle" },
                { value: "low", label: "Bottom" },
                ...(style.y != null ? [{ value: "custom" as const, label: "Mine" }] : []),
              ]}
              onChange={(v) => v !== "custom" && setStyle("Moved the captions", { position: v, y: null })}
            />
            <p className="text-sm text-muted">Or drag the captions up and down on the preview while they're selected.</p>
          </Section>
          <EmojiSection store={store} doc={doc} heard={heard} clipId={clipId} />
          <LooksSection store={store} style={style} doc={doc} fonts={fonts} />
        </>
      )}
      <FixWords store={store} heard={heard} edits={track.wordEdits} />
    </div>
  );
}

// --- emoji above captions -----------------------------------------------------------------------------------

function EmojiSection({ store, doc, heard, clipId }: { store: EditorStore; doc: Doc; heard: WindowWord[]; clipId: number }) {
  const track = captionsTrack(doc)!;
  const [offer, setOffer] = useState<(EmojiSuggestion & { on: boolean })[] | null>(null);
  const [busy, setBusy] = useState(false);
  const textOf = (i: number) => heard.find((w) => w.i === i)?.text.trim() ?? `word ${i}`;
  const chosen = Object.entries(track.emoji).sort((a, b) => Number(a[0]) - Number(b[0]));
  const suggest = async () => {
    setBusy(true);
    try {
      const list = await api.captionEmoji(clipId, store.getState().doc);
      const fresh = list.filter((s) => !(String(s.word) in track.emoji));
      setOffer(fresh.map((s) => ({ ...s, on: true })));
      if (!fresh.length) toast(list.length ? "Those emoji are already in." : "No words here have a matching emoji.");
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Section title="Emoji">
      <p className="text-sm text-muted">An emoji over the caption from a word on, for a few seconds. You choose which ones go in.</p>
      {chosen.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label="Emoji in the captions">
          {chosen.map(([w, e]) => (
            <li key={w} className="flex items-center gap-1 rounded-full bg-raised py-0.5 pl-2.5 pr-0.5 text-sm">
              <span aria-hidden>{e}</span> <span className="max-w-[8rem] truncate">{textOf(Number(w))}</span>
              <IconButton size="sm" label={`Remove ${e} from “${textOf(Number(w))}”`} icon={X} onClick={() => store.getState().edit("Removed an emoji", (d) => void delete captionsTrack(d)!.emoji[w])} />
            </li>
          ))}
        </ul>
      )}
      {offer && offer.length > 0 ? (
        <div className="rounded-md border border-line p-3">
          <p className="mb-2 text-sm font-semibold">Suggested</p>
          <ul className="space-y-1">
            {offer.map((s, n) => (
              <li key={s.word}>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={s.on} onChange={(e) => setOffer(offer.map((o, m) => (m === n ? { ...o, on: e.target.checked } : o)))} className="h-4 w-4 accent-[var(--amber)]" />
                  <span aria-hidden className="text-lg">{s.emoji}</span>
                  <span>on “{s.text}”</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="primary" disabled={!offer.some((o) => o.on)} onClick={() => {
              const take = offer.filter((o) => o.on);
              store.getState().edit(take.length === 1 ? "Added an emoji" : `Added ${take.length} emoji`, (d) => {
                const t = captionsTrack(d)!;
                for (const o of take) t.emoji[String(o.word)] = o.emoji;
              });
              setOffer(null);
            }}>Add the ones chosen</Button>
            <Button size="sm" variant="quiet" onClick={() => setOffer(null)}>Not now</Button>
          </div>
        </div>
      ) : (
        <Button size="sm" onClick={() => void suggest()} disabled={busy}>{busy ? "Looking…" : "Suggest emoji"}</Button>
      )}
    </Section>
  );
}

// --- saved looks ----------------------------------------------------------------------------------------------

function LooksSection({ store, style, doc, fonts }: { store: EditorStore; style: CaptionStyleDoc; doc: Doc; fonts: RegistryEntry[] }) {
  const [looks, setLooks] = useState<CaptionLook[]>([]);
  const [name, setName] = useState("");
  useEffect(() => {
    api.captionLooks().then(setLooks).catch(() => undefined);
  }, []);
  const apply = (look: CaptionLook) => {
    const s = { ...(look.style as Partial<CaptionStyleDoc>) };
    // A look made with a font imported into another video: keep the style's own font here.
    if (s.font && !fonts.some((f) => f.id === s.font) && !doc.assets[s.font]) s.font = null;
    store.getState().edit(`Caption look: ${look.name}`, (d) => {
      const t = captionsTrack(d);
      if (t) Object.assign(t.style, s);
    });
  };
  const save = async () => {
    const n = name.trim();
    if (!n) return;
    const s: Record<string, unknown> = { ...style };
    if (s.font && doc.assets[String(s.font)]) s.font = null; // imported fonts belong to this video
    try {
      setLooks(await api.saveCaptionLook(n, s));
      setName("");
      toast(`Saved “${n}”. It's here for every clip.`);
    } catch (e) {
      toast(toFriendly(e).message || toFriendly(e).title);
    }
  };
  return (
    <Section title="My caption looks">
      {looks.length > 0 && (
        <ul className="space-y-1">
          {looks.map((l) => (
            <li key={l.name} className="flex items-center gap-1">
              <Button size="sm" variant="quiet" className="flex-1 justify-start" onClick={() => apply(l)}>{l.name}</Button>
              <IconButton size="sm" label={`Delete the look “${l.name}”`} icon={Trash2} onClick={() => void api.deleteCaptionLook(l.name).then(setLooks).catch(() => undefined)} />
            </li>
          ))}
        </ul>
      )}
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <label className="min-w-0 flex-1">
          <span className="mb-1.5 block text-sm font-semibold">Save this look as</span>
          <Input value={name} maxLength={40} onChange={(e) => setName(e.target.value)} placeholder="My style" />
        </label>
        <IconButton label="Save the look" icon={Plus} type="submit" disabled={!name.trim()} />
      </form>
    </Section>
  );
}

// --- fixing words --------------------------------------------------------------------------------------------

function FixWords({ store, heard, edits }: { store: EditorStore; heard: WindowWord[]; edits: Record<string, string> }) {
  const [editing, setEditing] = useState<{ i: number; value: string } | null>(null);
  const commit = () => {
    if (!editing) return;
    const original = heard.find((w) => w.i === editing.i)?.text.trim() ?? "";
    const value = editing.value.trim();
    store.getState().edit(value ? "Fixed a word" : "Hid a word", (d) => {
      const t = captionsTrack(d);
      if (!t) return;
      if (value === original) delete t.wordEdits[String(editing.i)];
      else t.wordEdits[String(editing.i)] = value;
    });
    setEditing(null);
  };
  return (
    <Section title="Fix a word">
      <p className="text-sm text-muted">Click a word to change its spelling. It stays at the same moment. Leave it empty to hide it. Double-click a caption on the timeline to fix it there.</p>
      {heard.length === 0 ? (
        <p className="text-muted">No words were heard in this clip.</p>
      ) : (
        <div role="group" aria-label="Words in this clip" className="max-h-[22rem] overflow-y-auto rounded-md border border-line p-3 leading-8">
          {heard.map((w, n) => {
            const key = String(w.i);
            const fixed = key in edits;
            const shownText = fixed ? edits[key] : w.text.trim();
            if (editing?.i === w.i) {
              return (
                <input
                  key={`${key}-${n}`}
                  autoFocus
                  aria-label={`New spelling for “${w.text.trim()}”`}
                  value={editing.value}
                  onChange={(e) => setEditing({ i: w.i, value: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      commit();
                    } else if (e.key === "Escape") setEditing(null);
                  }}
                  onBlur={commit}
                  maxLength={60}
                  className="mr-1 rounded-sm border border-amber bg-bay px-1"
                  style={{ width: `${Math.max(4, editing.value.length + 2)}ch` }}
                />
              );
            }
            return (
              <button
                key={`${key}-${n}`}
                type="button"
                onClick={() => setEditing({ i: w.i, value: shownText })}
                title={fixed ? `Heard as “${w.text.trim()}”` : undefined}
                aria-label={fixed ? (shownText ? `${shownText}, changed from ${w.text.trim()}` : `${w.text.trim()}, hidden`) : undefined}
                className={`mr-1 rounded-sm px-0.5 hover:outline hover:outline-2 hover:outline-amber ${fixed ? (shownText ? "underline decoration-amber decoration-2 underline-offset-4" : "text-muted line-through") : ""}`}
              >
                {shownText || w.text.trim()}
              </button>
            );
          })}
        </div>
      )}
    </Section>
  );
}
