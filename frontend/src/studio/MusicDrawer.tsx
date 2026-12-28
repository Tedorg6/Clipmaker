// The Music tab of the Audio drawer: import your own songs (MP3, WAV, M4A or AAC: checked and kept in the project's folder),
// listen to them, and add one at the playhead (or drag it onto the timeline). Nothing is bundled or downloaded.
import { useRef, useState } from "react";
import { Play, Plus, Square, Upload } from "lucide-react";
import { Button, IconButton, toast } from "../ui";
import { formatClock } from "./geometry";
import { importFile, useLibrary } from "./library";
import { listen, useListening } from "./listen";
import type { PreviewEngine } from "./preview/engine";
import { SOUND_DRAG_TYPE, type SoundDrop } from "./SoundLane";
import { addMusic } from "./sound-ops";
import { useEditor, type EditorStore } from "./store";
import { DrawerEmpty } from "./DrawerEmpty";

export const AUDIO_ACCEPT = ".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/x-m4a,audio/aac";

export default function MusicDrawer({ store, engine, projectId, hasSpeech }: { store: EditorStore; engine: PreviewEngine | null; projectId: number; hasSpeech: boolean }) {
  const lib = useLibrary(projectId);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const playing = useListening();
  const hasMusic = useEditor(store, (s) => s.doc.tracks.some((t) => t.kind === "audio" && t.role === "music" && t.items.length > 0));
  const add = (libraryId: number, duration: number, name: string) => {
    let id = "";
    store.getState().edit("Added music", (d) => void (id = addMusic(d, libraryId, duration, engine?.time ?? 0, hasSpeech)));
    store.getState().select([id]);
    toast(`Added “${name}” at the playhead.`);
  };
  return (
    <div className="space-y-5 px-4 pb-6 pt-4">
      <p className="text-sm text-muted">You need the rights to the music you use.</p>
      <div>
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
            if (a) add(a.id, a.duration, a.name);
          }}
        />
        {!hasMusic && !lib.sounds.length && !busy ? (
          <DrawerEmpty title="No music yet." action="Import music" onAction={() => input.current?.click()}>
            Bring in a song you own (MP3, WAV, M4A or AAC, up to 20 minutes); it gets quieter while people talk.
          </DrawerEmpty>
        ) : (
          <>
            <Button icon={Upload} onClick={() => input.current?.click()} busy={busy} disabled={busy}>{busy ? "Reading the song…" : "Import music"}</Button>
            <p className="mt-2 text-sm text-muted">MP3, WAV, M4A or AAC, up to 20 minutes.</p>
          </>
        )}
      </div>
      {lib.sounds.length > 0 && (
        <section aria-labelledby="my-music-head">
          <h3 id="my-music-head" className="mb-2 text-sm font-semibold text-muted">My music</h3>
          <ul className="space-y-1">
            {lib.sounds.map((a) => {
              const drop: SoundDrop = { libraryId: a.id, duration: a.duration, music: true };
              return (
                <li key={a.id} draggable onDragStart={(e) => {
                  e.dataTransfer.setData(SOUND_DRAG_TYPE, JSON.stringify(drop));
                  e.dataTransfer.effectAllowed = "copy";
                }} className="flex items-center gap-2 rounded-md px-1 py-1 hover:bg-raised">
                  <IconButton size="sm" label={playing === `lib-${a.id}` ? `Stop ${a.name}` : `Listen to ${a.name}`} icon={playing === `lib-${a.id}` ? Square : Play}
                    pressed={playing === `lib-${a.id}`} onClick={() => listen(`lib-${a.id}`, a.url)} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium" title={a.name}>{a.name}</p>
                    <p className="text-xs text-muted tabular-nums">{formatClock(a.duration)}{a.bpm ? ` · ${Math.round(a.bpm)} beats a minute` : ""}</p>
                  </div>
                  <IconButton size="sm" label={`Add ${a.name} at the playhead`} icon={Plus} onClick={() => add(a.id, a.duration, a.name)} />
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
