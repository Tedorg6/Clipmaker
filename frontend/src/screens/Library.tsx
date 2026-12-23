import { useEffect, useState } from "react";
import { api, toFriendly, type FriendlyError, type ProjectSummary, type StorageOut } from "../api/client";
import { Button, Dialog, EmptyState, ErrorPanel, Thumb, toast } from "../components/ui";
import { formatBytes, formatDate, formatDuration } from "../format";
import { Link } from "../router";
import { statusWord } from "./Home";

export default function Library() {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [query, setQuery] = useState("");
  const [storage, setStorage] = useState<StorageOut | null>(null);
  const [renaming, setRenaming] = useState<number | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmCleanup, setConfirmCleanup] = useState(false);

  const load = () => {
    setError(null);
    api.projects(query).then(setProjects).catch((e) => setError(toFriendly(e)));
    api.storage().then(setStorage).catch(() => undefined);
  };

  useEffect(() => {
    const t = setTimeout(load, query ? 250 : 0);
    return () => clearTimeout(t);
  }, [query]);

  const saveRename = async (p: ProjectSummary) => {
    const title = newTitle.trim();
    setRenaming(null);
    if (!title || title === p.title) return;
    try {
      await api.rename(p.id, title);
      load();
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  const doDelete = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deleteProject(deleting.id);
      toast(`Deleted. Freed ${formatBytes(deleting.size_bytes)}.`);
      setDeleting(null);
      load();
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(false);
    }
  };

  const cleanup = async () => {
    setBusy(true);
    try {
      const res = await api.cleanup();
      toast(res.freed_bytes > 0 ? `Freed ${formatBytes(res.freed_bytes)}.` : "There was nothing to free up.");
      setConfirmCleanup(false);
      load();
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-3xl font-bold tracking-tight">Library</h1>
        <label className="w-full sm:w-72">
          <span className="sr-only">Search your videos</span>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search your videos"
            className="w-full rounded-xl border border-line bg-surface px-4 py-2.5"
          />
        </label>
      </div>

      {storage && (
        <div className="mt-6 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-surface px-5 py-4">
          <div>
            <p className="font-medium">ClipMaker uses {formatBytes(storage.total_bytes)} of disk space</p>
            <p className="text-sm text-muted">
              Original videos {formatBytes(storage.originals_bytes)} · Clips {formatBytes(storage.clips_bytes)} · Files for editing{" "}
              {formatBytes(storage.working_bytes)} · Listening model {formatBytes(storage.models_bytes)}
            </p>
            <p className="text-sm text-muted">{formatBytes(storage.free_bytes)} free on this disk</p>
          </div>
          <Button onClick={() => setConfirmCleanup(true)} disabled={storage.freeable_bytes === 0}>
            Free up space
          </Button>
        </div>
      )}

      {error && (
        <div className="mt-6">
          <ErrorPanel error={error} onAction={load} />
        </div>
      )}

      <div className="mt-8">
        {projects === null && !error ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <div key={i} className="cm-skeleton h-64 rounded-3xl" />
            ))}
          </div>
        ) : projects && projects.length === 0 ? (
          query ? (
            <EmptyState title="Nothing matches that search." />
          ) : (
            <EmptyState title="No videos yet" action={<Link href="/" className="rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink">Make your first clips</Link>}>
              Every video you turn into clips is saved here, so you can come back to it.
            </EmptyState>
          )
        ) : (
          <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {projects?.map((p) => (
              <li key={p.id} className="overflow-hidden rounded-3xl border border-line bg-surface">
                <Link href={`/project/${p.id}`} className="block" tabIndex={-1} aria-hidden="true">
                  <Thumb src={p.thumbnail_url} alt="" className="aspect-video w-full" />
                </Link>
                <div className="p-4">
                  {renaming === p.id ? (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void saveRename(p);
                      }}
                    >
                      <label className="sr-only" htmlFor={`rename-${p.id}`}>New name</label>
                      <input
                        id={`rename-${p.id}`}
                        autoFocus
                        value={newTitle}
                        onChange={(e) => setNewTitle(e.target.value)}
                        onBlur={() => void saveRename(p)}
                        onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
                        className="w-full rounded-lg border border-line bg-bg px-2 py-1 font-semibold"
                        maxLength={200}
                      />
                    </form>
                  ) : (
                    <Link href={`/project/${p.id}`} className="line-clamp-2 font-semibold hover:underline">
                      {p.title || "Untitled video"}
                    </Link>
                  )}
                  <p className="mt-1 text-sm text-muted">
                    {formatDate(p.created_at)} · {p.duration > 0 && `${formatDuration(p.duration)} · `}{p.status === "done" ? `${p.clip_count} clip${p.clip_count === 1 ? "" : "s"}` : statusWord(p.status)} · {formatBytes(p.size_bytes)}
                  </p>
                  <div className="mt-3 flex gap-2">
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Rename “${p.title || "Untitled video"}”`}
                      onClick={() => {
                        setRenaming(p.id);
                        setNewTitle(p.title);
                      }}
                    >
                      Rename
                    </Button>
                    <Button size="sm" variant="ghost" aria-label={`Delete “${p.title || "Untitled video"}”`} onClick={() => setDeleting(p)}>
                      Delete
                    </Button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <Dialog
        open={deleting !== null}
        title="Delete this video and its clips?"
        onClose={() => setDeleting(null)}
        actions={
          <>
            <Button onClick={() => setDeleting(null)}>Keep it</Button>
            <Button variant="danger" busy={busy} onClick={doDelete}>
              Delete
            </Button>
          </>
        }
      >
        <p>
          “{deleting?.title || "Untitled video"}” and all its clips will be removed from this computer. This frees{" "}
          {formatBytes(deleting?.size_bytes ?? 0)}. Clips you already downloaded elsewhere are not affected.
        </p>
      </Dialog>

      <Dialog
        open={confirmCleanup}
        title="Free up space?"
        onClose={() => setConfirmCleanup(false)}
        actions={
          <>
            <Button onClick={() => setConfirmCleanup(false)}>Cancel</Button>
            <Button variant="primary" busy={busy} onClick={cleanup}>
              Free up {formatBytes(storage?.freeable_bytes ?? 0)}
            </Button>
          </>
        }
      >
        <p>
          This deletes the original videos of finished projects. Your clips stay and still play and download. You won't be able to edit those
          clips again unless you make them from the video again.
        </p>
      </Dialog>
    </div>
  );
}
