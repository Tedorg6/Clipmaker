import { useEffect, useMemo, useRef, useState } from "react";
import { api, toFriendly, type ClipOut, type FriendlyError, type ProjectDetail } from "../api/client";
import ClipCard from "../components/ClipCard";
import { Button, Card, Dialog, EmptyState, ErrorPanel, Notice, ProgressBar, Spinner, Thumb, toast } from "../components/ui";
import { formatDuration, formatEta } from "../format";
import { useProject } from "../hooks/useProject";
import { Link, navigate } from "../router";

const STEPS = ["Getting the video", "Listening to it", "Finding the best moments", "Framing the shots", "Making your clips"];

function isWorking(p: ProjectDetail): boolean {
  return p.status === "queued" || p.status === "working";
}

export default function ProjectScreen({ id }: { id: number }) {
  const { project, error, gone, refresh } = useProject(id);
  const [actionError, setActionError] = useState<FriendlyError | null>(null);
  const notified = useRef(false);

  // Progress in the browser tab title, and an optional notification when finished.
  useEffect(() => {
    if (!project) return;
    const working = isWorking(project);
    document.title = working && project.job ? `${Math.round(project.job.progress * 100)}% · ClipMaker` : project.title ? `${project.title} · ClipMaker` : "ClipMaker";
    if (project.status === "done" && !notified.current && document.hidden) {
      notified.current = true;
      api
        .settings()
        .then((s) => {
          if (s.notify_when_done && "Notification" in window && Notification.permission === "granted") {
            new Notification("Your clips are ready", { body: project.title });
          }
        })
        .catch(() => undefined);
    }
    if (working) notified.current = false;
    return () => {
      document.title = "ClipMaker";
    };
  }, [project]);

  if (gone) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState page title="This video isn't in your library anymore." action={<Link href="/" className="rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink">Start a new one</Link>} />
      </div>
    );
  }
  if (!project) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-16">
        {error ? <ErrorPanel error={error} onAction={() => void refresh()} /> : <Spinner label="Loading" />}
      </div>
    );
  }

  const doneClips = project.clips.filter((c) => c.status === "done");
  const showResults = doneClips.length > 0 || (project.status === "done" && project.clips.length > 0);

  const act = async (action: string) => {
    setActionError(null);
    try {
      if (action === "resume" || action === "retry") await api.resume(project.id);
      else if (action === "update_downloader") {
        toast("Updating the downloader…");
        const r = await api.updateDownloader();
        toast(r.message);
        if (r.ok) await api.resume(project.id);
      } else if (action === "upload" || action === "back" || action === "focus_input" || action === "change_options") navigate("/");
      else if (action === "settings") navigate("/settings");
      else if (action === "free_space") navigate("/library");
      else if (action === "health") navigate("/settings/check");
      else if (action === "setup") window.location.href = "/";
      await refresh();
    } catch (e) {
      setActionError(toFriendly(e));
    }
  };

  return showResults ? (
    <Results project={project} onAction={act} actionError={actionError} />
  ) : (
    <Progress project={project} onAction={act} actionError={actionError} />
  );
}

function Progress({ project, onAction, actionError }: { project: ProjectDetail; onAction: (a: string) => void; actionError: FriendlyError | null }) {
  const [cancelling, setCancelling] = useState(false);
  const job = project.job;
  const working = isWorking(project);
  const current = job?.stage && STEPS.includes(job.stage) ? STEPS.indexOf(job.stage) : project.status === "queued" ? -1 : 0;

  const cancel = async () => {
    setCancelling(true);
    try {
      await api.cancel(project.id);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <div className="flex gap-4">
        <Thumb src={project.thumbnail_url} alt="" className="h-20 w-36 shrink-0 rounded-2xl" />
        <div className="min-w-0">
          <h1 className="line-clamp-2 text-2xl font-bold tracking-tight">{project.title || "Your video"}</h1>
          <p className="mt-1 text-muted">
            {project.channel && `${project.channel} · `}
            {project.duration ? formatDuration(project.duration) : project.source_type === "file" ? "Uploaded file" : ""}
          </p>
        </div>
      </div>

      {working && (
        <Card className="mt-8">
          <div aria-live="polite">
            <div className="flex items-baseline justify-between gap-4">
              <p className="text-lg font-semibold">{project.status === "queued" && current < 0 ? "Waiting for the video before this one" : job?.stage || "Starting"}</p>
              <p className="text-muted">{Math.round((job?.progress ?? 0) * 100)}%</p>
            </div>
            <div className="mt-4">
              <ProgressBar value={job?.progress ?? 0} label="Overall progress" />
            </div>
            <p className="mt-3 text-muted">{formatEta(job?.eta_seconds)}</p>
            {job?.message && <p className="mt-1 text-sm text-muted">{job.message}</p>}
          </div>
          <ol className="mt-6 space-y-3">
            {STEPS.map((step, i) => {
              const state = i < current ? "done" : i === current ? "now" : "later";
              return (
                <li key={step} className="flex items-center gap-3">
                  <span
                    aria-hidden
                    className={`flex h-7 w-7 items-center justify-center rounded-full text-sm ${
                      state === "done" ? "bg-ok/15 text-ok" : state === "now" ? "bg-accent text-accent-ink" : "bg-surface-2 text-muted"
                    }`}
                  >
                    {state === "done" ? "✓" : state === "now" ? <Spinner small /> : i + 1}
                  </span>
                  <span className={state === "later" ? "text-muted" : "font-medium"}>
                    {step}
                    <span className="sr-only">{state === "done" ? " (done)" : state === "now" ? " (in progress)" : ""}</span>
                  </span>
                </li>
              );
            })}
          </ol>
          <div className="mt-6 flex justify-between gap-3 border-t border-line pt-5">
            <p className="text-sm text-muted">You can leave this page. Come back any time from the Library.</p>
            <Button onClick={cancel} busy={cancelling}>
              Cancel
            </Button>
          </div>
        </Card>
      )}

      {!working && project.status === "cancelled" && (
        <Card className="mt-8">
          <p className="text-lg font-semibold">Stopped.</p>
          <p className="mt-1 text-muted">You cancelled this. Everything finished so far is kept, so carrying on picks up where it stopped.</p>
          <div className="mt-4">
            <Button variant="primary" onClick={() => onAction("resume")}>
              Carry on
            </Button>
          </div>
        </Card>
      )}
      {!working && project.error && project.status !== "cancelled" && (
        <div className="mt-8">
          <ErrorPanel error={project.error} onAction={onAction} />
        </div>
      )}
      {!working && !project.error && project.status === "done" && project.clips.length === 0 && (
        <div className="mt-8">
          <EmptyState title="No clips were made." action={<Button onClick={() => onAction("change_options")}>Try different options</Button>} />
        </div>
      )}
      {actionError && (
        <div className="mt-4">
          <ErrorPanel error={actionError} />
        </div>
      )}
    </div>
  );
}

function Results({ project, onAction, actionError }: { project: ProjectDetail; onAction: (a: string) => void; actionError: FriendlyError | null }) {
  const [sort, setSort] = useState<"best" | "time">("best");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const working = isWorking(project);
  const job = project.job;

  const clips = useMemo(() => {
    const list = [...project.clips];
    list.sort((a, b) => (sort === "best" ? a.rank - b.rank : a.start - b.start));
    return list;
  }, [project.clips, sort]);

  const done = project.clips.filter((c) => c.status === "done");
  const select = (c: ClipOut, on: boolean) =>
    setSelected((s) => {
      const next = new Set(s);
      if (on) next.add(c.id);
      else next.delete(c.id);
      return next;
    });

  const findMore = async () => {
    setBusy(true);
    try {
      await api.more(project.id, 5);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };

  const deleteSelected = async () => {
    setBusy(true);
    try {
      for (const id of selected) await api.deleteClip(id);
      setSelected(new Set());
      setConfirmDelete(false);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm text-muted">
            <Link href="/library" className="underline underline-offset-4">
              Library
            </Link>
          </p>
          <h1 className="mt-1 line-clamp-2 text-3xl font-bold tracking-tight">{project.title || "Your clips"}</h1>
          <p className="mt-1 text-muted">
            {done.length} clip{done.length === 1 ? "" : "s"} ready{working ? ", more on the way" : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {done.length > 0 && (
            <a href={api.zipUrl(project.id)} className="inline-flex items-center rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink hover:bg-accent-strong">
              Download all
            </a>
          )}
          <Button onClick={findMore} busy={busy && !confirmDelete} disabled={working || !project.has_source}>
            Find more clips
          </Button>
        </div>
      </div>

      {working && (
        <div className="mt-6 rounded-2xl border border-line bg-surface p-4" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="font-medium">
              {job?.stage || "Working"} {job?.message && <span className="font-normal text-muted">· {job.message}</span>}
            </p>
            <div className="flex items-center gap-3">
              <span className="text-sm text-muted">{formatEta(job?.eta_seconds)}</span>
              <Button size="sm" onClick={() => api.cancel(project.id).catch((e) => toast(toFriendly(e).title))}>
                Cancel
              </Button>
            </div>
          </div>
          <div className="mt-3">
            <ProgressBar value={job?.progress ?? 0} label="Overall progress" />
          </div>
        </div>
      )}

      <div className="mt-6 space-y-3">
        {project.notices.map((n) => (
          <Notice key={n.text}>
            {n.text}
            {n.action !== "none" && n.action_label && (
              <>
                {" "}
                <button type="button" className="font-semibold underline" onClick={() => onAction(n.action)}>
                  {n.action_label}
                </button>
              </>
            )}
          </Notice>
        ))}
        {!working && project.error && project.error.code !== "cancelled" && <ErrorPanel error={project.error} onAction={onAction} />}
        {!working && project.status === "cancelled" && (
          <Notice>
            You stopped this before every clip was made.{" "}
            <button type="button" className="font-semibold underline" onClick={() => onAction("resume")}>
              Finish the rest
            </button>
          </Notice>
        )}
        {actionError && <ErrorPanel error={actionError} />}
      </div>

      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <div role="radiogroup" aria-label="Sort clips" className="flex gap-2">
          {(
            [
              ["best", "Best first"],
              ["time", "In video order"],
            ] as const
          ).map(([v, label]) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={sort === v}
              onClick={() => setSort(v)}
              className={`rounded-xl px-3 py-1.5 text-sm ${sort === v ? "bg-surface-2 font-semibold" : "text-muted hover:text-ink"}`}
            >
              {label}
            </button>
          ))}
        </div>
        {selected.size > 0 && (
          <div className="flex items-center gap-2 rounded-2xl border border-line bg-surface px-3 py-2">
            <span className="text-sm font-medium">{selected.size} selected</span>
            <a href={api.zipUrl(project.id, [...selected])} className="rounded-lg bg-accent px-3 py-1.5 text-sm font-semibold text-accent-ink">
              Download
            </a>
            <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(true)}>
              Delete
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
              Clear
            </Button>
          </div>
        )}
      </div>

      <div className="mt-5 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {clips.map((c) => (
          <ClipCard key={c.id} clip={c} selected={selected.has(c.id)} onSelect={(on) => select(c, on)} />
        ))}
      </div>

      <Dialog
        open={confirmDelete}
        title={`Delete ${selected.size} clip${selected.size === 1 ? "" : "s"}?`}
        onClose={() => setConfirmDelete(false)}
        actions={
          <>
            <Button onClick={() => setConfirmDelete(false)}>Keep them</Button>
            <Button variant="danger" busy={busy} onClick={deleteSelected}>
              Delete
            </Button>
          </>
        }
      >
        <p>The selected clips will be removed from this project. The original video stays, so you can find more clips later.</p>
      </Dialog>
    </div>
  );
}
