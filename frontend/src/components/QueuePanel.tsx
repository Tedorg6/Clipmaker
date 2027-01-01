import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp, FolderInput, Pause, Play, X } from "lucide-react";
import { api, toFriendly, type QueueItem } from "../api/client";
import { IconButton, ProgressBar, Thumb, toast } from "../ui";
import { formatEta, shortLink } from "../format";
import { Link } from "../router";
import type { PendingUpload } from "../uploadQueue";
import { onPhone } from "../phone/mode";


/**
 * The videos waiting to be made into clips, one at a time: the one being worked on first, then the rest in the
 * order they'll be done. Each can be moved up or down, paused (it keeps its place) and removed.
 */
export default function QueuePanel({ uploads, refreshKey, onCancelUpload }: { uploads: PendingUpload[]; refreshKey: number; onCancelUpload: (key: number) => void }) {
  const [items, setItems] = useState<QueueItem[] | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const live = useRef(true);

  const load = useCallback(async () => {
    try {
      const q = await api.queue();
      if (live.current) setItems(q.items);
    } catch {
      /* the next look will try again */
    }
  }, []);

  useEffect(() => {
    live.current = true;
    void load();
    const t = setInterval(() => void load(), 2000);
    return () => {
      live.current = false;
      clearInterval(t);
    };
  }, [load, refreshKey]);

  const act = async (id: number, f: () => Promise<unknown>) => {
    setBusy(id);
    try {
      await f();
      await load();
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(null);
    }
  };

  const movable = (items ?? []).filter((it) => it.state !== "working");
  const move = (id: number, by: -1 | 1) => {
    const ids = movable.map((it) => it.project_id);
    const i = ids.indexOf(id);
    const j = i + by;
    if (i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    // Show the new order at once; the answer from the server confirms it.
    setItems((cur) => (cur ? [...cur.filter((it) => it.state === "working"), ...ids.map((x) => cur.find((it) => it.project_id === x)!)] : cur));
    void act(id, () => api.setQueueOrder(ids).then((q) => setItems(q.items)));
  };

  const remove = (it: QueueItem) =>
    act(it.project_id, async () => {
      const r = await api.removeQueued(it.project_id);
      toast(r.message);
    });

  const count = (items?.length ?? 0) + uploads.length;
  if (count === 0) return null;
  let place = 0;

  return (
    <section aria-labelledby="queue-title" className="mt-12">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="queue-title" className="font-display text-xl font-semibold">
          Queue
        </h2>
        <p className="text-sm text-muted">
          {count} video{count === 1 ? "" : "s"} · made one at a time, in this order
        </p>
      </div>
      <ol className="mt-4 divide-y divide-line overflow-hidden rounded-lg bg-panel">
        {(items ?? []).map((it) => {
          const k = it.state === "working" ? -1 : place++;
          const percent = Math.round((it.job.progress ?? 0) * 100);
          const title = it.title || (it.source_url ? shortLink(it.source_url) : "Uploaded file");
          return (
            <li key={it.project_id} className="flex items-center gap-3 p-3 sm:gap-4">
              <Thumb src={it.thumbnail_url} alt="" className="hidden h-14 w-24 shrink-0 rounded-md sm:block" />
              <div className="min-w-0 flex-1">
                <Link href={`/project/${it.project_id}`} className="line-clamp-1 text-base font-semibold hover:underline">
                  {title}
                </Link>
                <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-sm text-muted">
                  {it.state === "working" ? (
                    <span className="font-semibold text-paper">
                      {it.job.stage || "Starting"} · <span className="tabular">{percent}%</span>
                    </span>
                  ) : it.state === "paused" ? (
                    <span className="font-semibold text-amber-text">Paused</span>
                  ) : (
                    <span>{k === 0 && !(items ?? []).some((x) => x.state === "working") ? "Starting next" : `Waiting · ${ordinal(k + 1)} in line`}</span>
                  )}
                  {it.state === "working" && it.job.eta_seconds ? <span>{formatEta(it.job.eta_seconds)}</span> : null}
                  {it.from_watch_folder && (
                    <span className="inline-flex items-center gap-1">
                      <FolderInput aria-hidden size={14} /> From the watch folder
                    </span>
                  )}
                </p>
                {it.state === "working" && (
                  <div className="mt-2 max-w-md">
                    <ProgressBar value={it.job.progress ?? 0} label={`Progress for ${title}`} />
                  </div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-0.5">
                {it.state !== "working" && (
                  <>
                    <IconButton label={`Move ${title} up`} icon={ChevronUp} size="sm" disabled={k === 0 || busy !== null} onClick={() => move(it.project_id, -1)} />
                    <IconButton label={`Move ${title} down`} icon={ChevronDown} size="sm" disabled={k === movable.length - 1 || busy !== null} onClick={() => move(it.project_id, 1)} />
                  </>
                )}
                {it.state === "paused" ? (
                  <IconButton label={`Resume ${title}`} icon={Play} size="sm" disabled={busy !== null} onClick={() => void act(it.project_id, () => api.resumeQueued(it.project_id))} />
                ) : (
                  <IconButton label={`Pause ${title}`} icon={Pause} size="sm" disabled={busy !== null} onClick={() => void act(it.project_id, () => api.pauseQueued(it.project_id))} />
                )}
                {!onPhone() && (
                  <IconButton label={`Remove ${title} from the queue`} icon={X} size="sm" disabled={busy !== null} onClick={() => void remove(it)} />
                )}
              </div>
            </li>
          );
        })}
        {uploads.map((u) => (
          <li key={`u${u.key}`} className="flex items-center gap-3 p-3 sm:gap-4">
            <div className="hidden h-14 w-24 shrink-0 rounded-md bg-raised sm:block" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="line-clamp-1 text-base font-semibold">{u.name}</p>
              <p className="mt-0.5 text-sm text-muted">
                {u.started ? (
                  <>
                    Uploading · <span className="tabular">{Math.round(u.progress * 100)}%</span>
                  </>
                ) : (
                  "Waiting to upload"
                )}
              </p>
              {u.started && (
                <div className="mt-2 max-w-md">
                  <ProgressBar value={u.progress} label={`Upload progress for ${u.name}`} />
                </div>
              )}
            </div>
            <IconButton label={`Don't upload ${u.name}`} icon={X} size="sm" onClick={() => onCancelUpload(u.key)} />
          </li>
        ))}
      </ol>
    </section>
  );
}

function ordinal(n: number): string {
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${s}`;
}
