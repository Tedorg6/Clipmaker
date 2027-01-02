// The inspector for the captions: the style, its font, colors, outline, box and size, where they sit (drag
// them on the preview), how many words show at once, key words in a second colour, emoji above them, looks
// you saved, fixing words, and a second language.
import { useEffect, useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { api, toFriendly, type CaptionLook, type EmojiSuggestion, type RegistryEntry, type WindowWord } from "../api/client";
import { CAPTION_HIGHLIGHTS, CAPTION_HIGHLIGHT_DEFAULT, CAPTION_KEYWORD_DEFAULT, CAPTION_TEXT_COLORS, CAPTION_TEXT_DEFAULT, LAYER, LAYER_SWATCHES } from "../content/colors";
import { CAPTION_LABELS } from "../format";
import { Button, ColorPicker, IconButton, Input, Segmented, Select, Slider, Toggle, toast } from "../ui";
import { captionsTrack, mainTrack, speaks, type CaptionStyleDoc, type Doc } from "./doc";
import { Section } from "./panel-parts";
import { useLibrary } from "./library";
import { fontAsset } from "./overlay-ops";
import { BRAND_FONT, BrandFontGroup, copyBrandFile } from "./brand";
import { peek, type EditorStore } from "./store";
import { dollars, useAi } from "./ai";
import TranslationSection from "./TranslationSection";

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
                const applyLibFont = (id: number, family: string) =>
                  edit("Changed the caption font", (d) => {
                    const key = fontAsset(d, id, family);
                    const t = captionsTrack(d);
                    if (t) t.style.font = key;
                  });
                if (v.startsWith(BRAND_FONT)) {
                  void copyBrandFile(projectId, v.slice(BRAND_FONT.length)).then((f) => f && applyLibFont(f.id, f.family));
                } else if (v.startsWith("lib:")) {
                  const id = Number(v.slice(4));
                  const fam = lib.fonts.find((f) => f.id === id);
                  applyLibFont(id, fam?.family || fam?.name || "Imported font");
                } else setStyle("Changed the caption font", { font: v || null });
              }}>
                <option value="">The style's own font</option>
                <BrandFontGroup fonts={fonts} />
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
            {words.some((w) => w.speaker != null) && (
              <Toggle label="Speaker names" hint="The name of whoever is talking, above their words. Rename speakers in Words."
                checked={!!style.speakerNames} onChange={(v) => setStyle(v ? "Showed speaker names" : "Hid speaker names", { speakerNames: v })} />
            )}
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
          <Section title="Key words"><KeyWordHighlights store={store} doc={doc} words={words} clipId={clipId} /></Section>
          <EmojiSection store={store} doc={doc} heard={heard} clipId={clipId} />
          <LooksSection store={store} style={style} doc={doc} fonts={fonts} />
        </>
      )}
      <FixWords store={store} heard={heard} edits={track.wordEdits} />
      <TranslationSection store={store} doc={doc} heard={heard} clipId={clipId} />
    </div>
  );
}

// --- key words ---------------------------------------------------------------------------------------------------

/** A word without the punctuation around it. */
const plain = (text: string) => text.trim().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "") || text.trim();

type KeyOffer = {
  keys: { i: number; text: string; on: boolean }[];
  emoji: { i: number; text: string; emoji: string; on: boolean }[];
  source: string;
  note: string;
  cost: number;
};

/** Words shown in a second colour: picked for you (numbers and names; or by the AI, which also offers emoji)
 * and checked by you first, or marked one by one in Words. */
export function KeyWordHighlights({ store, doc, words, clipId, compact = false }: {
  store: EditorStore; doc: Doc; words: WindowWord[]; clipId: number; compact?: boolean;
}) {
  const track = captionsTrack(doc);
  const ai = useAi();
  const [offer, setOffer] = useState<KeyOffer | null>(null);
  const [busy, setBusy] = useState<"ai" | "free" | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!track) return null;
  // As the captions show it (with your fixes), without the punctuation; the same word marked twice is one chip.
  const textOf = (i: number) => plain(track.wordEdits[String(i)] ?? words.find((w) => w.i === i)?.text ?? `word ${i}`);
  const chips = new Map<string, { text: string; ids: number[] }>();
  for (const i of [...track.keywords].sort((a, b) => a - b)) {
    const text = textOf(i);
    const chip = chips.get(text.toLowerCase()) ?? { text, ids: [] };
    chip.ids.push(i);
    chips.set(text.toLowerCase(), chip);
  }
  const setKeys = (label: string, next: (old: number[]) => number[]) =>
    store.getState().edit(label, (d) => {
      const t = captionsTrack(d);
      if (t) t.keywords = next(t.keywords);
    });
  const find = async (useAi: boolean) => {
    setBusy(useAi ? "ai" : "free");
    setError(null);
    try {
      const r = await api.keywords(clipId, store.getState().doc, useAi);
      const had = new Set(track.keywords);
      const fresh = r.keywords.filter((k) => !had.has(k.i));
      const emoji = useAi ? r.emoji.filter((e) => !(String(e.i) in track.emoji)) : [];
      if (!fresh.length && !emoji.length) {
        toast(r.keywords.length ? "Those key words are already marked." : "No words stand out as key words.");
        return;
      }
      setOffer({ keys: fresh.map((k) => ({ ...k, on: true })), emoji: emoji.map((e) => ({ ...e, on: true })), source: r.source, note: r.note, cost: r.cost_usd });
    } catch (e) {
      const f = toFriendly(e);
      setError(f.message ? `${f.title} ${f.message}` : f.title);
    } finally {
      setBusy(null);
    }
  };
  const use = () => {
    if (!offer) return;
    const take = offer.keys.filter((k) => k.on).map((k) => k.i);
    const em = offer.emoji.filter((e) => e.on);
    const label = take.length
      ? take.length === 1 ? "Marked a key word" : `Marked ${take.length} key words`
      : em.length === 1 ? "Added an emoji" : `Added ${em.length} emoji`;
    store.getState().edit(label, (d) => {
      const t = captionsTrack(d);
      if (!t) return;
      t.keywords = [...new Set([...t.keywords, ...take])].sort((a, b) => a - b);
      for (const e of em) t.emoji[String(e.i)] = e.emoji;
    });
    setOffer(null);
  };
  return (
    <div className="space-y-3">
      {compact && <h3 className="text-sm font-semibold">Key words</h3>}
      <ColorPicker label="Key word color" value={track.style.keywordColor || CAPTION_KEYWORD_DEFAULT} swatches={CAPTION_HIGHLIGHTS}
        onChange={(c) => store.getState().edit("Changed the key word color", (d) => {
          const t = captionsTrack(d);
          if (t) t.style.keywordColor = c.toUpperCase();
        }, "caption-keyword")} />
      {chips.size > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <ul className="flex flex-wrap gap-2" aria-label="Key words">
            {[...chips.values()].map(({ text, ids }) => (
              <li key={ids[0]} className="flex items-center gap-1 rounded-full bg-raised py-0.5 pl-2.5 pr-0.5 text-sm">
                <span className="max-w-[8rem] truncate font-semibold">{text}</span>
                {ids.length > 1 && <span className="text-muted">×{ids.length}</span>}
                <IconButton size="sm" label={`Not a key word: “${text}”`} icon={X}
                  onClick={() => setKeys(ids.length === 1 ? "Unmarked a key word" : `Unmarked ${ids.length} key words`, (old) => old.filter((k) => !ids.includes(k)))} />
              </li>
            ))}
          </ul>
          <button type="button" className="text-sm underline underline-offset-2" onClick={() => setKeys("Unmarked the key words", () => [])}>Clear</button>
        </div>
      )}
      {offer ? (
        <div className="rounded-md border border-line p-3">
          <p className="mb-2 text-sm text-muted">
            {offer.source === "ai" ? `Chosen by the AI${offer.cost ? ` (cost $${offer.cost.toFixed(4)})` : ""}.` : "Numbers, names and nouns that stand out."} {offer.note}
          </p>
          <ul className="max-h-48 space-y-1 overflow-y-auto" aria-label="Suggested key words">
            {offer.keys.map((k, n) => (
              <li key={k.i}>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={k.on} className="h-4 w-4 accent-amber-fill"
                    onChange={(e) => setOffer({ ...offer, keys: offer.keys.map((o, m) => (m === n ? { ...o, on: e.target.checked } : o)) })} />
                  <span className="font-semibold">{plain(k.text)}</span>
                </label>
              </li>
            ))}
          </ul>
          {offer.emoji.length > 0 && (
            <>
              <p className="mb-1 mt-3 text-sm font-semibold">Emoji over them</p>
              <ul className="space-y-1" aria-label="Suggested emoji">
                {offer.emoji.map((o, n) => (
                  <li key={o.i}>
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={o.on} className="h-4 w-4 accent-amber-fill"
                        onChange={(e) => setOffer({ ...offer, emoji: offer.emoji.map((x, m) => (m === n ? { ...x, on: e.target.checked } : x)) })} />
                      <span aria-hidden className="text-lg">{o.emoji}</span> <span>on “{plain(o.text)}”</span>
                    </label>
                  </li>
                ))}
              </ul>
            </>
          )}
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="primary" disabled={!offer.keys.some((k) => k.on) && !offer.emoji.some((e) => e.on)} onClick={use}>Use the ones chosen</Button>
            <Button size="sm" variant="quiet" onClick={() => setOffer(null)}>Not now</Button>
          </div>
        </div>
      ) : ai.on ? (
        <>
          <Button size="sm" busy={busy === "ai"} disabled={!!busy} onClick={() => void find(true)}>Pick key words and emoji with AI</Button>
          <p className="text-sm text-muted">
            Costs {dollars(ai.estimate(3 * words.length))} on your Anthropic account.{" "}
            <button type="button" className="underline underline-offset-2" disabled={!!busy} onClick={() => void find(false)}>Pick from the words instead</button> (free).
          </p>
        </>
      ) : (
        <>
          <Button size="sm" busy={busy === "free"} disabled={!!busy} onClick={() => void find(false)}>Pick key words</Button>
          {!compact && <p className="text-sm text-muted">Or select words in Words and press Key word.</p>}
        </>
      )}
      {error && <p className="text-sm text-danger" role="alert">{error}</p>}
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
