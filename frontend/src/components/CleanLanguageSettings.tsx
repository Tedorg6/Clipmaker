// Clean language (brief section 6.5): the swear word list, and what happens to swear words in the clips you
// download and in clips for each platform. A clip can still choose for itself in the editor's Smart tools.
import { useEffect, useState } from "react";
import { api, toFriendly } from "../api/client";
import type { components } from "../api/schema";
import { Button, Field, Segmented, TextArea, Toggle, toast } from "../ui";

type Settings = components["schemas"]["CleanSettings"];
type Choice = { audio: "leave" | "mute" | "bleep"; stars: boolean };
type Platform = "youtube" | "instagram" | "facebook" | "tiktok";

const SOUND = [
  { value: "leave" as const, label: "Leave" },
  { value: "mute" as const, label: "Mute" },
  { value: "bleep" as const, label: "Bleep" },
];
const PLATFORMS: { id: Platform; label: string }[] = [
  { id: "youtube", label: "YouTube Shorts" },
  { id: "instagram", label: "Instagram Reels" },
  { id: "facebook", label: "Facebook Reels" },
  { id: "tiktok", label: "TikTok" },
];
const NONE: Choice = { audio: "leave", stars: false };
const listText = (words: string[]) => words.join(", ");
const parse = (text: string) => text.split(/[,\n]/).map((w) => w.trim()).filter(Boolean);

function ChoiceRow({ title, value, onChange }: { title: string; value: Choice; onChange: (c: Choice) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
      <span className="w-40 text-base font-semibold">{title}</span>
      <Segmented size="sm" label={`${title}: swear words in the sound`} hideLabel value={value.audio} options={SOUND} onChange={(audio) => onChange({ ...value, audio })} />
      <Toggle label="Star in captions" checked={value.stars} onChange={(stars) => onChange({ ...value, stars })} />
    </div>
  );
}

export default function CleanLanguageSettings() {
  const [s, setS] = useState<Settings | null>(null);
  const [text, setText] = useState("");
  useEffect(() => {
    api.cleanLanguage().then((v) => {
      setS(v);
      setText(listText(v.words ?? []));
    }).catch(() => setS(null));
  }, []);
  if (!s) return null;
  const save = async (next: Settings, said = "Saved") => {
    try {
      const v = await api.saveCleanLanguage(next);
      setS(v);
      setText(listText(v.words ?? []));
      toast(said);
    } catch (e) {
      toast(toFriendly(e).title);
    }
  };
  const platforms = { youtube: NONE, instagram: NONE, facebook: NONE, tiktok: NONE, ...(s.platforms ?? {}) } as Record<Platform, Choice>;
  const words = s.words ?? [];
  return (
    <>
      <ChoiceRow title="Downloads" value={(s.downloads ?? NONE) as Choice} onChange={(downloads) => void save({ ...s, downloads })} />
      {PLATFORMS.map((p) => (
        <ChoiceRow key={p.id} title={p.label} value={platforms[p.id]} onChange={(c) => void save({ ...s, platforms: { ...platforms, [p.id]: c } })} />
      ))}
      <p className="max-w-prose text-sm text-muted">
        Nothing is cut: a muted or bleeped word stays where it was said. Only the video's own sound changes, never your music. The platform rows are for clips ClipMaker gets
        ready for that platform; a clip can choose for itself in the editor's Smart tools.
      </p>
      <Field label="Swear words" hint={'Separate them with commas. A * at the end matches any ending: "fuck*" finds "fucking" and "fucked".'}>
        {(p) => (
          <TextArea {...p} rows={4} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false}
            onBlur={() => { if (listText(parse(text)) !== listText(words)) void save({ ...s, words: parse(text) }, "Saved the word list"); }} />
        )}
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" onClick={() => void save({ ...s, words: parse(text) }, "Saved the word list")}>Save the list</Button>
        <Button size="sm" variant="quiet" onClick={() => api.resetCleanWords().then((v) => { setS(v); setText(listText(v.words ?? [])); toast("The starting list is back."); }).catch((e) => toast(toFriendly(e).title))}>
          Use the starting list
        </Button>
      </div>
    </>
  );
}
