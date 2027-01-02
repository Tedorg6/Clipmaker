// The text that goes with a post (third brief, 5.3): per platform a title (YouTube), a caption and hashtags, within
// the platform's limits, with a counter for each. Made free from the clip's words the first time; each piece can be
// written again in a tone (by the AI in AI mode); always editable, saved as you type; copy one piece or all of it.
import { Copy, RefreshCw, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, toFriendly, type HashtagSetOut, type PlatformOut, type PostTag, type PostTextOut } from "../api/client";
import { Button, Dialog, Field, IconButton, Input, Segmented, TextArea, toast } from "../ui";
import { asTag, everything, hashtagLine, measure, postCaption, splitTags } from "../postText";

type PlatformId = PlatformOut["id"];
type Tone = PostTextOut["tone"];
type Part = "title" | "caption" | "hashtags";

const TONES: { value: Tone; label: string }[] = [
  { value: "plain", label: "Plain" },
  { value: "fun", label: "Fun" },
  { value: "curious", label: "Curious" },
  { value: "professional", label: "Professional" },
];

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast(`Copied the ${what}.`);
  } catch {
    toast("Couldn't copy. Select the text and copy it instead.");
  }
}

function Counter({ n, max, unit, id }: { n: number; max: number | null; unit: string; id: string }) {
  const over = max !== null && n > max;
  return (
    <span id={id} className={`tabular text-sm ${over ? "font-semibold text-danger" : "text-muted"}`}>
      {max === null ? `${n} ${unit}` : `${n.toLocaleString()} / ${max.toLocaleString()} ${unit}`}
      {over && ` · ${(n - max).toLocaleString()} too many`}
    </span>
  );
}

const platformShort: Record<PlatformId, string> = { youtube: "YouTube", instagram: "Instagram", facebook: "Facebook", tiktok: "TikTok" };

/** The post's title, caption and hashtags. `platform` pins it to one platform (the Post panel's tab); `onSaved` hears
 * each save, and a new `refreshKey` reads the text again (after a Fix changed it). */
export function PostTextPanel({ clipId, platform: fixed, onSaved, refreshKey = 0 }: {
  clipId: number;
  platform?: PlatformId;
  onSaved?: () => void;
  refreshKey?: number;
}) {
  const [platforms, setPlatforms] = useState<PlatformOut[] | null>(null);
  const [pid, setPid] = useState<PlatformId>(() => fixed ?? ((localStorage.getItem("clipmaker.postPlatform") as PlatformId) || "youtube"));
  useEffect(() => {
    if (fixed) setPid(fixed);
  }, [fixed]);
  const [text, setText] = useState<PostTextOut | null>(null);
  const [tone, setTone] = useState<Tone>("plain");
  const [busy, setBusy] = useState<Part | null>(null);
  const [made, setMade] = useState<{ source: string; cost: number; part: Part } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<"saved" | "saving" | null>(null);
  const [newTag, setNewTag] = useState("");
  const [sets, setSets] = useState<HashtagSetOut[]>([]);
  const [setName, setSetName] = useState("");
  const pending = useRef<{ timer: number; patch: Partial<PostTextOut> } | null>(null);

  useEffect(() => {
    api.platforms().then((r) => setPlatforms(r.platforms), (e) => setError(toFriendly(e).title));
    api.hashtagSets().then(setSets, () => undefined);
  }, []);

  useEffect(() => {
    let live = true;
    setText(null);
    setMade(null);
    setError(null);
    if (!fixed) localStorage.setItem("clipmaker.postPlatform", pid);
    api.postText(clipId, pid).then(
      (t) => {
        if (!live) return;
        setText(t);
        setTone(t.tone);
      },
      (e) => live && setError(toFriendly(e).title),
    );
    return () => {
      live = false;
    };
  }, [clipId, pid, refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const flush = async () => {
    const p = pending.current;
    if (!p) return;
    window.clearTimeout(p.timer);
    pending.current = null;
    setSaved("saving");
    try {
      await api.savePostText(clipId, pid, p.patch);
      setSaved("saved");
      onSaved?.();
    } catch (e) {
      setError(toFriendly(e).title);
      setSaved(null);
    }
  };
  // Leaving (closing the dialog, another platform) saves what was typed.
  useEffect(() => () => void flush(), [clipId, pid]); // eslint-disable-line react-hooks/exhaustive-deps

  const change = (patch: Partial<PostTextOut>) => {
    setText((t) => (t ? { ...t, ...patch } : t));
    const prev = pending.current;
    if (prev) window.clearTimeout(prev.timer);
    const merged = { ...(prev?.patch ?? {}), ...patch };
    pending.current = { patch: merged, timer: window.setTimeout(() => void flush(), 600) };
    setSaved("saving");
  };

  const platform = platforms?.find((p) => p.id === pid) ?? null;
  const limits = useMemo(() => {
    if (!platform) return null;
    const caption = platform.text.caption;
    const tags = platform.text.hashtags;
    return { title: platform.text.title ?? null, caption, count: (caption.count ?? "chars") as "chars" | "bytes", tags };
  }, [platform]);

  const suggest = async (part: Part, free = false) => {
    await flush();
    setBusy(part);
    setError(null);
    try {
      const r = await api.suggestPostText(clipId, pid, part, tone, free);
      setText((t) => (t ? { ...t, [part]: r.text[part], tone: r.text.tone } : r.text));
      setMade({ source: r.source, cost: r.cost_usd, part });
      setSaved("saved");
      onSaved?.();
    } catch (e) {
      setError(toFriendly(e).message ?? toFriendly(e).title);
    } finally {
      setBusy(null);
    }
  };

  const addTags = (tags: string[], kind: PostTag["kind"] = "own") => {
    if (!text) return;
    const have = new Set(text.hashtags.map((t) => t.tag.toLowerCase()));
    const add = tags.map(asTag).filter((t): t is string => !!t && !have.has(t.toLowerCase()));
    const unique = [...new Set(add)];
    if (unique.length) change({ hashtags: [...text.hashtags, ...unique.map((tag) => ({ tag, kind }))] });
    return unique.length;
  };

  if (error && !text) return <p role="alert" className="text-sm text-danger">{error}</p>;
  if (!platforms || !platform || !limits || !text) {
    return (
      <div className="space-y-4">
        {platforms && !fixed && <PlatformPicker platforms={platforms} value={pid} onChange={setPid} />}
        <p className="text-sm text-muted">Writing the first version from the clip's words…</p>
      </div>
    );
  }

  const posted = postCaption(text.caption, text.hashtags);
  const tagMax = limits.tags.value;
  const unit = limits.count === "bytes" ? "bytes" : "characters";
  const captionLabel = limits.caption.label ?? "Caption";

  return (
    <div className="space-y-5">
      {!fixed && <PlatformPicker platforms={platforms} value={pid} onChange={(v) => void flush().then(() => setPid(v))} />}
      {platform.manual && !fixed && (
        <p className="text-sm text-muted">You post to TikTok yourself: copy this, then paste it into TikTok when you upload the clip.</p>
      )}
      {platform.needs && !fixed && <p className="text-sm text-muted">Posting here needs {platform.needs}.</p>}

      <div className="flex flex-wrap items-end justify-between gap-3">
        <Segmented label="Tone for new suggestions" value={tone} options={TONES} onChange={setTone} size="sm" />
        <div className="flex items-center gap-3">
          <span className="text-sm text-muted" aria-live="polite">{saved === "saving" ? "Saving…" : saved === "saved" ? "Saved" : ""}</span>
          <Button variant="primary" icon={Copy} onClick={() => void copy(everything(platform, text), `text for ${platformShort[pid]}`)}>
            Copy everything
          </Button>
        </div>
      </div>

      {limits.title && (
        <div className="space-y-2">
          <Field label="Title" hint={<Counter id="post-title-count" n={measure(text.title)} max={limits.title.value} unit="characters" />}>
            {(p) => <Input {...p} value={text.title} maxLength={400} onChange={(e) => change({ title: e.target.value.replace(/\n/g, " ") })} />}
          </Field>
          <PieceButtons part="title" label="title" busy={busy} onNew={suggest} onCopy={() => void copy(text.title, "title")} />
        </div>
      )}

      <div className="space-y-2">
        <Field
          label={captionLabel}
          hint={<><span className="sr-only">With the hashtags: </span><Counter id="post-caption-count" n={measure(posted, limits.count)} max={limits.caption.value} unit={`${unit} with the hashtags`} /></>}
        >
          {(p) => <TextArea {...p} rows={5} value={text.caption} maxLength={20000} onChange={(e) => change({ caption: e.target.value })} />}
        </Field>
        <PieceButtons part="caption" label={captionLabel.toLowerCase()} busy={busy} onNew={suggest} onCopy={() => void copy(text.caption, captionLabel.toLowerCase())} />
      </div>

      <section aria-labelledby="post-tags-title" className="space-y-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="post-tags-title" className="text-sm font-semibold">Hashtags</h3>
          <Counter id="post-tags-count" n={text.hashtags.length} max={tagMax} unit={tagMax === null ? (text.hashtags.length === 1 ? "hashtag" : "hashtags") : "hashtags"} />
        </div>
        {text.hashtags.length > 0 ? (
          <ul className="flex flex-wrap gap-2" aria-label="Hashtags in this post">
            {text.hashtags.map((t) => (
              <li key={t.tag} className="flex items-center gap-1 rounded-full bg-panel-2 py-1 pl-3 pr-1 text-sm">
                <span className="font-medium">{t.tag}</span>
                {t.kind !== "own" && <span className="text-xs text-muted">{t.kind}</span>}
                <IconButton size="sm" icon={X} label={`Remove ${t.tag}`} onClick={() => change({ hashtags: text.hashtags.filter((x) => x.tag !== t.tag) })} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">No hashtags yet.</p>
        )}
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const n = addTags(splitTags(newTag));
            if (n === 0 && newTag.trim()) toast("That isn't a hashtag I can use. Use letters and numbers, like #HomeBaking.");
            setNewTag("");
          }}
        >
          <Field label="Add a hashtag" hideLabel>
            {(p) => <Input {...p} value={newTag} placeholder="Add a hashtag" maxLength={200} onChange={(e) => setNewTag(e.target.value)} />}
          </Field>
          <Button type="submit" size="sm">Add</Button>
        </form>
        <p className="text-sm text-muted">Broad tags reach more people; niche tags reach the right ones. A mix of both works best.</p>
        <PieceButtons part="hashtags" label="hashtags" busy={busy} onNew={suggest} onCopy={() => void copy(hashtagLine(text.hashtags), "hashtags")} />
        <details className="rounded-md border border-line p-3">
          <summary className="cursor-pointer text-sm font-semibold">Saved hashtag sets{sets.length ? ` (${sets.length})` : ""}</summary>
          <div className="mt-3 space-y-3">
            {sets.length === 0 && <p className="text-sm text-muted">Save the hashtags you use often, then add them to any clip in one click.</p>}
            {sets.length > 0 && (
              <ul className="space-y-2" aria-label="Saved hashtag sets">
                {sets.map((s) => (
                  <li key={s.id} className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 flex-1 text-sm">
                      <span className="font-semibold">{s.name}</span> <span className="text-muted">{s.tags.join(" ")}</span>
                    </span>
                    <Button size="sm" onClick={() => {
                      const n = addTags(s.tags);
                      toast(n ? `Added ${n} from “${s.name}”.` : `Every hashtag in “${s.name}” is already there.`);
                    }}>Add<span className="sr-only"> “{s.name}”</span></Button>
                    <Button size="sm" variant="quiet" onClick={async () => {
                      await api.deleteHashtagSet(s.id);
                      setSets((all) => all.filter((x) => x.id !== s.id));
                      toast(`Deleted the set “${s.name}”.`);
                    }}>Delete<span className="sr-only"> “{s.name}”</span></Button>
                  </li>
                ))}
              </ul>
            )}
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                if (!text.hashtags.length) return toast("Add some hashtags first, then save them as a set.");
                try {
                  const s = await api.saveHashtagSet(setName.trim() || "My hashtags", text.hashtags.map((t) => t.tag));
                  setSets((all) => [...all.filter((x) => x.id !== s.id), s].sort((a, b) => a.name.localeCompare(b.name)));
                  setSetName("");
                  toast(`Saved the set “${s.name}”.`);
                } catch (err) {
                  toast(toFriendly(err).message ?? toFriendly(err).title);
                }
              }}
            >
              <Field label="Save these hashtags as a set">
                {(p) => <Input {...p} value={setName} placeholder="Name, like Baking" maxLength={60} onChange={(e) => setSetName(e.target.value)} />}
              </Field>
              <Button type="submit" size="sm">Save set</Button>
            </form>
          </div>
        </details>
      </section>

      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      <p className="text-sm text-muted" aria-live="polite">
        {made?.source === "ai"
          ? <>Written by the AI, for ${made.cost.toFixed(3)}. Read it before you post.{" "}
              <button type="button" className="font-semibold underline underline-offset-4" onClick={() => void suggest(made.part, true)}>Free version instead</button></>
          : "Made from this clip's own words, so it only says what the clip says. Change anything you like."}
      </p>
      <p className="text-xs text-muted">
        Limits from {platform.name}'s own documentation, checked {new Date(limits.caption.checked).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })}
        {limits.tags.note ? `. ${limits.tags.note}` : "."}{" "}
        <a className="underline underline-offset-2" href={limits.caption.source} target="_blank" rel="noreferrer noopener">Where this comes from</a>
      </p>
    </div>
  );
}

function PlatformPicker({ platforms, value, onChange }: { platforms: PlatformOut[]; value: PlatformId; onChange: (v: PlatformId) => void }) {
  return <Segmented label="Platform" value={value} options={platforms.map((p) => ({ value: p.id, label: platformShort[p.id], title: p.name }))} onChange={onChange} />;
}

function PieceButtons({ part, label, busy, onNew, onCopy }: { part: Part; label: string; busy: Part | null; onNew: (p: Part) => void; onCopy: () => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      <Button size="sm" icon={RefreshCw} busy={busy === part} disabled={busy !== null && busy !== part} onClick={() => onNew(part)}>
        New {label}
      </Button>
      <Button size="sm" variant="quiet" icon={Copy} onClick={onCopy}>
        Copy {label}
      </Button>
    </div>
  );
}

/** The post text in a dialog, from a clip's card or the editor. */
export function PostTextDialog({ clipId, open, onClose }: { clipId: number; open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} wide title="Post text" onClose={onClose} actions={<Button onClick={onClose}>Done</Button>}>
      {open && <PostTextPanel clipId={clipId} />}
    </Dialog>
  );
}
