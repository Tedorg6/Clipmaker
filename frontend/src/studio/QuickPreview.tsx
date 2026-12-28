// Quick preview: the next five seconds from the playhead, rendered small by the real export pipeline, so what
// the export will look like can be checked exactly (fonts, looks, effects, sound) without exporting the clip.
import { useEffect, useRef, useState } from "react";
import { Film, RotateCcw, X } from "lucide-react";
import { api, toFriendly, type ExportOut } from "../api/client";
import { isActive, watchExport } from "../hooks/useExports";
import { IconButton, ProgressBar } from "../ui";
import { asApi } from "./doc";
import { formatClock } from "./geometry";
import type { PreviewEngine } from "./preview/engine";
import { shownDoc, type EditorStore } from "./store";

export const QUICK_SECONDS = 5;

export function useQuickPreview(store: EditorStore, engine: PreviewEngine | null, clipId: number) {
  const [job, setJob] = useState<ExportOut | null>(null);
  const [from, setFrom] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const stop = useRef<AbortController | null>(null);
  useEffect(() => () => stop.current?.abort(), []);

  const start = async () => {
    stop.current?.abort();
    const ctl = new AbortController();
    stop.current = ctl;
    const doc = shownDoc(store.getState());
    const at = Math.min(engine?.time ?? 0, Math.max(0, doc.duration - 0.5));
    engine?.pause();
    setFrom(at);
    setError(null);
    setOpen(true);
    setJob(null);
    try {
      const first = await api.previewRender(clipId, at, asApi(doc));
      setJob(first);
      const done = await watchExport(first.id, setJob, ctl.signal);
      if (done.status === "failed") setError(done.error?.title ?? "The quick preview didn't finish.");
    } catch (e) {
      if ((e as Error).name !== "AbortError") setError(toFriendly(e).title);
    }
  };
  const close = () => {
    stop.current?.abort();
    if (job && isActive(job)) void api.cancelExport(job.id).catch(() => undefined);
    setOpen(false);
  };
  return { job, from, error, open, start, close };
}

export function QuickPreviewButton({ onClick, disabled, busy }: { onClick: () => void; disabled?: boolean; busy?: boolean }) {
  return (
    <IconButton label={`Quick preview: the next ${QUICK_SECONDS} seconds, made the way the export makes them`} icon={Film} onClick={onClick} disabled={disabled || busy} />
  );
}

/** The result, over the preview: plays once it's made, with where it came from and how to make it again.
 *  It stays inside the preview area: the caller sizes it to the space there. */
export function QuickPreviewPlayer({ q, width, ratio }: { q: ReturnType<typeof useQuickPreview>; width: number; ratio: number }) {
  if (!q.open) return null;
  const { job } = q;
  const done = job?.status === "done" && job.file_url;
  const narrow = width < 190; // a short preview area: the title moves under the picture, beside the times
  const times = `${formatClock(q.from)} to ${formatClock(q.from + QUICK_SECONDS)}`;
  return (
    <div role="dialog" aria-label="Quick preview" className="absolute right-3 top-3 z-20 flex max-h-[calc(100%-1.5rem)] flex-col gap-2 overflow-y-auto rounded-lg border border-line bg-panel p-2 shadow-float" style={{ width }}>
      <div className={`flex items-center gap-1 pl-1 ${narrow ? "justify-end" : "justify-between"}`}>
        {!narrow && <span className="truncate text-sm font-semibold">Quick preview</span>}
        <span className="flex shrink-0 items-center">
          {(done || q.error) && <IconButton size="sm" label="Again from the playhead" icon={RotateCcw} onClick={() => void q.start()} />}
          <IconButton size="sm" label="Close the quick preview" icon={X} onClick={q.close} />
        </span>
      </div>
      <div className="flex w-full shrink-0 items-center justify-center overflow-hidden rounded-md bg-black" style={{ aspectRatio: ratio }}>
        {done ? (
          <video key={job.id} src={job.file_url!} autoPlay controls playsInline className="h-full w-full object-contain" aria-label={`The export from ${formatClock(q.from)}`} />
        ) : q.error ? (
          <p className="p-3 text-center text-sm text-paper">{q.error}</p>
        ) : (
          <div className="w-4/5">
            <ProgressBar size="sm" value={job && job.status === "running" ? job.progress : 0} label={job?.status === "running" ? "Making it" : "Starting"} />
          </div>
        )}
      </div>
      <p className="px-1 text-xs text-muted">
        {narrow ? <><span className="font-semibold text-paper">Quick preview</span>, {times}</> : `${times}, small, through the real export.`}
      </p>
    </div>
  );
}
