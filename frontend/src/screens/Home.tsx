import { useCallback, useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { api, toFriendly, uploadFile, type ClipOptions, type FriendlyError, type ProjectSummary, type VideoInfo } from "../api/client";
import OptionsRow, { DEFAULT_OPTIONS } from "../components/OptionsRow";
import { Button, ErrorPanel, ProgressBar, Spinner, Thumb, toast } from "../components/ui";
import { aiEstimate, formatDuration, formatLongDuration, formatMoney, looksLikeLink, parseTime } from "../format";
import { Link, navigate } from "../router";

const LONG_VIDEO = 3 * 3600;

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
  const [recent, setRecent] = useState<ProjectSummary[] | null>(null);
  const [aiModel, setAiModel] = useState<{ per_hour: number; per_10_min: number } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const checkSeq = useRef(0);

  useEffect(() => {
    inputRef.current?.focus();
    api
      .settings()
      .then((s) => {
        setOptions({ ...DEFAULT_OPTIONS, ...s.default_options });
        const m = s.ai_models.find((x) => x.key === s.ai_model);
        if (s.picking_mode === "ai" && s.has_api_key && m) setAiModel({ per_hour: Number(m.per_hour), per_10_min: Number(m.per_10_min) });
      })
      .catch(() => undefined);
    api.projects().then((p) => setRecent(p.slice(0, 6))).catch(() => setRecent([]));
  }, []);

  const changeOptions = (o: ClipOptions) => {
    setOptions(o);
    const { length, count, shape, caption_style } = o;
    api.saveSettings({ default_options: { length, count, shape, caption_style } }).catch(() => undefined);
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
    if (!looksLikeLink(url)) {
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

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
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

  const startUpload = (file: File) => {
    const ext = file.name.toLowerCase().split(".").pop() ?? "";
    if (!["mp4", "mov", "mkv", "webm", "m4v"].includes(ext)) {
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
    const file = e.dataTransfer.files?.[0];
    if (file) startUpload(file);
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
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center bg-bg/85 p-6">
          <div className="rounded-3xl border-4 border-dashed border-accent-strong px-10 py-16 text-center text-2xl font-semibold">
            Drop the video to start
          </div>
        </div>
      )}
      <div className="mx-auto max-w-3xl px-4 pt-12 sm:pt-20">
        <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">Turn a video into short clips</h1>
        <p className="mt-3 text-lg text-muted">Paste a link. ClipMaker finds the best moments and makes them ready to post.</p>

        {upload ? (
          <div className="mt-8 rounded-3xl border border-line bg-surface p-6" aria-live="polite">
            <p className="font-semibold">Uploading {upload.name}</p>
            <div className="mt-4">
              <ProgressBar value={upload.progress} label="Upload progress" />
            </div>
            <div className="mt-3 flex items-center justify-between text-sm text-muted">
              <span>{Math.round(upload.progress * 100)}%</span>
              <Button size="sm" variant="ghost" onClick={() => upload.abort()}>
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <form onSubmit={submit} noValidate className="mt-8">
            <label htmlFor="link" className="sr-only">
              Paste a video link
            </label>
            <div className="flex flex-col gap-3 rounded-3xl border-2 border-line bg-surface p-2 focus-within:border-accent-strong focus-within:ring-4 focus-within:ring-accent/30 sm:flex-row">
              <input
                id="link"
                ref={inputRef}
                type="url"
                inputMode="url"
                autoComplete="off"
                spellCheck={false}
                placeholder="Paste a video link"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                onPaste={(e) => {
                  const text = e.clipboardData.getData("text");
                  if (looksLikeLink(text)) {
                    e.preventDefault();
                    setUrl(text.trim());
                  }
                }}
                aria-invalid={error ? true : undefined}
                aria-describedby="link-help"
                className="min-w-0 flex-1 rounded-2xl bg-transparent px-4 py-3 text-lg outline-none placeholder:text-muted"
              />
              <Button type="submit" variant="primary" size="lg" busy={creating} className="shrink-0">
                Make clips
              </Button>
            </div>
            <p id="link-help" className="mt-3 text-center text-muted">
              or{" "}
              <button type="button" className="font-medium text-ink underline underline-offset-4" onClick={() => fileRef.current?.click()}>
                drop a video file here
              </button>
            </p>
            <input
              ref={fileRef}
              type="file"
              accept="video/mp4,video/quicktime,video/x-matroska,video/webm,.mp4,.mov,.mkv,.webm,.m4v"
              className="hidden"
              aria-label="Choose a video file"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) startUpload(f);
                e.target.value = "";
              }}
            />
          </form>
        )}

        <div className="mt-6 space-y-4" aria-live="polite">
          {checking && (
            <div className="flex items-center gap-4 rounded-3xl border border-line bg-surface p-4">
              <div className="cm-skeleton h-20 w-36 rounded-xl" />
              <Spinner label="Looking up the video…" />
            </div>
          )}
          {info && !checking && (
            <div className="flex gap-4 rounded-3xl border border-line bg-surface p-4">
              <Thumb src={info.thumbnail} alt="" className="h-20 w-36 shrink-0 rounded-xl sm:h-24 sm:w-44" />
              <div className="min-w-0">
                <p className="line-clamp-2 font-semibold">{info.title}</p>
                {(info.channel || info.duration > 0) && (
                  <p className="mt-1 text-sm text-muted">{[info.channel, info.duration > 0 ? formatDuration(info.duration) : ""].filter(Boolean).join(" · ")}</p>
                )}
                <p className="mt-2 text-sm text-ok">Found it. Press Make clips to start.</p>
                {aiModel && info.duration > 0 && (
                  <p className="mt-1 text-sm text-muted">AI picking for this video costs {formatMoney(aiEstimate(aiModel, info.duration))}.</p>
                )}
              </div>
            </div>
          )}
          {info && info.duration > LONG_VIDEO && (
            <div className="rounded-2xl border border-accent/60 bg-accent/10 px-4 py-3">
              This video is {formatLongDuration(info.duration)} long, so it will take a while. You can choose just a part of it below.
            </div>
          )}
          {error && <ErrorPanel error={error} onAction={onAction} />}
        </div>

        <div className="mt-6 space-y-4">
          <OptionsRow value={options} onChange={changeOptions} />
          <div className="rounded-2xl border border-line bg-surface px-4 py-3">
            <label className="flex items-center gap-3">
              <input type="checkbox" className="h-5 w-5" checked={useRange} onChange={(e) => setUseRange(e.target.checked)} />
              <span className="font-medium">Only use part of the video</span>
            </label>
            {useRange && (
              <div className="mt-3 flex flex-wrap items-end gap-3">
                <label className="text-sm">
                  <span className="mb-1 block text-muted">From</span>
                  <input value={rangeStart} onChange={(e) => setRangeStart(e.target.value)} placeholder="10:00" inputMode="numeric" className="w-28 rounded-xl border border-line bg-bg px-3 py-2" />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-muted">To</span>
                  <input value={rangeEnd} onChange={(e) => setRangeEnd(e.target.value)} placeholder={info && info.duration > 0 ? formatDuration(info.duration) : "45:00"} inputMode="numeric" className="w-28 rounded-xl border border-line bg-bg px-3 py-2" />
                </label>
                {rangeError && <p className="w-full text-sm text-danger" role="alert">{rangeError}</p>}
              </div>
            )}
          </div>
        </div>

        <section aria-labelledby="recent-title" className="mt-14">
          <div className="flex items-baseline justify-between">
            <h2 id="recent-title" className="text-xl font-semibold">
              Recent
            </h2>
            {recent && recent.length > 0 && (
              <Link href="/library" className="text-sm text-muted underline underline-offset-4">
                See all
              </Link>
            )}
          </div>
          {recent === null ? (
            <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3">
              {[0, 1, 2].map((i) => (
                <div key={i} className="cm-skeleton aspect-video rounded-2xl" />
              ))}
            </div>
          ) : recent.length === 0 ? (
            <p className="mt-3 text-muted">Your videos will appear here.</p>
          ) : (
            <ul className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3">
              {recent.map((p) => (
                <li key={p.id}>
                  <Link href={`/project/${p.id}`} className="group block">
                    <Thumb src={p.thumbnail_url} alt="" className="aspect-video w-full rounded-2xl" />
                    <p className="mt-2 line-clamp-2 text-sm font-medium group-hover:underline">{p.title || "Untitled video"}</p>
                    <p className="text-xs text-muted">
                      {p.status === "done" ? `${p.clip_count} clip${p.clip_count === 1 ? "" : "s"}` : statusWord(p.status)}
                    </p>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>

        <p className="mt-14 text-center text-sm text-muted">Use videos you own or have permission to use.</p>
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
    }[status] ?? status
  );
}
