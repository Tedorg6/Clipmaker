// Settings for a song, a sound effect or a piece's detached sound (in the inspector), and Clean up voice (shown
// with a piece's sound: it works on everyone's voice in the clip).
import { useState } from "react";
import { Play, Square, Trash2 } from "lucide-react";
import { api, toFriendly } from "../api/client";
import { Button, Slider, Toggle, toast } from "../ui";
import { asApi, soundDuration, type AudioItem, type AudioTrack, type Doc } from "./doc";
import { formatClock } from "./geometry";
import { listen, useListening } from "./listen";
import type { PreviewEngine } from "./preview/engine";
import { Section } from "./panel-parts";
import type { SoundInfo } from "./sources";
import { DUCK_DEFAULT, FADE_MAX, findSound, loopToFit, removeSounds, setFade } from "./sound-ops";
import { shownDoc, type EditorStore } from "./store";

const decibels = (v: number) => `${v > 0 ? "plus " : v < 0 ? "minus " : ""}${Math.abs(v)} decibels`;

export default function SoundPanel({ store, item, track, info, name, hasSpeech }: {
  store: EditorStore; item: AudioItem; track: AudioTrack; info: SoundInfo | undefined; name: string; hasSpeech: boolean;
}) {
  const edit = store.getState().edit;
  const id = item.id;
  const change = (label: string, fn: (it: AudioItem) => void, group?: string) => edit(label, (d) => {
    const f = findSound(d, id);
    if (f) fn(f.item);
  }, group);
  const end = () => store.getState().endGroup();
  const dur = soundDuration(item);
  const kind = track.role === "music" ? "Music" : track.role === "voice" ? "Detached sound" : "Sound";
  const fileLonger = info ? info.duration - item.sourceIn > dur + 0.05 : false;
  return (
    <div>
      <Section title={kind}>
        <p className="truncate text-sm font-medium" title={name}>{name}</p>
        <p className="text-sm text-muted tabular-nums">
          From {formatClock(item.start)} for {formatClock(dur)}{item.loop ? ", looping" : ""}.
          {info?.beats.length ? " Cuts and edges snap to its beats." : ""}
        </p>
        <Button size="sm" icon={Trash2} onClick={() => {
          edit(`Deleted ${kind === "Music" ? "the music" : "a sound"}`, (d) => removeSounds(d, [id]));
          store.getState().select([]);
        }}>Delete</Button>
      </Section>
      <Section title="Level">
        <Toggle label="Mute" checked={item.muted} onChange={(m) => change(m ? "Muted a sound" : "Turned a sound on", (it) => void (it.muted = m))} />
        <Slider label="Volume" value={item.volumeDb} min={-30} max={6} step={1} defaultValue={0} unit=" dB" format={decibels}
          onChange={(v) => change("Changed the volume", (it) => void (it.volumeDb = v), `vol-${id}`)} onCommit={end} />
        <Slider label="Fade in" value={item.fadeIn} min={0} max={Math.min(FADE_MAX, Math.floor(dur * 10) / 10)} step={0.1} defaultValue={0} unit=" s"
          format={(v) => (v ? `${v} seconds` : "No fade")} onChange={(v) => edit("Changed a fade-in", (d) => setFade(d, id, "in", v), `fin-${id}`)} onCommit={end} />
        <Slider label="Fade out" value={item.fadeOut} min={0} max={Math.min(FADE_MAX, Math.floor(dur * 10) / 10)} step={0.1} defaultValue={0} unit=" s"
          format={(v) => (v ? `${v} seconds` : "No fade")} onChange={(v) => edit("Changed a fade-out", (d) => setFade(d, id, "out", v), `fout-${id}`)} onCommit={end} />
      </Section>
      {track.role !== "voice" && (
        <Section title="Timing">
          <Toggle label="Loop to fit the clip" checked={item.loop}
            hint={item.loop ? "Plays again and again until the clip ends." : fileLonger ? "Plays again and again until the clip ends, instead of once." : "Plays again and again until the clip ends."}
            onChange={(on) => edit(on ? "Looped a sound" : "Stopped looping a sound", (d) => loopToFit(d, id, on))} />
        </Section>
      )}
      {track.role !== "voice" && hasSpeech && (
        <Section title="When people talk">
          <Toggle label="Make it quieter when people talk" checked={item.duck.enabled}
            hint="Follows the words in the transcript, in the preview as in the export."
            onChange={(on) => change(on ? "Made a sound quieter under speech" : "Stopped making a sound quieter under speech", (it) => void (it.duck.enabled = on))} />
          {item.duck.enabled && (
            <Slider label="How much quieter" value={-item.duck.amountDb} min={3} max={30} step={1} defaultValue={-DUCK_DEFAULT} unit=" dB" format={(v) => `${v} decibels quieter`}
              onChange={(v) => change("Changed how much quieter", (it) => void (it.duck.amountDb = -v), `duck-${id}`)} onCommit={end} />
          )}
        </Section>
      )}
    </div>
  );
}

/** Clean up voice for the whole clip: a switch, how strong, and a sample to hear before and after. */
export function CleanVoice({ store, doc, engine, clipId }: { store: EditorStore; doc: Doc; engine: PreviewEngine | null; clipId: number }) {
  const clean = doc.voice.clean;
  const [busy, setBusy] = useState(false);
  const playing = useListening();
  const set = (v: number, group?: string) => store.getState().edit(v > 0 ? "Changed Clean up voice" : "Turned off Clean up voice", (d) => void (d.voice.clean = v), group);
  const sample = async () => {
    if (playing === "voice-sample") return listen("voice-sample", "");
    setBusy(true);
    try {
      const blob = await api.voiceSample(clipId, asApi(shownDoc(store.getState())), engine?.time ?? 0, clean || 0.6);
      listen("voice-sample", URL.createObjectURL(blob), true);
    } catch (e) {
      toast(toFriendly(e).message || "The sample couldn't be made.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Toggle label="Clean up voice" checked={clean > 0} hint="Takes away rumble and steady background noise, and evens out the volume, for the whole clip."
        onChange={(on) => set(on ? 0.6 : 0)} />
      {clean > 0 && (
        <Slider label="Strength" value={Math.round(clean * 100)} min={10} max={100} step={5} defaultValue={60} unit="%" format={(v) => `${v} percent`}
          onChange={(v) => set(v / 100, "clean")} onCommit={() => store.getState().endGroup()} />
      )}
      <Button size="sm" icon={playing === "voice-sample" ? Square : Play} busy={busy} onClick={() => void sample()}>
        {playing === "voice-sample" ? "Stop" : "Hear a sample"}
      </Button>
      {playing === "voice-sample" && <p className="text-sm text-muted" role="status">Before, then after.</p>}
    </>
  );
}
