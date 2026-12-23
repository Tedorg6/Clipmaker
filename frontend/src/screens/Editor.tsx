// The clip editor: a phone-shaped preview on the left; Trim, Captions and Framing on the right.
// Everything is previewed in the browser; the clip is rendered again only when "Save clip" is pressed.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { api, toFriendly, type CaptionLayout, type ClipOut, type CropPlan, type FriendlyError, type ProjectDetail, type WindowWord } from "../api/client";
import { Button, EmptyState, ErrorPanel, Notice, ProgressBar, Spinner, toast } from "../components/ui";
import CaptionsTab from "../editor/CaptionsTab";
import { VideoClock } from "../editor/clock";
import { draftFromClip, draftFromSaved, sameDraft, toEdit, type Draft } from "../editor/draft";
import FramingTab from "../editor/FramingTab";
import { centerPlan, clamp, formatClock, manualPlan, SHAPE_SIZES } from "../editor/geometry";
import { useHistory } from "../editor/history";
import PhonePreview from "../editor/PhonePreview";
import type { StripInfo, Wave } from "../editor/Timeline";
import TrimTab from "../editor/TrimTab";
import { useProject } from "../hooks/useProject";
import { Link } from "../router";

const TABS = ["Trim", "Captions", "Framing"] as const;
type Tab = (typeof TABS)[number];
const FRAME = 1 / 30;

function viewFor(start: number, end: number, duration: number): [number, number] {
  const pad = clamp((end - start) * 0.3, 8, 30);
  return [Math.max(0, start - pad), Math.min(duration || end + pad, end + pad)];
}

function isTyping(el: EventTarget | null): boolean {
  const t = el as HTMLElement | null;
  if (!t) return false;
  return t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);
}

export default function Editor({ id }: { id: number }) {
  const [clip, setClip] = useState<ClipOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [gone, setGone] = useState(false);

  const load = useCallback(() => {
    setError(null);
    api
      .clip(id)
      .then(setClip)
      .catch((e) => {
        if ((e as { status?: number }).status === 404) setGone(true);
        else setError(toFriendly(e));
      });
  }, [id]);
  useEffect(load, [load]);

  if (gone) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState page title="This clip doesn't exist anymore." action={<Link href="/library" className="rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink">Go to the library</Link>}>
          It may have been deleted.
        </EmptyState>
      </div>
    );
  }
  if (!clip) {
    return <div className="mx-auto max-w-3xl px-4 py-16">{error ? <ErrorPanel error={error} onAction={load} /> : <Spinner label="Opening the editor" />}</div>;
  }
  return <EditorLoaded key={clip.id} initialClip={clip} />;
}

function EditorLoaded({ initialClip }: { initialClip: ClipOut }) {
  const { project, gone } = useProject(initialClip.project_id);
  if (gone) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState page title="This video isn't in your library anymore." action={<Link href="/" className="rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink">Start a new one</Link>} />
      </div>
    );
  }
  if (!project) return <div className="mx-auto max-w-3xl px-4 py-16"><Spinner label="Opening the editor" /></div>;
  if (!project.preview_url || !project.media) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          page
          title="The preview of this video is missing."
          action={<Link href={`/project/${project.id}`} className="rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink">Back to the clips</Link>}
        >
          The editor needs it to show the clip. Opening the video again from the library makes it again.
        </EmptyState>
      </div>
    );
  }
  return <EditorBody initialClip={initialClip} project={project} />;
}

/** The clip title, editable in place. It wraps onto more lines instead of cutting long titles off. */
function TitleField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);
  return (
    <textarea
      ref={ref}
      id="clip-title"
      rows={1}
      value={value}
      maxLength={120}
      onChange={(e) => onChange(e.target.value.replace(/\s*\n\s*/g, " "))}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          e.currentTarget.blur();
        }
      }}
      className="w-full min-w-0 resize-none overflow-hidden rounded-xl border border-transparent bg-transparent px-2 py-1 text-2xl leading-tight font-semibold hover:border-line focus:border-line sm:w-auto sm:flex-1"
    />
  );
}

function EditorBody({ initialClip, project }: { initialClip: ClipOut; project: ProjectDetail }) {
  const media = project.media!;
  const duration = media.duration;
  const hasSpeech = project.has_transcript && !project.no_speech;
  const liveClip = project.clips.find((c) => c.id === initialClip.id) ?? null;

  // --- the settings being edited -----------------------------------------------------------------
  const restored = useMemo(() => draftFromSaved(initialClip.draft), [initialClip]);
  const history = useHistory<Draft>(restored ?? draftFromClip(initialClip));
  const draft = history.value;
  const setDraft = history.set;
  const [saved, setSaved] = useState<Draft>(() => draftFromClip(initialClip));
  const [showRestored, setShowRestored] = useState(!!restored && !sameDraft(restored, draftFromClip(initialClip)));
  const dirty = !sameDraft(draft, saved);
  const [outW, outH] = SHAPE_SIZES[draft.shape] ?? SHAPE_SIZES["9:16"];

  // --- the preview video and its clock -------------------------------------------------------------
  const clock = useMemo(() => new VideoClock(), []);
  const [video, setVideo] = useState<HTMLVideoElement | null>(null);
  const [videoReady, setVideoReady] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [now, setNow] = useState(draft.start);
  useEffect(() => {
    clock.attach(video);
    return () => clock.detach();
  }, [clock, video]);
  useEffect(() => {
    let last = 0;
    return clock.subscribe((t, isPlaying) => {
      setPlaying(isPlaying);
      const stamp = performance.now();
      if (!isPlaying || stamp - last > 100) {
        last = stamp;
        setNow(t);
      }
    });
  }, [clock]);
  useEffect(() => {
    if (video && videoReady && video.currentTime === 0 && draft.start > 0) video.currentTime = draft.start;
    // only when the video first becomes ready (not on every trim)
  }, [video, videoReady]);

  const seek = useCallback(
    (t: number) => {
      if (!video) return;
      clock.stopAt = null;
      video.pause();
      video.currentTime = clamp(t, 0, duration);
    },
    [video, clock, duration],
  );

  const togglePlay = useCallback(() => {
    if (!video) return;
    if (!video.paused) {
      video.pause();
      return;
    }
    const t = video.currentTime;
    const { start, end } = draft;
    if (Math.abs(t - end) < 0.1 || t > view[1] - 0.1) {
      video.currentTime = start;
      clock.stopAt = end;
    } else if (t < end) {
      clock.stopAt = end;
    } else {
      clock.stopAt = view[1];
    }
    void video.play().catch(() => undefined);
  }, [video, clock, draft]);

  // --- what the timeline shows ---------------------------------------------------------------------
  const [view, setView] = useState<[number, number]>(() => viewFor(draft.start, draft.end, duration));
  useEffect(() => {
    const timer = setTimeout(() => {
      setView((v) => {
        const span = v[1] - v[0];
        const margin = Math.min(4, span * 0.08);
        const tooTight = draft.start < v[0] + margin && v[0] > 0;
        const tooTightEnd = draft.end > v[1] - margin && v[1] < duration;
        const tooLoose = span > (draft.end - draft.start) * 3 + 40;
        return tooTight || tooTightEnd || tooLoose || draft.start < v[0] || draft.end > v[1] ? viewFor(draft.start, draft.end, duration) : v;
      });
    }, 600);
    return () => clearTimeout(timer);
  }, [draft.start, draft.end, duration]);

  // --- words, waveform, thumbnails ------------------------------------------------------------------
  const [words, setWords] = useState<{ from: number; to: number; words: WindowWord[]; starts: number[] } | null>(null);
  useEffect(() => {
    if (!hasSpeech) {
      setWords({ from: 0, to: duration, words: [], starts: [] });
      return;
    }
    if (words && words.from <= view[0] && words.to >= view[1]) return;
    const from = Math.max(0, view[0] - 60);
    const to = Math.min(duration, view[1] + 60);
    let alive = true;
    api
      .words(project.id, from, to)
      .then((w) => alive && setWords({ from, to, words: w.words, starts: w.sentence_starts }))
      .catch(() => alive && setWords({ from, to, words: [], starts: [] }));
    return () => {
      alive = false;
    };
  }, [view, hasSpeech, project.id, duration]);

  const [wave, setWave] = useState<Wave | null>(null);
  const [strip, setStrip] = useState<StripInfo | null>(null);
  useEffect(() => {
    if (project.waveform_url)
      fetch(project.waveform_url)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => d && setWave({ step: d.step, peaks: d.peaks }))
        .catch(() => undefined);
    if (project.strip_url)
      fetch(project.strip_url)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => d && setStrip(d))
        .catch(() => undefined);
  }, [project.waveform_url, project.strip_url]);
  const stripBase = project.strip_url ? project.strip_url.replace(/strip\.json(\?.*)?$/, "") : "";

  // --- captions layout (same as the render's) -------------------------------------------------------
  const [layout, setLayout] = useState<{ layout: CaptionLayout; start: number } | null>(null);
  useEffect(() => {
    if (!hasSpeech) return;
    let alive = true;
    const timer = setTimeout(() => {
      api
        .captionLayout(initialClip.id, { start: draft.start, end: draft.end, shape: draft.shape, caption_style: draft.caption_style, caption_words: draft.caption_words })
        .then((l) => alive && setLayout({ layout: l, start: draft.start }))
        .catch(() => undefined);
    }, 120);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [hasSpeech, initialClip.id, draft.start, draft.end, draft.shape, draft.caption_style, draft.caption_words]);

  // --- framing --------------------------------------------------------------------------------------
  type Planned = { plan: CropPlan; shape: string; mode: string; start: number; end: number };
  const [served, setServed] = useState<Planned | null>(() =>
    initialClip.crop_path ? { plan: initialClip.crop_path, shape: initialClip.shape, mode: initialClip.framing_mode, start: initialClip.start, end: initialClip.end } : null,
  );
  const [planBusy, setPlanBusy] = useState(false);
  const [planFailed, setPlanFailed] = useState(false);
  const mode = draft.framing_mode;
  const needsServer = mode === "auto" || mode === "face" || mode === "split";
  useEffect(() => {
    if (!needsServer) return;
    if (served && served.shape === draft.shape && served.mode === mode && Math.abs(served.start - draft.start) < 0.01 && Math.abs(served.end - draft.end) < 0.01) return;
    let alive = true;
    const timer = setTimeout(() => {
      setPlanBusy(true);
      api
        .framingPreview(initialClip.id, { start: draft.start, end: draft.end, shape: draft.shape, framing_mode: mode })
        .then((plan) => {
          if (!alive) return;
          setServed({ plan, shape: draft.shape, mode, start: draft.start, end: draft.end });
          setPlanFailed(false);
        })
        .catch(() => alive && setPlanFailed(true))
        .finally(() => alive && setPlanBusy(false));
    }, 450);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [needsServer, mode, draft.shape, draft.start, draft.end, initialClip.id]);

  const plan: CropPlan = useMemo(() => {
    const w = media.width;
    const h = media.height;
    if (mode === "manual" && draft.manual_crop) return manualPlan(w, h, outW, outH, draft.manual_crop.x, draft.manual_crop.y, draft.start, draft.end);
    if (mode === "fit") return { ...centerPlan(w, h, outW, outH, draft.start, draft.end), segments: [{ start: 0, end: draft.end - draft.start, layout: "fit", keys: [], keys_b: [] }] };
    if (needsServer && served && served.shape === draft.shape && served.mode === mode) return served.plan;
    return centerPlan(w, h, outW, outH, draft.start, draft.end);
  }, [mode, draft.manual_crop, draft.start, draft.end, draft.shape, needsServer, served, media.width, media.height, outW, outH]);

  // Redraw a paused preview when anything changes.
  useEffect(() => {
    const raf = requestAnimationFrame(() => clock.poke());
    return () => cancelAnimationFrame(raf);
  }, [clock, plan, layout, draft]);

  // --- drafts are kept on the computer as you go ---------------------------------------------------
  const [draftState, setDraftState] = useState<"" | "keeping" | "kept" | "failed">("");
  const first = useRef(true);
  const pending = useRef<Draft | null>(null);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    pending.current = draft;
    setDraftState("");
    const timer = setTimeout(() => {
      pending.current = null;
      setDraftState("keeping");
      const body = sameDraft(draft, saved) ? { clear_draft: true } : { draft: draft as unknown as Record<string, unknown> };
      api
        .editClip(initialClip.id, body)
        .then(() => setDraftState("kept"))
        .catch(() => setDraftState("failed"));
    }, 900);
    return () => clearTimeout(timer);
  }, [draft, saved, initialClip.id]);
  useEffect(() => {
    // Leaving the page (or closing the tab) right after a change still keeps it.
    const flush = () => {
      if (!pending.current) return;
      const body = JSON.stringify({ draft: pending.current });
      pending.current = null;
      void fetch(`/api/clips/${initialClip.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(() => undefined);
    };
    window.addEventListener("pagehide", flush);
    return () => {
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, [initialClip.id]);

  // --- save (render this clip again) ------------------------------------------------------------------
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<FriendlyError | null>(null);
  const [justSaved, setJustSaved] = useState(false);
  const waitingFor = useRef<number | null>(null);
  const save = async () => {
    setSaveError(null);
    setSaving(true);
    try {
      const edit = { ...toEdit(draft), clear_draft: true };
      await api.editClip(initialClip.id, edit);
      pending.current = null;
      const after = await api.renderClip(initialClip.id);
      waitingFor.current = after.version;
      setSaved(draft);
      setJustSaved(false);
    } catch (e) {
      setSaveError(toFriendly(e));
    } finally {
      setSaving(false);
    }
  };
  const rendering = !!liveClip && (liveClip.status === "pending" || liveClip.status === "rendering");
  useEffect(() => {
    if (!liveClip || waitingFor.current === null) return;
    if (liveClip.status === "done" && liveClip.version > waitingFor.current) {
      waitingFor.current = null;
      setJustSaved(true);
      toast("Clip saved.");
    } else if (liveClip.status === "failed") {
      waitingFor.current = null;
    }
  }, [liveClip]);
  const job = project.job && project.job.clip_id === initialClip.id && project.job.status === "running" ? project.job : null;

  const resetToOriginal = async () => {
    try {
      const o = await api.originalClip(initialClip.id);
      setDraft((d) => ({
        ...d,
        start: o.start ?? d.start,
        end: o.end ?? d.end,
        shape: o.shape ?? d.shape,
        framing_mode: o.framing_mode ?? "auto",
        manual_crop: null,
        caption_style: o.caption_style ?? d.caption_style,
        caption_words: {},
      }));
      seek(o.start ?? draft.start);
      toast("Back to how it was first picked. Press Undo to go back.");
    } catch (e) {
      setSaveError(toFriendly(e));
    }
  };

  // --- keyboard ---------------------------------------------------------------------------------------
  const [tab, setTab] = useState<Tab>("Trim");
  const [hint, setHint] = useState<string | null>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === "z" || e.key === "Z" || e.key === "y")) {
        if (isTyping(e.target)) return;
        e.preventDefault();
        if (e.key === "y" || e.shiftKey) history.redo();
        else history.undo();
        return;
      }
      if (mod || e.altKey || isTyping(e.target)) return;
      const target = e.target as HTMLElement | null;
      const role = target?.getAttribute?.("role") ?? "";
      if (e.key === " ") {
        if (target && (target.tagName === "BUTTON" || target.tagName === "A" || ["radio", "tab", "checkbox", "switch"].includes(role))) return;
        e.preventDefault();
        togglePlay();
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        if (["slider", "radio", "tab", "group"].includes(role)) return;
        e.preventDefault();
        if (video) {
          video.pause();
          seek(video.currentTime + (e.key === "ArrowLeft" ? -FRAME : FRAME) * (e.shiftKey ? 30 : 1));
        }
      } else if (e.key === "i" || e.key === "I" || e.key === "o" || e.key === "O") {
        if (!video) return;
        e.preventDefault();
        const t = video.currentTime;
        const isStart = e.key === "i" || e.key === "I";
        const length = isStart ? draft.end - t : t - draft.start;
        if (length < 3) {
          setHint(isStart ? "The start has to be at least 3 seconds before the end." : "The end has to be at least 3 seconds after the start.");
          return;
        }
        if (length > 180) {
          setHint("A clip can be at most 3 minutes long.");
          return;
        }
        setHint(null);
        setDraft((d) => (isStart ? { ...d, start: Math.round(t * 1000) / 1000 } : { ...d, end: Math.round(t * 1000) / 1000 }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [history, togglePlay, seek, video, draft.start, draft.end, setDraft]);

  // A mouse click shouldn't leave a button focused, so Space keeps meaning play and pause.
  const dropMouseFocus = (e: React.MouseEvent) => {
    if (e.detail === 0) return;
    const b = (e.target as HTMLElement).closest("button");
    if (b && b.getAttribute("role") !== "radio") requestAnimationFrame(() => b.blur());
  };

  const tabKeys = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const i = TABS.indexOf(tab);
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const next = TABS[(i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length];
      setTab(next);
      document.getElementById(`tab-${next}`)?.focus();
    }
  };

  const clipWords = (words?.words ?? []).filter((w) => (w.start + w.end) / 2 >= draft.start && (w.start + w.end) / 2 <= draft.end);
  const nowInClip = clamp(now - draft.start, 0, draft.end - draft.start);
  // On a desktop the preview sits beside the tabs; on a phone it sits above them, so keep it to about half the screen.
  const maxPreview = window.innerWidth >= 1024 ? Math.max(320, Math.min(window.innerHeight - 220, 720)) : Math.max(260, window.innerHeight * 0.55);

  return (
    <div className="mx-auto max-w-7xl px-4 pb-24 pt-6" onClickCapture={dropMouseFocus}>
      <video
        ref={setVideo}
        src={project.preview_url!}
        preload="auto"
        playsInline
        aria-hidden
        tabIndex={-1}
        className="pointer-events-none fixed left-0 top-0 h-px w-px opacity-0"
        onLoadedData={() => setVideoReady(true)}
        onError={() => setVideoFailed(true)}
      />

      <div className="flex flex-col gap-1 sm:flex-row sm:items-start sm:gap-3">
        <Link href={`/project/${project.id}`} className="self-start rounded-lg px-2 py-1 text-muted hover:bg-surface-2 hover:text-ink sm:mt-1.5">
          ← All clips
        </Link>
        <h1 className="sr-only">Edit clip</h1>
        <label htmlFor="clip-title" className="sr-only">
          Clip title
        </label>
        <TitleField value={draft.title} onChange={(title) => setDraft((d) => ({ ...d, title }), "title")} />
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={history.undo} disabled={!history.canUndo} aria-keyshortcuts="Control+Z Meta+Z">
          Undo
        </Button>
        <Button size="sm" onClick={history.redo} disabled={!history.canRedo} aria-keyshortcuts="Control+Shift+Z Meta+Shift+Z">
          Redo
        </Button>
        <Button size="sm" variant="ghost" onClick={resetToOriginal}>
          Reset to original
        </Button>
        <span className="ml-1 text-sm text-muted" aria-live="polite">
          {draftState === "failed" ? "Couldn't keep your changes. Is ClipMaker still running?" : dirty ? (draftState === "kept" ? "Changes kept. Press Save clip to make the video." : "") : rendering ? "" : "Everything is saved."}
        </span>
        <div className="ml-auto flex items-center gap-3">
          {liveClip?.download_url && !dirty && !rendering && (
            <a href={liveClip.download_url} className="rounded-xl border border-line px-4 py-2.5 font-medium hover:bg-surface-2" download>
              Download
            </a>
          )}
          <Button variant="primary" onClick={save} busy={saving} disabled={(!dirty && liveClip?.status === "done") || rendering || !project.has_source}>
            {rendering ? "Saving…" : "Save clip"}
          </Button>
        </div>
      </div>

      {!project.has_source && (
        <div className="mt-4">
          <Notice>
            The original video was deleted to save space, so this clip can't be changed. You can still play and download it. To edit it again,
            make clips from the video again.
          </Notice>
        </div>
      )}
      {showRestored && (
        <div className="mt-4">
          <Notice>
            <div className="flex flex-wrap items-center gap-3">
              <span>Your unsaved changes from last time are back.</span>
              <Button
                size="sm"
                onClick={() => {
                  history.set(() => draftFromClip(initialClip));
                  setShowRestored(false);
                }}
              >
                Throw them away
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setShowRestored(false)}>
                Keep them
              </Button>
            </div>
          </Notice>
        </div>
      )}
      {rendering && (
        <div className="mt-4 rounded-2xl border border-line bg-surface p-4" role="status">
          <p className="mb-2 font-medium">{job ? "Making the new version of this clip…" : "Waiting for the other clips of this video to finish, then making this one…"}</p>
          <ProgressBar value={job ? job.progress : 0.02} label="Saving the clip" />
        </div>
      )}
      {justSaved && !dirty && !rendering && (
        <div className="mt-4">
          <Notice tone="ok">
            <div className="flex flex-wrap items-center gap-3">
              <span>Saved. The new version is ready.</span>
              {liveClip?.download_url && (
                <a href={liveClip.download_url} className="font-semibold underline" download>
                  Download it
                </a>
              )}
              <Link href={`/project/${project.id}`} className="underline">
                Back to all clips
              </Link>
            </div>
          </Notice>
        </div>
      )}
      {liveClip?.status === "failed" && liveClip.error && !rendering && (
        <div className="mt-4">
          <ErrorPanel error={liveClip.error} onAction={() => void save()} />
        </div>
      )}
      {saveError && (
        <div className="mt-4">
          <ErrorPanel error={saveError} onAction={() => void save()} />
        </div>
      )}
      {videoFailed && (
        <div className="mt-4">
          <ErrorPanel error={{ code: "unexpected", title: "The preview didn't load.", message: "Your clip is fine. Try reloading the page.", action: "retry", action_label: "Reload", details: "" }} onAction={() => window.location.reload()} />
        </div>
      )}

      <div className="mt-6 grid gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="lg:sticky lg:top-20 lg:self-start">
          <PhonePreview
            video={video}
            clock={clock}
            plan={plan}
            outW={outW}
            outH={outH}
            layout={hasSpeech ? layout?.layout ?? null : null}
            layoutStart={layout?.start ?? draft.start}
            style={draft.caption_style}
            clipStart={draft.start}
            clipEnd={draft.end}
            ready={videoReady}
            maxHeight={maxPreview}
          />
          <div className="mt-4 flex flex-wrap items-center justify-center gap-3">
            <Button variant="primary" onClick={togglePlay} aria-keyshortcuts="Space" disabled={!videoReady}>
              {playing ? "Pause" : "Play"}
            </Button>
            <Button onClick={() => seek(draft.start)} disabled={!videoReady}>
              Go to start
            </Button>
            <span className="font-medium tabular-nums" aria-label="Position in the clip">
              {formatClock(nowInClip)} / {formatClock(draft.end - draft.start)}
            </span>
          </div>
          <p className="mt-3 hidden text-center text-sm text-muted pointer-fine:block">
            Space plays and pauses. ← → step one frame. I and O set the start and end.
          </p>
          {hint && <p className="mt-2 text-center text-sm" role="alert">{hint}</p>}
        </div>

        <div className="min-w-0">
          <div role="tablist" aria-label="What to change" className="flex gap-2 border-b border-line" onKeyDown={tabKeys}>
            {TABS.map((t) => (
              <button
                key={t}
                id={`tab-${t}`}
                role="tab"
                type="button"
                aria-selected={tab === t}
                aria-controls={`panel-${t}`}
                tabIndex={tab === t ? 0 : -1}
                onClick={() => setTab(t)}
                className={`-mb-px min-w-0 flex-1 rounded-t-xl border-b-2 px-2 py-2.5 font-medium sm:flex-none sm:px-4 ${tab === t ? "border-accent-strong text-ink" : "border-transparent text-muted hover:text-ink"}`}
              >
                {t}
              </button>
            ))}
          </div>
          <div id={`panel-${tab}`} role="tabpanel" aria-labelledby={`tab-${tab}`} className="pt-5">
            {tab === "Trim" && (
              <TrimTab
                draft={draft}
                setDraft={setDraft}
                view={view}
                words={words ? words.words : null}
                sentenceStarts={words?.starts ?? []}
                wave={wave}
                strip={strip}
                stripBase={stripBase}
                clock={clock}
                duration={duration}
                onSeek={seek}
                onTooShort={(m) => toast(m)}
              />
            )}
            {tab === "Captions" && <CaptionsTab draft={draft} setDraft={setDraft} clipWords={clipWords} hasSpeech={hasSpeech} />}
            {tab === "Framing" && (
              <FramingTab draft={draft} setDraft={setDraft} plan={plan} busy={planBusy && needsServer} failed={planFailed && needsServer} video={video} clock={clock} srcW={media.width} srcH={media.height} />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
