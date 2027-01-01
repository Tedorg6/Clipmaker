import { useEffect, useMemo, useState } from "react";
import { Search } from "lucide-react";
import { api, toFriendly, type FriendlyError, type ProjectSummary, type StorageOut } from "../api/client";
import { Button, Dialog, EmptyState, ErrorPanel, Input, LinkButton, Select, Skeleton, Thumb, toast } from "../ui";
import { formatBytes, formatDate, formatDuration } from "../format";
import { Link } from "../router";
import { onPhone } from "../phone/mode";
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
  const [sort, setSort] = useState<"newest" | "oldest" | "name" | "size">("newest");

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

  const sorted = useMemo(() => {
    if (!projects) return null;
    const list = [...projects];
    if (sort === "oldest") list.sort((a, b) => a.created_at - b.created_at);
    else if (sort === "name") list.sort((a, b) => (a.title || "").localeCompare(b.title || "", undefined, { sensitivity: "base" }));
    else if (sort === "size") list.sort((a, b) => b.size_bytes - a.size_bytes);
    else list.sort((a, b) => b.created_at - a.created_at);
    return list;
  }, [projects, sort]);

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="font-display text-3xl font-semibold">Library</h1>
        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
          <label className="relative min-w-0 flex-1 sm:w-72 sm:flex-none">
            <span className="sr-only">Search your videos</span>
            <Search aria-hidden size={18} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
            <Input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search your videos" className="pl-9" />
          </label>
          <div className="w-40 shrink-0 sm:w-44">
            <Select aria-label="Sort videos" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
              <option value="name">By name</option>
              <option value="size">Biggest first</option>
            </Select>
          </div>
        </div>
      </div>

      {error && (
        <div className="mt-6">
          <ErrorPanel error={error} onAction={load} />
        </div>
      )}

      <div className="mt-8">
        {sorted === null && !error ? (
          <ul aria-label="Loading" className="divide-y divide-line">
            {[0, 1, 2].map((i) => (
              <li key={i} className="flex gap-4 py-4">
                <Skeleton className="aspect-video w-40 shrink-0 rounded-md sm:w-48" />
                <div className="flex-1 space-y-2 pt-1">
                  <Skeleton className="h-5 w-1/2" />
                  <Skeleton className="h-4 w-1/3" />
                </div>
              </li>
            ))}
          </ul>
        ) : sorted && sorted.length === 0 ? (
          query ? (
            <EmptyState title="Nothing matches that search.">Try a different word, or clear the search to see every video.</EmptyState>
          ) : (
            <EmptyState title="No videos yet" action={<LinkButton href="/">Make your first clips</LinkButton>}>
              Every video you turn into clips is saved here, so you can come back to it.
            </EmptyState>
          )
        ) : (
          <ul className="divide-y divide-line border-y border-line">
            {sorted?.map((p) => {
              const name = p.title || "Untitled video";
              return (
                <li key={p.id} className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-3 py-4 sm:grid-cols-[12rem_1fr] lg:grid-cols-[12rem_minmax(0,1fr)_auto] lg:items-center">
                  <Link href={`/project/${p.id}`} tabIndex={-1} aria-hidden="true" className="block">
                    <Thumb src={p.thumbnail_url} alt="" className="aspect-video w-full rounded-md" />
                  </Link>
                  <div className="min-w-0">
                    {renaming === p.id ? (
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          void saveRename(p);
                        }}
                      >
                        <label className="sr-only" htmlFor={`rename-${p.id}`}>
                          New name
                        </label>
                        <Input
                          id={`rename-${p.id}`}
                          autoFocus
                          value={newTitle}
                          onChange={(e) => setNewTitle(e.target.value)}
                          onBlur={() => void saveRename(p)}
                          onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
                          className="font-semibold"
                          maxLength={200}
                        />
                      </form>
                    ) : (
                      <Link href={`/project/${p.id}`} className="line-clamp-2 text-base font-semibold hover:underline">
                        {name}
                      </Link>
                    )}
                    <p className="tabular mt-1 text-sm text-muted">
                      {[
                        formatDate(p.created_at),
                        p.duration > 0 ? formatDuration(p.duration) : "",
                        p.status === "done" ? `${p.clip_count} clip${p.clip_count === 1 ? "" : "s"}` : statusWord(p.status),
                        formatBytes(p.size_bytes),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    <div className="mt-2 flex gap-1">
                      <Button
                        size="sm"
                        variant="quiet"
                        className="-ml-3"
                        aria-label={`Rename “${name}”`}
                        onClick={() => {
                          setRenaming(p.id);
                          setNewTitle(p.title);
                        }}
                      >
                        Rename
                      </Button>
                      {!onPhone() && (
                        <Button size="sm" variant="quiet" aria-label={`Delete “${name}”`} onClick={() => setDeleting(p)}>
                          Delete
                        </Button>
                      )}
                    </div>
                  </div>
                  {p.clip_posters.length > 0 && (
                    <Link
                      href={`/project/${p.id}`}
                      tabIndex={-1}
                      aria-hidden="true"
                      className="col-span-2 flex gap-1.5 overflow-hidden rounded-md lg:col-span-1 lg:justify-end"
                    >
                      {p.clip_posters.slice(0, 6).map((src) => (
                        <img key={src} src={src} alt="" loading="lazy" className="h-20 w-auto shrink-0 rounded-sm bg-black object-cover sm:h-24 lg:h-28" />
                      ))}
                    </Link>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {storage && (
        <section aria-labelledby="disk-title" className="mt-12 flex flex-wrap items-start justify-between gap-4 rounded-lg bg-panel p-5">
          <div>
            <h2 id="disk-title" className="text-base font-semibold">
              ClipMaker uses {formatBytes(storage.total_bytes)} of disk space
            </h2>
            <p className="mt-1 text-sm text-muted">
              Original videos {formatBytes(storage.originals_bytes)} · Clips {formatBytes(storage.clips_bytes)} · Files for editing{" "}
              {formatBytes(storage.working_bytes)} · Listening model {formatBytes(storage.models_bytes)}. {formatBytes(storage.free_bytes)} free on this disk.
            </p>
          </div>
          <Button onClick={() => setConfirmCleanup(true)} disabled={storage.freeable_bytes === 0}>
            Free up space
          </Button>
        </section>
      )}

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
