import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react";
import { api, toFriendly, uploadFile, type ClipOptions, type FriendlyError, type ProjectSummary, type SettingsUpdate, type VideoInfo } from "../api/client";
import { serialLatest } from "../api/serial";
import OptionsRow, { DEFAULT_OPTIONS, clipLengthOf } from "../components/OptionsRow";
import QueuePanel from "../components/QueuePanel";
import { cancelUpload, onUploadDone, queueUploads, useUploads } from "../uploadQueue";
import LengthPicker from "../wheel/LengthPicker";
import { Button, ErrorPanel, Field, Input, Notice, ProgressBar, Skeleton, Spinner, Thumb, toast } from "../ui";
import { aiEstimate, formatDuration, formatLongDuration, formatMoney, linksIn, looksLikeLink, parseTime } from "../format";
import { Link, navigate } from "../router";
import { onPhone } from "../phone/mode";

const LONG_VIDEO = 3 * 3600;
const VIDEO_EXTENSIONS = ["mp4", "mov", "mkv", "webm", "m4v"];
const MAX_LINKS = 50;

export default function Home() {
  const [url, setUrl] = useState("");
  const [info, setInfo] = useState<VideoInfo | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [creating, setCreating] = useState(false);
  const [options, setOptions] = useState<ClipOptions>(DEFAULT_OPTIONS);
  const [useRange, setUseRange] = useState(false);
  const [rangeStart, setRangeStart] = useState("");
  const [rangeEnd, setRangeEnd] = useState("");
  const [rangeError, setRangeError] = useState("");
  const [dragging, setDragging] = useState(false);
  const [upload, setUpload] = useState<{ name: string; progress: number; abort: () => void } | null>(null);
  const uploads = useUploads();
  const [queueKey, setQueueKey] = useState(0);
  const [adding, setAdding] = useState(false);
  const [problems, setProblems] = useState<{ url: string; message: string }[]>([]);
  const [recent, setRecent] = useState<ProjectSummary[] | null>(null);
  const [aiModel, setAiModel] = useState<{ per_hour: number; per_10_min: number } | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const checkSeq = useRef(0);
  const touched = useRef(false);
  const links = linksIn(url);
  // Several links only when at least two pieces look like links: "hello there" is one wrong link, not two.
  const several = links.filter(looksLikeLink).length > 1;

  // The box grows with what's in it, up to a point.
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
  }, [url]);

  useEffect(() => {
    inputRef.current?.focus();
    api
      .settings()
      .then((s) => {
        // The saved choices, unless a choice was already made here while they loaded.
        if (!touched.current) setOptions({ ...DEFAULT_OPTIONS, ...s.default_options });
        const m = s.ai_models.find((x) => x.key === s.ai_model);
        if (s.picking_mode === "ai" && s.has_api_key && m) setAiModel({ per_hour: Number(m.per_hour), per_10_min: Number(m.per_10_min) });
      })
      .catch(() => undefined);
    api.projects().then((p) => setRecent(p.slice(0, 6))).catch(() => setRecent([]));
  }, []);

  // In order, newest last: a turning wheel changes the choice many times a second.
  const saveDefaults = useMemo(() => serialLatest((default_options: SettingsUpdate["default_options"]) => api.saveSettings({ default_options })), []);
  const changeOptions = (o: ClipOptions) => {
    touched.current = true;
    setOptions(o);
    const { length, clip_length, count, shape, caption_style } = o;
    if (!onPhone()) void saveDefaults({ length, clip_length, count, shape, caption_style }); // a phone can't change settings
  };

  // One request per link: the check while typing and the check when pressing Make clips share it.
  const inspections = useRef(new Map<string, Promise<{ info: VideoInfo | null; error: FriendlyError | null }>>());
  const inspectOnce = useCallback((value: string) => {
    let p = inspections.current.get(value);
    if (!p) {
      p = api
        .inspect(value)
        .then((res) => (res.ok && res.info ? { info: res.info, error: null } : { info: null, error: res.error ?? toFriendly(new Error("unknown")) }))
        .catch((e) => ({ info: null, error: toFriendly(e) }));
      inspections.current.set(value, p);
      // Don't keep failures: pressing the button again should try again.
      void p.then((r) => {
        if (!r.info) inspections.current.delete(value);
      });
    }
    return p;
  }, []);

  const check = useCallback(
    (value: string): Promise<VideoInfo | null> => {
      const seq = ++checkSeq.current;
      setChecking(true);
      setError(null);
      return inspectOnce(value).then((r) => {
        // Only the newest check may change what the screen shows.
        if (seq === checkSeq.current) {
          setChecking(false);
          setInfo(r.info);
          setError(r.error);
          if (r.info && r.info.duration > LONG_VIDEO) setUseRange(true);
        }
        return r.info;
      });
    },
    [inspectOnce],
  );

  // Check the link shortly after typing stops. Anything shown for an earlier link goes away at once.
  useEffect(() => {
    checkSeq.current++;
    setInfo(null);
    setError(null);
    if (linksIn(url).filter(looksLikeLink).length > 1 || !looksLikeLink(url)) {
      setChecking(false);
      return;
    }
    setChecking(true);
    const t = setTimeout(() => void check(url), 450);
    return () => clearTimeout(t);
  }, [url, check]);

  const buildOptions = (): ClipOptions | null => {
    setRangeError("");
    if (!useRange) return { ...options, range_start: null, range_end: null };
    const s = rangeStart ? parseTime(rangeStart) : 0;
    const e = rangeEnd ? parseTime(rangeEnd) : null;
    if (s === null || (rangeEnd && e === null)) {
      setRangeError("Write times like 10:00 or 1:05:30.");
      return null;
    }
    if (e !== null && e - (s ?? 0) < 30) {
      setRangeError("Choose a part that is at least 30 seconds long.");
      return null;
    }
    return { ...options, range_start: s || null, range_end: e };
  };

  // Several links: they all go into the queue, and any that can't be used stay in the box to fix.
  const addSeveral = async () => {
    if (links.length > MAX_LINKS) {
      setError({ code: "too_many", title: `That's more than ${MAX_LINKS} links.`, message: `Add up to ${MAX_LINKS} at a time.`, action: "focus_input", action_label: "Change the links", details: "" });
      return;
    }
    const opts = buildOptions();
    if (!opts) return;
    setAdding(true);
    setError(null);
    setProblems([]);
    try {
      const r = await api.addLinks(links, opts);
      setProblems(r.problems);
      setUrl(r.problems.map((p) => p.url).join("\n"));
      setQueueKey((k) => k + 1);
      if (r.added.length) toast(`Added ${r.added.length} video${r.added.length === 1 ? "" : "s"} to the queue.`);
    } catch (err) {
      setError(toFriendly(err));
    } finally {
      setAdding(false);
    }
  };

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    if (several) return void addSeveral();
    if (!looksLikeLink(url)) {
      setError({ code: "not_a_link", title: "That doesn't look like a video link.", message: "It should start with https://", action: "focus_input", action_label: "Fix the link", details: "" });
      inputRef.current?.focus();
      return;
    }
    const opts = buildOptions();
    if (!opts) return;
    setCreating(true);
    const found = info ?? (await check(url));
    if (!found) {
      setCreating(false);
      return;
    }
    try {
      const project = await api.createProject(url, opts);
      navigate(`/project/${project.id}`);
    } catch (err) {
      setError(toFriendly(err));
      setCreating(false);
    }
  };

  const isVideoName = (name: string) => VIDEO_EXTENSIONS.includes(name.toLowerCase().split(".").pop() ?? "");

  // One file opens its project once it's uploaded; several go into the queue, uploaded one after another.
  const startUploads = (files: File[]) => {
    if (files.length === 1 && uploads.length === 0) return startUpload(files[0]);
    const videos = files.filter((f) => isVideoName(f.name));
    const others = files.filter((f) => !isVideoName(f.name));
    const opts = buildOptions();
    if (!opts) return;
    setError(
      others.length
        ? { code: "not_a_video", title: `${others.length === 1 ? "One file isn't a video" : `${others.length} files aren't videos`} I can read, so I left ${others.length === 1 ? "it" : "them"} out.`, message: "Use mp4, mov, mkv or webm files.", action: "", action_label: "", details: others.map((f) => f.name).join("\n") }
        : null,
    );
    if (videos.length) queueUploads(videos, opts);
  };

  useEffect(
    () =>
      onUploadDone((err, name) => {
        setQueueKey((k) => k + 1);
        if (err) setError({ ...err, title: `${name}: ${err.title}` });
      }),
    [],
  );

  const startUpload = (file: File) => {
    if (!isVideoName(file.name)) {
      setError({ code: "not_a_video", title: "That file isn't a video I can read.", message: "Try an mp4, mov, mkv or webm file.", action: "upload", action_label: "Choose another file", details: file.name });
      return;
    }
    const opts = buildOptions();
    if (!opts) return;
    setError(null);
    const job = uploadFile(file, opts, (p) => setUpload((u) => (u ? { ...u, progress: p } : u)));
    setUpload({ name: file.name, progress: 0, abort: job.abort });
    job.promise
      .then((project) => navigate(`/project/${project.id}`))
      .catch((err) => {
        setUpload(null);
        const f = toFriendly(err);
        if (f.code !== "cancelled") setError(f);
      });
  };

  const onAction = async (action: string) => {
    if (action === "focus_input") inputRef.current?.focus();
    else if (action === "upload") fileRef.current?.click();
    else if (action === "retry") void check(url);
    else if (action === "back") {
      setUrl("");
      setError(null);
      inputRef.current?.focus();
    } else if (action === "update_downloader") {
      toast("Updating the downloader…");
      try {
        const res = await api.updateDownloader();
        toast(res.message);
        if (res.ok) void check(url);
      } catch (e) {
        setError(toFriendly(e));
      }
    } else if (action === "settings") navigate("/settings");
    else if (action === "free_space") navigate("/library");
  };

  // Drag and drop anywhere on the page.
  const onDragOver = (e: DragEvent) => {
    if (Array.from(e.dataTransfer.types).includes("Files")) {
      e.preventDefault();
      setDragging(true);
    }
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files ?? []);
    if (files.length) startUploads(files);
  };

  return (
    <div
      className="relative min-h-[calc(100vh-3.5rem)]"
      onDragOver={onDragOver}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={onDrop}
    >
      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center bg-scrim p-6">
          <div className="rounded-lg border-2 border-dashed border-amber bg-panel px-10 py-14 text-center">
            <p className="font-display text-2xl font-semibold">Drop a video, or several, to start</p>
            <p className="mt-2 text-base text-muted">mp4, mov, mkv or webm</p>
          </div>
        </div>
      )}
      <div className="mx-auto max-w-6xl px-4 pt-10 sm:px-6 sm:pt-16">
        <div className="grid grid-cols-1 gap-x-12 gap-y-8 lg:grid-cols-[minmax(0,48rem)_auto] lg:grid-rows-[auto_1fr] lg:justify-between">
          <div className="lg:col-start-1">
          <h1 className="font-display text-3xl font-semibold sm:text-4xl" style={{ fontStretch: "88%" }}>
            Turn a long video into clips
          </h1>
          <p className="mt-3 text-lg text-muted">Paste a link, or several. ClipMaker finds the best moments and makes them ready to post.</p>

          {upload ? (
            <div className="mt-8 rounded-lg bg-panel p-5" aria-live="polite">
              <p className="text-base font-semibold">Uploading {upload.name}</p>
              <div className="mt-4">
                <ProgressBar value={upload.progress} label="Upload progress" />
              </div>
              <div className="mt-3 flex items-center justify-between text-sm text-muted">
                <span className="tabular">{Math.round(upload.progress * 100)}%</span>
                <Button size="sm" variant="quiet" onClick={() => upload.abort()}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <form onSubmit={submit} noValidate className="mt-8">
              <label htmlFor="link" className="sr-only">
                Paste a video link, or several (one per line)
              </label>
              <div className="flex flex-col gap-2 rounded-lg border border-control-edge bg-panel p-2 transition-colors duration-150 focus-within:border-amber focus-within:ring-2 focus-within:ring-amber focus-within:ring-offset-2 focus-within:ring-offset-bay sm:flex-row sm:items-start">
                <textarea
                  id="link"
                  ref={inputRef}
                  rows={1}
                  inputMode="url"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="Paste a video link"
                  value={url}
                  onChange={(e) => {
                    setUrl(e.target.value);
                    setProblems([]);
                  }}
                  onKeyDown={(e) => {
                    // Enter makes clips; Shift+Enter starts a new line for another link.
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      void submit();
                    }
                  }}
                  onPaste={(e) => {
                    const text = e.clipboardData.getData("text");
                    // One link pasted over one link replaces it; anything else is pasted as usual.
                    if (linksIn(text).length === 1 && looksLikeLink(text) && linksIn(url).length <= 1) {
                      e.preventDefault();
                      setUrl(text.trim());
                    }
                  }}
                  aria-invalid={error ? true : undefined}
                  aria-describedby="link-help"
                  className="min-h-12 min-w-0 flex-1 resize-none rounded-md bg-transparent px-3 py-2.5 text-lg leading-7 text-paper outline-none placeholder:text-muted"
                />
                <Button type="submit" variant="primary" size="lg" busy={creating || adding}>
                  {several ? `Add ${links.length} videos` : "Make clips"}
                </Button>
              </div>
              <div id="link-help" className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-base text-muted">
                <span>
                  or{" "}
                  <button type="button" className="font-semibold text-paper underline underline-offset-4 hover:text-amber-text" onClick={() => fileRef.current?.click()}>
                    choose video files
                  </button>{" "}
                  (or drop them here)
                </span>
                <label className="inline-flex items-center gap-2">
                  <input type="checkbox" className="h-4 w-4" checked={useRange} onChange={(e) => setUseRange(e.target.checked)} />
                  <span>Only use part of the video</span>
                </label>
              </div>
              <input
                ref={fileRef}
                type="file"
                accept="video/mp4,video/quicktime,video/x-matroska,video/webm,.mp4,.mov,.mkv,.webm,.m4v"
                multiple
                className="hidden"
                aria-label="Choose video files"
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []);
                  if (files.length) startUploads(files);
                  e.target.value = "";
                }}
              />
            </form>
          )}

          {useRange && (
            <div className="mt-4 flex flex-wrap items-end gap-3 rounded-lg bg-panel p-4">
              <Field label="From">
                {(p) => <Input {...p} value={rangeStart} onChange={(e) => setRangeStart(e.target.value)} placeholder="10:00" inputMode="numeric" className="tabular w-28" />}
              </Field>
              <Field label="To">
                {(p) => (
                  <Input
                    {...p}
                    value={rangeEnd}
                    onChange={(e) => setRangeEnd(e.target.value)}
                    placeholder={info && info.duration > 0 ? formatDuration(info.duration) : "45:00"}
                    inputMode="numeric"
                    className="tabular w-28"
                  />
                )}
              </Field>
              <p className="pb-2 text-sm text-muted">Write times like 10:00 or 1:05:30.</p>
              {rangeError && (
                <p className="w-full text-sm font-semibold text-danger" role="alert">
                  {rangeError}
                </p>
              )}
            </div>
          )}

          <div className="mt-4 space-y-4" aria-live="polite">
            {checking && (
              <div className="flex items-center gap-4 rounded-lg bg-panel p-3">
                <Skeleton className="h-20 w-36 rounded-md" />
                <Spinner label="Looking up the video" />
              </div>
            )}
            {info && !checking && (
              <div className="flex gap-4 rounded-lg bg-panel p-3">
                <Thumb src={info.thumbnail} alt="" className="h-20 w-36 shrink-0 rounded-md sm:h-24 sm:w-44" />
                <div className="min-w-0 py-1">
                  <p className="line-clamp-2 text-base font-semibold">{info.title}</p>
                  {(info.channel || info.duration > 0) && (
                    <p className="tabular mt-1 text-sm text-muted">{[info.channel, info.duration > 0 ? formatDuration(info.duration) : ""].filter(Boolean).join(" · ")}</p>
                  )}
                  <p className="mt-2 text-sm font-semibold text-ok">Found it. Press Make clips to start.</p>
                  {aiModel && info.duration > 0 && (
                    <p className="mt-1 text-sm text-muted">AI picking for this video costs {formatMoney(aiEstimate(aiModel, info.duration))}.</p>
                  )}
                </div>
              </div>
            )}
            {info && info.duration > LONG_VIDEO && (
              <Notice>This video is {formatLongDuration(info.duration)} long, so it will take a while. You can use only a part of it.</Notice>
            )}
            {several && !adding && (
              <p className="text-base text-muted">
                {links.length} links. They go into the queue and are made one after another, with the choices below.
              </p>
            )}
            {problems.length > 0 && (
              <div className="rounded-lg bg-panel p-4" role="alert">
                <p className="text-base font-semibold">
                  {problems.length === 1 ? "One link wasn't added" : `${problems.length} links weren't added`}. {problems.length === 1 ? "It's" : "They're"} still in the box, to fix or remove.
                </p>
                <ul className="mt-2 space-y-1 text-sm">
                  {problems.map((p) => (
                    <li key={p.url} className="break-all">
                      <span className="text-muted">{p.url}</span> · {p.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {error && <ErrorPanel error={error} onAction={onAction} />}
          </div>

          </div>

          <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:pt-2">
            <LengthPicker value={clipLengthOf(options)} onChange={(l) => changeOptions({ ...options, clip_length: l })} />
          </div>

          <div className="lg:col-start-1 lg:row-start-2">
            <OptionsRow value={options} onChange={changeOptions} showLength={false} />
            <p className="mt-5 text-sm text-muted">Use videos you own or have permission to use.</p>
          </div>
        </div>

        <QueuePanel uploads={uploads} refreshKey={queueKey} onCancelUpload={cancelUpload} />

        <section aria-labelledby="recent-title" className="mt-16">
          <div className="flex items-baseline justify-between gap-4">
            <h2 id="recent-title" className="font-display text-xl font-semibold">
              Recent
            </h2>
            {recent && recent.length > 0 && (
              <Link href="/library" className="text-sm font-semibold text-muted underline underline-offset-4 hover:text-paper">
                See all
              </Link>
            )}
          </div>
          {recent === null ? (
            <div className="mt-4 flex gap-3 overflow-hidden">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="w-56 shrink-0">
                  <Skeleton className="aspect-video w-full rounded-md" />
                  <Skeleton className="mt-2 h-4 w-3/4" />
                </div>
              ))}
            </div>
          ) : recent.length === 0 ? (
            <p className="mt-3 text-base text-muted">The videos you make clips from will show up here.</p>
          ) : (
            <ul className="-mx-4 mt-4 flex snap-x gap-3 overflow-x-auto px-4 pb-3 sm:-mx-6 sm:px-6">
              {recent.map((p) => (
                <li key={p.id} className="w-48 shrink-0 snap-start sm:w-56">
                  <Link href={`/project/${p.id}`} className="group block rounded-md">
                    <Thumb src={p.thumbnail_url} alt="" className="aspect-video w-full rounded-md" />
                    <p className="mt-2 line-clamp-2 text-sm font-semibold group-hover:underline">{p.title || "Untitled video"}</p>
                    <p className="text-sm text-muted">
                      {p.status === "done" ? `${p.clip_count} clip${p.clip_count === 1 ? "" : "s"}` : statusWord(p.status)}
                    </p>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

export function statusWord(status: string): string {
  return (
    {
      queued: "Waiting to start",
      working: "Working on it",
      done: "Finished",
      failed: "Needs attention",
      cancelled: "Stopped",
      interrupted: "Interrupted",
      paused: "Paused",
    }[status] ?? status
  );
}
