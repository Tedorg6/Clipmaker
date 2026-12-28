// The Sound effects tab of the Audio drawer: the built-in sound effects (made by the app itself on first run: pop, whoosh, click and the
// rest), and your own. Click one to add it at the playhead, or drag it onto the timeline; the play button listens.
import { useEffect, useRef, useState } from "react";
import { Play, Square, Upload } from "lucide-react";
import type { BuiltinSound } from "../api/client";
import { Button, IconButton, toast } from "../ui";
import { importFile, useLibrary } from "./library";
import { listen, useListening } from "./listen";
import { AUDIO_ACCEPT } from "./MusicDrawer";
import type { PreviewEngine } from "./preview/engine";
import { builtinSounds } from "./sources";
import { SOUND_DRAG_TYPE, type SoundDrop } from "./SoundLane";
import { addSound } from "./sound-ops";
import { useEditor, type EditorStore } from "./store";
import { DrawerEmpty } from "./DrawerEmpty";

/** A short sound's length: "0.65 s", "0.04 s", "1.4 s". */
const seconds = (d: number) => `${d < 0.1 ? d.toFixed(2) : d < 10 ? d.toFixed(2).replace(/0$/, "") : d.toFixed(0)} s`;

const SHORT = 30; // seconds: imported files this short are listed here as sounds (all of them are in Music)

export default function SoundsDrawer({ store, engine, projectId }: { store: EditorStore; engine: PreviewEngine | null; projectId: number }) {
  const [sounds, setSounds] = useState<BuiltinSound[]>([]);
  useEffect(() => void builtinSounds().then(setSounds), []);
  const lib = useLibrary(projectId);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const playing = useListening();
  const touch = matchMedia("(pointer: coarse)").matches; // no dragging onto the timeline with a finger
  const add = (source: { builtin: string } | { libraryId: number }, duration: number, name: string) => {
    let id = "";
    store.getState().edit("Added a sound", (d) => void (id = addSound(d, source, duration, engine?.time ?? 0)));
    store.getState().select([id]);
    toast(`Added “${name}” at the playhead.`);
  };
  const tile = (key: string, label: string, title: string, url: string, duration: number, source: { builtin: string } | { libraryId: number }) => {
    const drop: SoundDrop = "builtin" in source ? { builtin: source.builtin, duration } : { libraryId: source.libraryId, duration, music: false };
    return (
      <li key={key} className="flex items-center gap-1 rounded-md border border-line bg-bay/40 pr-1 hover:border-control-edge">
        <button
          type="button"
          draggable
          onDragStart={(e) => {
            e.dataTransfer.setData(SOUND_DRAG_TYPE, JSON.stringify(drop));
            e.dataTransfer.effectAllowed = "copy";
          }}
          onClick={() => add(source, duration, label)}
          title={`${title} Click to add it at the playhead, or drag it onto the timeline.`}
          className="min-w-0 flex-1 rounded-md px-2 py-2 text-left"
        >
          <span className="block truncate text-sm font-medium">{label}</span>
          <span className="block text-xs text-muted tabular-nums">{seconds(duration)}</span>
          <span className="sr-only">, add it at the playhead</span>
        </button>
        <IconButton size="sm" label={playing === key ? `Stop ${label}` : `Listen to ${label}`} icon={playing === key ? Square : Play} pressed={playing === key}
          onClick={() => listen(key, url)} />
      </li>
    );
  };
  const mine = lib.sounds.filter((a) => a.duration <= SHORT);
  const hasSounds = useEditor(store, (s) => s.doc.tracks.some((t) => t.kind === "audio" && t.role === "effects" && t.items.length > 0));
  const whoosh = sounds.find((s) => s.name === "whoosh");
  return (
    <div className="space-y-5 px-4 pb-6 pt-4">
      {!hasSounds && whoosh && (
        <DrawerEmpty title="No sound effects yet." action="Add a whoosh" onAction={() => add({ builtin: whoosh.name }, whoosh.duration, whoosh.label)}>
          A whoosh on a cut makes it feel quicker.
        </DrawerEmpty>
      )}
      <p className="text-sm text-muted">{touch ? "Tap a sound to add it at the playhead." : "Click a sound to add it at the playhead, or drag it onto the timeline."}</p>
      <ul className="grid grid-cols-2 gap-2" aria-label="Built-in sounds">
        {sounds.map((s) => tile(`builtin-${s.name}`, s.label, s.description, s.url, s.duration, { builtin: s.name }))}
      </ul>
      <section aria-labelledby="my-sounds-head">
        <h3 id="my-sounds-head" className="mb-2 text-sm font-semibold text-muted">My sounds</h3>
        <p className="mb-3 text-sm text-muted">MP3, WAV, M4A or AAC. Use sounds you own or have the rights to use.</p>
        <input
          ref={input}
          type="file"
          accept={AUDIO_ACCEPT}
          className="sr-only"
          tabIndex={-1}
          aria-hidden
          onChange={async (e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            setBusy(true);
            const a = await importFile(projectId, "audio", f);
            setBusy(false);
            if (a) add({ libraryId: a.id }, a.duration, a.name);
          }}
        />
        <Button size="sm" icon={Upload} onClick={() => input.current?.click()} busy={busy} disabled={busy}>{busy ? "Adding…" : "Import a sound"}</Button>
        {mine.length > 0 && (
          <ul className="mt-3 grid grid-cols-2 gap-2">
            {mine.map((a) => tile(`lib-${a.id}`, a.name, a.name, a.url, a.duration, { libraryId: a.id }))}
          </ul>
        )}
      </section>
    </div>
  );
}
