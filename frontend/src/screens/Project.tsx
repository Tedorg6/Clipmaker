import { useEffect, useMemo, useRef, useState } from "react";
import { api, toFriendly, type ClipOut, type FriendlyError, type ProjectDetail } from "../api/client";
import ClipCard from "../components/ClipCard";
import { SpeakerBar, speakerLabel, speaksIn } from "../components/Speakers";
import ProgressStrip from "../components/ProgressStrip";
import { Check, Circle, Download, Film, Plus } from "lucide-react";
import ExportAllDialog from "../components/ExportAllDialog";
import RefindPanel from "../components/RefindPanel";
import { AnchorButton, Button, Panel, Dialog, EmptyState, ErrorPanel, LinkButton, Notice, ProgressBar, Segmented, Spinner, toast } from "../ui";
import { formatDuration, formatEta } from "../format";
import { useProject } from "../hooks/useProject";
import { navigate } from "../router";
import { onPhone } from "../phone/mode";
import { useIsDesktop } from "../desktop";
import { RightsSwitch } from "../components/Rights";

const STEPS = ["Getting the video", "Listening to it", "Finding the best moments", "Framing the shots", "Making your clips"];

function isWorking(p: ProjectDetail): boolean {
  return p.status === "queued" || p.status === "working";
}

export default function ProjectScreen({ id }: { id: number }) {
  const { project, error, gone, refresh } = useProject(id);
  const [actionError, setActionError] = useState<FriendlyError | null>(null);
  const notified = useRef(false);
  const desktop = useIsDesktop();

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
          // The desktop app shows its own notification (the back end sends it), so the page doesn't.
          if (s.notify_when_done && !desktop && "Notification" in window && Notification.permission === "granted") {
            new Notification("Your clips are ready", { body: project.title });
          }
        })
        .catch(() => undefined);
    }
    if (working) notified.current = false;
    return () => {
      document.title = "ClipMaker";
    };
  }, [project, desktop]);

  if (gone) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <EmptyState page title="This video isn't in your library anymore." action={<LinkButton href="/">Start a new one</LinkButton>} />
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
      else if (action === "resume_queued") await api.resumeQueued(project.id);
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
    <Results project={project} onAction={act} actionError={actionError} onChanged={() => void refresh()} />
  ) : (
    <Progress project={project} onAction={act} actionError={actionError} />
  );
}

function Progress({ project, onAction, actionError }: { project: ProjectDetail; onAction: (a: string) => void; actionError: FriendlyError | null }) {
  const [cancelling, setCancelling] = useState(false);
  const job = project.job;
  const working = isWorking(project);
  const current = job?.stage && STEPS.includes(job.stage) ? STEPS.indexOf(job.stage) : project.status === "queued" ? -1 : 0;
  const percent = Math.round((job?.progress ?? 0) * 100);

  const [pausing, setPausing] = useState(false);
  const pause = async () => {
    setPausing(true);
    try {
      await api.pauseQueued(project.id);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setPausing(false);
    }
  };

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
    <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6">
      <h1 className="font-display line-clamp-2 text-2xl font-semibold sm:text-3xl">{project.title || "Your video"}</h1>
      <p className="tabular mt-1 text-base text-muted">
        {project.channel && `${project.channel} · `}
        {project.duration ? formatDuration(project.duration) : project.source_type === "file" ? "Uploaded file" : ""}
      </p>

      {working && (
        <section aria-label="Progress" className="mt-8 rounded-lg bg-panel p-5 sm:p-6">
          <div aria-live="polite">
            <div className="flex items-baseline justify-between gap-4">
              <p className="text-xl font-semibold">{project.status === "queued" && current < 0 ? "Waiting for the video before this one" : job?.stage || "Starting"}</p>
              <p className="tabular text-xl font-semibold">{percent}%</p>
            </div>
            <div className="mt-5">
              <ProgressStrip project={project} />
            </div>
            <div className="mt-4">
              <ProgressBar value={job?.progress ?? 0} label="Overall progress" />
            </div>
            <p className="mt-3 text-base">
              {formatEta(job?.eta_seconds)}
              {job?.message && <span className="text-muted"> · {job.message}</span>}
            </p>
          </div>
          <ol className="mt-5 flex flex-wrap gap-x-5 gap-y-2 text-sm">
            {STEPS.map((step, i) => {
              const state = i < current ? "done" : i === current ? "now" : "later";
              return (
                <li key={step} className={`flex items-center gap-1.5 ${state === "later" ? "text-muted" : state === "now" ? "font-semibold text-paper" : "text-paper"}`}>
                  {state === "done" ? <Check aria-hidden size={16} className="text-ok" /> : state === "now" ? <Spinner small /> : <Circle aria-hidden size={10} className="mx-[3px]" />}
                  {step}
                  <span className="sr-only">{state === "done" ? " (done)" : state === "now" ? " (in progress)" : ""}</span>
                </li>
              );
            })}
          </ol>
          <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
            <p className="text-sm text-muted">You can leave this page. Come back any time from the Library.</p>
            <div className="flex gap-2">
              <Button onClick={pause} busy={pausing} disabled={cancelling}>
                Pause
              </Button>
              <Button onClick={cancel} busy={cancelling} disabled={pausing}>
                Cancel
              </Button>
            </div>
          </div>
        </section>
      )}

      {!working && project.status === "paused" && (
        <Panel className="mt-8">
          <p className="text-lg font-semibold">Paused.</p>
          <p className="mt-1 text-base text-muted">It keeps its place in the queue. Everything finished so far is kept, so resuming picks up where it stopped.</p>
          <div className="mt-4 flex flex-wrap gap-3">
            <Button variant="primary" onClick={() => onAction("resume_queued")}>
              Resume
            </Button>
            <LinkButton href="/">See the queue</LinkButton>
          </div>
        </Panel>
      )}
      {!working && project.status === "cancelled" && (
        <Panel className="mt-8">
          <p className="text-lg font-semibold">Stopped.</p>
          <p className="mt-1 text-base text-muted">You cancelled this. Everything finished so far is kept, so carrying on picks up where it stopped.</p>
          <div className="mt-4">
            <Button variant="primary" onClick={() => onAction("resume")}>
              Carry on
            </Button>
          </div>
        </Panel>
      )}
      {!working && project.error && project.status !== "cancelled" && (
        <div className="mt-8">
          <ErrorPanel error={project.error} onAction={onAction} />
        </div>
      )}
      {!working && !project.error && project.status === "done" && project.clips.length === 0 && (
        <div className="mt-8">
          <EmptyState title="No clips were made." action={<Button onClick={() => onAction("change_options")}>Try different options</Button>}>
            Nothing in this video passed the quality bar. Different options, or a different part of the video, may find something.
          </EmptyState>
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

function Results({ project, onAction, actionError, onChanged }: { project: ProjectDetail; onAction: (a: string) => void; actionError: FriendlyError | null; onChanged: () => void }) {
  const [sort, setSort] = useState<"best" | "time">("best");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [toDelete, setToDelete] = useState<number[] | null>(null);
  const phone = onPhone(); // nothing is deleted from a phone (brief section 5.6)
  const confirmDelete = toDelete !== null;
  const [busy, setBusy] = useState(false);
  const [exportAll, setExportAll] = useState(false);
  const working = isWorking(project);
  const job = project.job;

  // "Only clips where Alex speaks" (brief section 6.1).
  const [speaker, setSpeaker] = useState<number | null>(null);
  const voices = (project.speakers ?? []).length > 1 ? project.speakers ?? [] : [];
  const filtering = speaker !== null && voices.some((v) => v.id === speaker);
  const clips = useMemo(() => {
    const list = filtering ? project.clips.filter((c) => speaksIn(c, speaker!)) : [...project.clips];
    list.sort((a, b) => (sort === "best" ? a.rank - b.rank : a.start - b.start));
    return list;
  }, [project.clips, sort, filtering, speaker]);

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
      for (const id of toDelete ?? []) await api.deleteClip(id);
      setSelected((s) => new Set([...s].filter((id) => !(toDelete ?? []).includes(id))));
      setToDelete(null);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };

  const best = sort === "best" ? clips.find((c) => c.status === "done") : undefined;
  const rest = best ? clips.filter((c) => c !== best) : clips;
  const askDelete = (c: ClipOut) => setToDelete([c.id]);

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="grid grid-cols-1 gap-x-12 gap-y-8 lg:grid-cols-[minmax(0,1fr)_auto]">
        <div className="flex min-w-0 flex-col items-start gap-5">
        <div className="min-w-0">
          <h1 className="font-display line-clamp-2 text-2xl font-semibold sm:text-3xl">{project.title || "Your clips"}</h1>
          <p className="tabular mt-1 text-base text-muted">
            {done.length} clip{done.length === 1 ? "" : "s"} ready{working ? ", more on the way" : ""}
            {project.duration > 0 && ` · from a ${formatDuration(project.duration)} video`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {done.length > 0 && (
            <AnchorButton href={api.zipUrl(project.id)} variant="primary" icon={Download}>
              Download all
            </AnchorButton>
          )}
          {done.length > 1 && project.has_source && (
            <Button onClick={() => setExportAll(true)} icon={Film}>
              Export all
            </Button>
          )}
          <Button onClick={findMore} busy={busy && !confirmDelete} disabled={working || !project.has_source} icon={Plus}>
            Find more clips
          </Button>
          <ExportAllDialog open={exportAll} onClose={() => setExportAll(false)} projectId={project.id} count={done.length} />
        </div>
        {/* Below the buttons, so "Download all" stays right under the title (the desktop test clicks it there). */}
        {!phone && <RightsSwitch project={project} onChange={onChanged} />}
        </div>
        {project.has_transcript && (
          <div>
            <RefindPanel project={project} working={working} />
          </div>
        )}
      </div>

      {working && (
        <div className="mt-6 rounded-lg bg-panel p-4" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-base font-semibold">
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

      {(project.notices.length > 0 || (!working && project.error && project.error.code !== "cancelled") || (!working && project.status === "cancelled") || actionError) && (
        <div className="mt-6 space-y-3">
          {project.notices.map((n) => (
            <Notice key={n.text}>
              {n.text}
              {n.action !== "none" && n.action_label && (
                <>
                  {" "}
                  <button type="button" className="font-semibold underline underline-offset-4" onClick={() => onAction(n.action)}>
                    {n.action_label}
                  </button>
                </>
              )}
            </Notice>
          ))}
          {!working && project.error && project.error.code !== "cancelled" && <ErrorPanel error={project.error} onAction={onAction} />}
          {!working && project.status === "paused" && (
            <Notice>
              Paused. It keeps its place in the queue.{" "}
              <button type="button" className="font-semibold underline underline-offset-4" onClick={() => onAction("resume_queued")}>
                Resume
              </button>
            </Notice>
          )}
          {!working && project.status === "cancelled" && (
            <Notice>
              You stopped this before every clip was made.{" "}
              <button type="button" className="font-semibold underline underline-offset-4" onClick={() => onAction("resume")}>
                Finish the rest
              </button>
            </Notice>
          )}
          {actionError && <ErrorPanel error={actionError} />}
        </div>
      )}

      <SpeakerBar project={project} filter={filtering ? speaker : null} onFilter={setSpeaker} working={working} onRenamed={onChanged} />
      {filtering && clips.length === 0 && (
        <p className="mt-6 text-base text-muted">
          No clip has much of {speakerLabel(voices.find((v) => v.id === speaker)!)} talking.{" "}
          <button type="button" className="font-semibold text-paper underline underline-offset-4" onClick={() => setSpeaker(null)}>
            Show every clip
          </button>
        </p>
      )}

      {best && (
        <section aria-label="Best clip" className="mt-8 rounded-lg bg-panel p-4 sm:p-6">
          <ClipCard feature clip={best} speakers={voices} selected={selected.has(best.id)} onSelect={(on) => select(best, on)} onDelete={phone ? undefined : () => askDelete(best)} />
        </section>
      )}

      {rest.length > 0 && (
        <section aria-labelledby="all-clips" className="mt-10">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="all-clips" className="font-display text-xl font-semibold">
              {best ? "More clips" : "All clips"}
            </h2>
            <div className="flex flex-wrap items-center gap-3">
              {selected.size > 0 && (
                <div className="flex items-center gap-1 rounded-md bg-panel py-1 pl-3 pr-1">
                  <span className="tabular mr-1 text-sm font-semibold">{selected.size} selected</span>
                  <AnchorButton href={api.zipUrl(project.id, [...selected])} size="sm" variant="primary">
                    Download
                  </AnchorButton>
                  {!phone && (
                    <Button size="sm" variant="quiet" onClick={() => setToDelete([...selected])}>
                      Delete
                    </Button>
                  )}
                  <Button size="sm" variant="quiet" onClick={() => setSelected(new Set())}>
                    Clear
                  </Button>
                </div>
              )}
              <Segmented
                label="Sort clips"
                hideLabel
                value={sort}
                options={[
                  { value: "best", label: "Best first" },
                  { value: "time", label: "In video order" },
                ]}
                onChange={setSort}
              />
            </div>
          </div>
          <div className="mt-5 grid grid-cols-2 gap-x-4 gap-y-8 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {rest.map((c) => (
              <ClipCard key={c.id} clip={c} speakers={voices} selected={selected.has(c.id)} onSelect={(on) => select(c, on)} onDelete={phone ? undefined : () => askDelete(c)} />
            ))}
          </div>
        </section>
      )}

      <Dialog
        open={confirmDelete}
        title={toDelete?.length === 1 ? "Delete this clip?" : `Delete ${toDelete?.length ?? 0} clips?`}
        onClose={() => setToDelete(null)}
        actions={
          <>
            <Button onClick={() => setToDelete(null)}>{toDelete?.length === 1 ? "Keep it" : "Keep them"}</Button>
            <Button variant="danger" busy={busy} onClick={deleteSelected}>
              Delete
            </Button>
          </>
        }
      >
        <p>{toDelete?.length === 1 ? "The clip" : "The selected clips"} will be removed from this project. The original video stays, so you can find more clips later.</p>
      </Dialog>
    </div>
  );
}
