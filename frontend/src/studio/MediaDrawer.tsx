// The Media drawer: more video for the edit. Import a video or a picture from my computer (checked, and kept in the
// project's folder), then add it as a piece of the main track or as an inset on top; add another moment of this
// project's own video (the original, so a piece can start or end anywhere in it); or add a moment picked for
// another clip of the same project.
import { useRef, useState } from "react";
import { Film, ImagePlus, PictureInPicture2, Plus, Upload, X } from "lucide-react";
import { api, importVideo, toFriendly, type AssetOut, type ClipOut } from "../api/client";
import { Button, IconButton, ProgressBar, toast } from "../ui";
import { mainTrack, MIN_ITEM, type Doc } from "./doc";
import { formatClock } from "./geometry";
import { importFile, refreshLibrary, useLibrary } from "./library";
import { addInset, addPiece, libraryAsset } from "./motion-ops";
import { addImage } from "./overlay-ops";
import { newId } from "./ops";
import { TimeField } from "./panel-parts";
import type { PreviewEngine } from "./preview/engine";
import type { EditorStore } from "./store";
import { selectAdded } from "./keys";

const VIDEO_ACCEPT = ".mp4,.mov,.mkv,.webm,.m4v,video/mp4,video/quicktime,video/x-matroska,video/webm";
const IMAGE_ACCEPT = "image/png,image/jpeg,image/webp";
const PIECE_MAX = 30; // a long video starts as its first 30 seconds; drag the piece's end for more
const STILL_LENGTH = 5;

export default function MediaDrawer({ store, engine, projectId, clipId, clips, sourceDuration }: {
  store: EditorStore; engine: PreviewEngine | null; projectId: number; clipId: number; clips: ClipOut[]; sourceDuration: number;
}) {
  const lib = useLibrary(projectId);
  const videoInput = useRef<HTMLInputElement>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const [upload, setUpload] = useState<{ name: string; progress: number; abort: () => void } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const doc = store.getState().doc;
  const lastSrc = [...mainTrack(doc).items].reverse().find((i) => i.assetId === "src");
  const [from, setFrom] = useState(() => Math.min(lastSrc?.sourceOut ?? 0, Math.max(0, sourceDuration - 5)));
  const [to, setTo] = useState(() => Math.min(sourceDuration, from + 5));

  /** After the one selected piece, or at the end. */
  const where = (d: Doc) => {
    const sel = store.getState().selection;
    const items = mainTrack(d).items;
    return sel.length === 1 && items.some((i) => i.id === sel[0]) ? sel[0] : undefined;
  };
  const piece = (label: string, assetOf: (d: Doc) => string, a: number, b: number, note?: string) => {
    let id = "";
    let after: string | undefined;
    store.getState().edit(label, (d) => {
      after = where(d);
      id = addPiece(d, newId(d, "v"), assetOf(d), a, b, after);
    });
    store.getState().select([id]);
    const it = mainTrack(store.getState().doc).items.find((i) => i.id === id);
    if (it) engine?.seek(it.start);
    toast(`${after ? "Added after the selected piece" : "Added at the end"}.${note ? ` ${note}` : ""}`);
  };
  const inset = (label: string, assetOf: (d: Doc) => string, length: number) => {
    const at = engine?.time ?? 0;
    let id = "";
    store.getState().edit(label, (d) => void (id = addInset(d, newId(d, "v"), assetOf(d), at, 0, Math.min(length, d.duration - at))));
    store.getState().select([id]);
    toast("Added at the playhead. Drag it on the preview to move it.");
  };
  const videoAsset = (a: AssetOut) => (d: Doc) => libraryAsset(d, "video", a.id, a.name);

  const startUpload = (f: File) => {
    const job = importVideo(projectId, f, (p) => setUpload((u) => (u ? { ...u, progress: p } : u)));
    setUpload({ name: f.name, progress: 0, abort: job.abort });
    job.promise
      .then(async (a) => {
        await refreshLibrary(projectId);
        toast(`Imported “${a.name}”.`);
      })
      .catch((e) => {
        const fr = toFriendly(e);
        if (fr.code === "cancelled") return;
        toast(fr.message ? `${fr.title} ${fr.message}` : fr.title);
      })
      .finally(() => setUpload(null));
  };

  const asPiece = async (img: AssetOut) => {
    setBusy(`still-${img.id}`);
    try {
      const v = await api.stillVideo(img.id);
      await refreshLibrary(projectId);
      piece("Added a picture as a piece", videoAsset(v), 0, STILL_LENGTH, `Drag its end to show it for up to ${Math.round(v.duration)} seconds.`);
    } catch (e) {
      const fr = toFriendly(e);
      toast(fr.message ? `${fr.title} ${fr.message}` : fr.title);
    } finally {
      setBusy(null);
    }
  };

  const others = clips.filter((c) => c.id !== clipId && c.end - c.start >= MIN_ITEM);
  const range = to - from >= MIN_ITEM;

  return (
    <div className="space-y-6 px-4 pb-6 pt-4">
      <p className="text-sm text-muted">Use videos and pictures you own or have permission to use.</p>

      <section aria-label="From my computer" className="space-y-3">
        <input ref={videoInput} type="file" accept={VIDEO_ACCEPT} className="sr-only" tabIndex={-1} aria-hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) startUpload(f);
          }} />
        <input ref={imageInput} type="file" accept={IMAGE_ACCEPT} className="sr-only" tabIndex={-1} aria-hidden
          onChange={async (e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            setBusy("image");
            await importFile(projectId, "image", f);
            setBusy(null);
          }} />
        {upload ? (
          <div className="space-y-2 rounded-md border border-line p-3">
            <div className="flex items-center gap-2">
              <p className="min-w-0 flex-1 truncate text-sm font-medium">{upload.progress < 1 ? `Importing “${upload.name}”` : "Checking it and making a light copy…"}</p>
              <IconButton size="sm" label="Stop importing" icon={X} onClick={upload.abort} />
            </div>
            <ProgressBar value={upload.progress < 1 ? upload.progress * 0.9 : 0.95} label={`Importing ${upload.name}`} size="sm" />
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button icon={Upload} onClick={() => videoInput.current?.click()}>Import a video</Button>
            <Button icon={ImagePlus} busy={busy === "image"} disabled={busy === "image"} onClick={() => imageInput.current?.click()}>Import a picture</Button>
          </div>
        )}
        <p className="text-sm text-muted">MP4, MOV, MKV, WebM or M4V up to 10 minutes; PNG, JPEG or WebP pictures. They stay in this project's folder.</p>
      </section>

      {lib.videos.length > 0 && (
        <section aria-labelledby="media-videos-head">
          <h3 id="media-videos-head" className="mb-2 text-sm font-semibold text-muted">My videos</h3>
          <ul className="space-y-2">
            {lib.videos.map((a) => (
              <li key={a.id} className="rounded-md border border-line p-2.5">
                <p className="truncate text-sm font-medium" title={a.name}>{a.name}</p>
                <p className="text-sm text-muted">{formatClock(a.duration)} · {a.width} × {a.height}{a.has_audio ? "" : " · no sound"}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <Button size="sm" icon={Plus} onClick={() => piece("Added a video as a piece", videoAsset(a), 0, Math.min(a.duration, PIECE_MAX),
                    a.duration > PIECE_MAX ? `It starts as the first ${PIECE_MAX} seconds; drag its end for more.` : undefined)}>Add as a piece</Button>
                  <Button size="sm" icon={PictureInPicture2} onClick={() => inset("Added a video as an inset", videoAsset(a), a.duration)}>Add as an inset</Button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {lib.images.length > 0 && (
        <section aria-labelledby="media-images-head">
          <h3 id="media-images-head" className="mb-2 text-sm font-semibold text-muted">My pictures</h3>
          <ul className="space-y-2">
            {lib.images.map((a) => (
              <li key={a.id} className="flex gap-3 rounded-md border border-line p-2.5">
                <img src={a.url} alt="" loading="lazy" className="h-14 w-14 shrink-0 rounded bg-bay object-contain" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium" title={a.name}>{a.name}</p>
                  <div className="mt-1.5 flex flex-wrap gap-2">
                    <Button size="sm" icon={Plus} busy={busy === `still-${a.id}`} disabled={busy !== null} onClick={() => void asPiece(a)}>Add as a piece</Button>
                    <Button size="sm" icon={PictureInPicture2} onClick={() => {
                      const at = engine?.time ?? 0;
                      let id = "";
                      store.getState().edit("Added a picture", (d) => void (id = addImage(d, a.id, a.name, Math.min(at, Math.max(0, d.duration - 0.5)))));
                      selectAdded(store, engine, id ? [id] : []);
                    }}>Add on top</Button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="media-source-head" className="space-y-3">
        <h3 id="media-source-head" className="text-sm font-semibold text-muted">Another moment of this video</h3>
        <TimeField label="From" value={from} fps={doc.canvas.fps} onChange={(t) => setFrom(Math.max(0, Math.min(t, sourceDuration - MIN_ITEM)))} />
        <TimeField label="To" value={to} fps={doc.canvas.fps} onChange={(t) => setTo(Math.max(0, Math.min(t, sourceDuration)))} />
        <Button size="sm" icon={Film} disabled={!range} onClick={() => piece("Added a moment of the video", () => "src", from, to)}>
          Add {range ? formatClock(to - from) : "the moment"} as a piece
        </Button>
        {!range && <p className="text-sm text-muted">The end must come after the start.</p>}
      </section>

      {others.length > 0 && (
        <section aria-labelledby="media-clips-head">
          <h3 id="media-clips-head" className="mb-2 text-sm font-semibold text-muted">Moments from my other clips</h3>
          <ul className="space-y-1">
            {others.map((c) => (
              <li key={c.id} className="flex items-center gap-2 rounded-md px-1 py-1 hover:bg-raised">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium" title={c.title}>{c.title || "Untitled clip"}</p>
                  <p className="text-sm text-muted">{formatClock(c.start)} to {formatClock(c.end)} · {formatClock(c.end - c.start)}</p>
                </div>
                <IconButton size="sm" label={`Add “${c.title || "this clip"}” as a piece`} icon={Plus} onClick={() => piece("Added a moment from another clip", () => "src", c.start, c.end)} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
