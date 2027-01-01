// Export clip: a small panel with the size, frame rate and quality, and how long it will take and how big the
// file will be on this computer. Also the cover picture, the captions as .srt, every clip of the video at once,
// and the versions exported before (each export is kept).
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Check, Download as DownloadIcon, Image as ImageIcon, Trash2, X } from "lucide-react";
import { api, toFriendly, type EstimateOut, type ExportChoice, type ExportFrameRate, type ExportOut, type ExportPreset, type ExportQuality, type FriendlyError } from "../api/client";
import { followExports, isActive, useExportQueue, watchExport } from "../hooks/useExports";
import { AnchorButton, Button, Dialog, ErrorPanel, IconButton, Input, ProgressBar, Segmented, Slider, TabPanel, Tabs, Toggle, rovingKeys, toast } from "../ui";
import { asApi, type Doc } from "./doc";
import { aboutTime, fileSize, presetOf, PRESETS } from "./export-helpers";
import { formatClock } from "./geometry";
import { PostTextPanel } from "../components/PostText";

const CHOICE_KEY = "clipmaker-export-choice";

const QUALITY_HINT: Record<ExportQuality, string> = {
  draft: "720p and fast: to check the edit before the real export.",
  standard: "Full size. Good for posting anywhere.",
  high: "Full size, slower, a little sharper. A bigger file.",
};

function savedChoice(): { quality: ExportQuality; fps: ExportFrameRate } {
  try {
    const v = JSON.parse(localStorage.getItem(CHOICE_KEY) ?? "{}");
    return {
      quality: ["draft", "standard", "high"].includes(v.quality) ? v.quality : "standard",
      fps: ["source", "30", "60"].includes(v.fps) ? v.fps : "source",
    };
  } catch {
    return { quality: "standard", fps: "source" };
  }
}

type Tab = "video" | "cover" | "post" | "versions";

export default function ExportPanel({
  open,
  onClose,
  clipId,
  projectId,
  doc,
  sourceFps,
  hasCaptions,
  clipCount,
  playhead,
  beforeExport,
}: {
  open: boolean;
  onClose: () => void;
  clipId: number;
  projectId: number;
  doc: Doc;
  sourceFps: number;
  hasCaptions: boolean;
  clipCount: number;
  playhead: number;
  /** Save the edit first. False: it couldn't be saved (a message was shown). */
  beforeExport: () => Promise<boolean>;
}) {
  const [tab, setTab] = useState<Tab>("video");
  const [preset, setPreset] = useState<ExportPreset>(() => presetOf(doc));
  const [{ quality, fps }, setChoice] = useState(savedChoice);
  const choice: ExportChoice = { preset, quality, fps };
  const [estimate, setEstimate] = useState<EstimateOut | null>(null);
  const [busy, setBusy] = useState<"one" | "all" | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const own = presetOf(doc);

  useEffect(() => {
    if (open) {
      setPreset(presetOf(doc));
      setError(null);
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // The estimate: from exports timed on this computer, or a first guess before the first one.
  const docKey = `${doc.duration.toFixed(2)}:${doc.canvas.width}x${doc.canvas.height}`;
  useEffect(() => {
    if (!open || tab !== "video") return;
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      api.exportEstimate(clipId, { preset, quality, fps }, asApi(doc), ctl.signal).then(setEstimate).catch(() => undefined);
    }, 120);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [open, tab, clipId, preset, quality, fps, docKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const remember = (next: { quality: ExportQuality; fps: ExportFrameRate }) => {
    setChoice(next);
    localStorage.setItem(CHOICE_KEY, JSON.stringify(next));
  };

  // The brand logo as a watermark (Settings, Logo watermark): offered when the brand kit has a logo, on when the
  // settings say so for downloads.
  const [logo, setLogo] = useState<{ on: boolean; url: string } | null>(null);
  useEffect(() => {
    if (!open) return;
    api.watermark().then((r) => setLogo(r.logo ? { on: !!r.settings.enabled && r.settings.downloads !== false, url: r.logo.url } : null), () => setLogo(null));
  }, [open]);

  const start = async (all: boolean) => {
    setError(null);
    setBusy(all ? "all" : "one");
    try {
      if (!(await beforeExport())) return;
      const withLogo = { ...choice, watermark: logo ? logo.on : undefined };
      const started = all ? await api.exportAll(projectId, withLogo) : [await api.startExport(clipId, withLogo)];
      await followExports(started);
      onClose();
      if (all) toast(`Exporting ${started.length} ${started.length === 1 ? "clip" : "clips"}. You can keep editing.`);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(null);
    }
  };

  const queue = useExportQueue();
  const versionsCount = useVersionsCount(clipId, open, queue);
  const sourceLabel = `Same as the video (${formatFps(Math.min(60, sourceFps || 30))})`;

  return (
    <Dialog
      open={open}
      wide
      title="Export clip"
      onClose={onClose}
      actions={
        tab === "video" ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" onClick={() => void start(false)} busy={busy === "one"} disabled={busy !== null}>
              Export clip
            </Button>
          </>
        ) : (
          <Button onClick={onClose}>Close</Button>
        )
      }
    >
      <Tabs
        label="What to export"
        idPrefix="export"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "video", label: "Video" },
          { id: "cover", label: "Cover picture" },
          { id: "post", label: "Post text" },
          { id: "versions", label: versionsCount ? `Versions (${versionsCount})` : "Versions" },
        ]}
      />
      <TabPanel id="video" idPrefix="export" value={tab} className="flex flex-col gap-5 pt-4 text-paper outline-none">
        <PresetCards value={preset} own={own} doc={doc} onChange={setPreset} />
        {preset !== own && preset !== "own" && (
          <p className="-mt-3 text-sm text-muted">The clip is a different shape. The export frames it for this one, the way the Layout panel does.</p>
        )}
        <div className="grid gap-5 sm:grid-cols-2">
          <Segmented
            label="Frame rate"
            value={fps}
            options={[
              { value: "source", label: `Same (${formatFps(Math.min(60, sourceFps || 30)).replace(" fps", "")})`, title: sourceLabel },
              { value: "30", label: "30 fps" },
              { value: "60", label: "60 fps" },
            ]}
            onChange={(v) => remember({ quality, fps: v })}
          />
          <Segmented
            label="Quality"
            value={quality}
            options={[
              { value: "draft", label: "Draft" },
              { value: "standard", label: "Standard" },
              { value: "high", label: "High" },
            ]}
            onChange={(v) => remember({ quality: v, fps })}
          />
        </div>
        <p className="-mt-3 text-sm text-muted">{QUALITY_HINT[quality]}</p>
        <Estimate estimate={estimate} />
        {logo && (
          <Toggle
            label="Put my logo on it"
            checked={logo.on}
            onChange={(on) => setLogo({ ...logo, on })}
            hint="Your brand kit's logo, where Settings puts it. Your edit stays as it is."
          />
        )}
        {error && <ErrorPanel compact error={error} onAction={() => void start(busy === "all")} />}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-4 text-sm">
          {hasCaptions && (
            <a href={api.captionsSrtUrl(clipId)} download className="inline-flex items-center gap-1.5 font-semibold text-amber-text underline-offset-2 hover:underline">
              <DownloadIcon aria-hidden size={16} /> Captions (.srt)
            </a>
          )}
          {clipCount > 1 && (
            <Button size="sm" variant="quiet" onClick={() => void start(true)} busy={busy === "all"} disabled={busy !== null}>
              Export all {clipCount} clips of this video
            </Button>
          )}
        </div>
      </TabPanel>
      <TabPanel id="cover" idPrefix="export" value={tab} className="pt-4 text-paper outline-none">
        {open && <CoverMaker clipId={clipId} doc={doc} playhead={playhead} hasCaptions={hasCaptions} />}
      </TabPanel>
      <TabPanel id="post" idPrefix="export" value={tab} className="pt-4 text-paper outline-none">
        {open && tab === "post" && <PostTextPanel clipId={clipId} />}
      </TabPanel>
      <TabPanel id="versions" idPrefix="export" value={tab} className="pt-4 text-paper outline-none">
        {open && <Versions clipId={clipId} queue={queue} />}
      </TabPanel>
    </Dialog>
  );
}

function formatFps(f: number): string {
  return `${Number.isInteger(f) ? f : f.toFixed(2)} fps`;
}

/** The four presets as cards, each with its shape drawn small. "Its own size" first when none of them fits. */
function PresetCards({ value, own, doc, onChange }: { value: ExportPreset; own: ExportPreset; doc: Doc; onChange: (v: ExportPreset) => void }) {
  const cards = [
    ...(own === "own" ? [{ value: "own" as ExportPreset, label: "Its own size", size: [doc.canvas.width, doc.canvas.height] as [number, number] }] : []),
    ...PRESETS,
  ];
  const values = cards.map((c) => c.value);
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span id="export-size" className="text-sm font-semibold">Size</span>
      <div role="radiogroup" aria-labelledby="export-size" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {cards.map((c) => {
          const on = c.value === value;
          const [w, h] = c.size;
          const scale = 28 / Math.max(w, h);
          return (
            <button
              key={c.value}
              type="button"
              role="radio"
              aria-checked={on}
              tabIndex={on ? 0 : -1}
              onClick={() => onChange(c.value)}
              onKeyDown={(e: KeyboardEvent) => rovingKeys(e, values, value, onChange)}
              className={`flex flex-col items-start gap-2 rounded-md border p-3 text-left transition-colors duration-150 ${
                on ? "border-amber bg-raised" : "border-line hover:border-control-edge"
              }`}
            >
              <span className="flex h-8 items-center">
                <span aria-hidden className={`block rounded-[3px] border-2 ${on ? "border-amber" : "border-muted"}`} style={{ width: w * scale, height: h * scale }} />
              </span>
              <span className="text-sm font-semibold leading-tight">{c.label}</span>
              <span className="text-xs tabular-nums text-muted">
                {w} × {h}
                {c.value === own ? " · this clip" : ""}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function Estimate({ estimate }: { estimate: EstimateOut | null }) {
  return (
    <div className="rounded-md border border-line bg-bay px-4 py-3" aria-live="polite">
      {estimate ? (
        <>
          <p className="text-base">
            <span className="font-semibold">{aboutTime(estimate.seconds)}</span> to export, <span className="font-semibold">about {fileSize(estimate.bytes)}</span>
          </p>
          <p className="mt-0.5 text-sm text-muted">
            {estimate.width} × {estimate.height} at {formatFps(estimate.fps)}
            {estimate.measured ? ", from exports timed on this computer." : ". A first guess: it gets closer after a few exports on this computer."}
          </p>
        </>
      ) : (
        <p className="text-sm text-muted">Working out how long it takes on this computer…</p>
      )}
    </div>
  );
}

// --- the cover picture -------------------------------------------------------------------------------------------

function CoverMaker({ clipId, doc, playhead, hasCaptions }: { clipId: number; doc: Doc; playhead: number; hasCaptions: boolean }) {
  const [t, setT] = useState(() => Math.min(playhead, Math.max(0, doc.duration - 0.05)));
  const [title, setTitle] = useState("");
  const [hideCaptions, setHideCaptions] = useState(true);
  const [job, setJob] = useState<ExportOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const stop = useRef<AbortController | null>(null);
  useEffect(() => () => stop.current?.abort(), []);

  const make = async () => {
    stop.current?.abort();
    const ctl = new AbortController();
    stop.current = ctl;
    setError(null);
    try {
      const first = await api.cover(clipId, t, title, asApi(doc), hideCaptions);
      setJob(first);
      const done = await watchExport(first.id, setJob, ctl.signal);
      if (done.status === "failed" && done.error) setError(done.error);
    } catch (e) {
      if ((e as Error).name !== "AbortError") setError(toFriendly(e));
    }
  };
  const running = job !== null && isActive(job);
  return (
    <div className="grid gap-5 sm:grid-cols-[1fr_12rem]">
      <div className="flex flex-col gap-4">
        <Slider label="Frame" value={Number(t.toFixed(2))} min={0} max={Math.max(0.05, doc.duration - 0.05)} step={0.04} format={(v) => formatClock(v)} onChange={setT} />
        <Button size="sm" variant="quiet" className="self-start" onClick={() => setT(Math.min(playhead, doc.duration - 0.05))}>
          Use the playhead ({formatClock(playhead)})
        </Button>
        <div>
          <label htmlFor="cover-title" className="mb-1.5 block text-sm font-semibold">Title on it (optional)</label>
          <Input id="cover-title" value={title} maxLength={120} placeholder="Say what the clip is about" onChange={(e) => setTitle(e.target.value)} />
          <p className="mt-1 text-xs text-muted">In the first font and color of your brand kit, when you have one.</p>
        </div>
        {hasCaptions && <Toggle label="Leave the captions off" checked={hideCaptions} onChange={setHideCaptions} />}
        <Button variant="primary" icon={ImageIcon} className="self-start" onClick={() => void make()} busy={running}>
          Make the cover
        </Button>
        {running && job && <ProgressBar size="sm" value={job.progress} label="Making the cover" />}
        {error && <ErrorPanel compact error={error} onAction={() => void make()} />}
      </div>
      <div className="flex flex-col items-center gap-3">
        <div className="flex w-full items-center justify-center overflow-hidden rounded-md border border-line bg-bay" style={{ aspectRatio: `${doc.canvas.width} / ${doc.canvas.height}`, maxHeight: "20rem" }}>
          {job?.status === "done" && job.file_url ? (
            <img src={job.file_url} alt="The cover picture" className="h-full w-full object-contain" />
          ) : (
            <span className="px-3 text-center text-sm text-muted">{running ? "Making it…" : "The cover shows here, drawn the way the export draws the frame."}</span>
          )}
        </div>
        {job?.status === "done" && job.download_url && (
          <AnchorButton href={job.download_url} download size="sm" variant="primary">
            Download cover
          </AnchorButton>
        )}
      </div>
    </div>
  );
}

// --- versions ----------------------------------------------------------------------------------------------------

function useVersionsCount(clipId: number, open: boolean, queue: ExportOut[]): number {
  const [n, setN] = useState(0);
  const key = queue.filter((e) => e.clip_id === clipId).map((e) => `${e.id}:${e.status}`).join(",");
  useEffect(() => {
    if (!open) return;
    api.clipExports(clipId).then((xs) => setN(xs.filter((x) => x.status === "done").length)).catch(() => undefined);
  }, [open, clipId, key]);
  return n;
}

function Versions({ clipId, queue }: { clipId: number; queue: ExportOut[] }) {
  const [list, setList] = useState<ExportOut[] | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const load = () => api.clipExports(clipId).then(setList).catch((e) => setError(toFriendly(e)));
  const key = queue.filter((e) => e.clip_id === clipId).map((e) => `${e.id}:${e.status}`).join(",");
  useEffect(() => void load(), [clipId, key]); // eslint-disable-line react-hooks/exhaustive-deps
  // Progress comes from the live queue; the list itself from the clip's exports.
  const live = useMemo(() => new Map(queue.map((e) => [e.id, e])), [queue]);

  if (error) return <ErrorPanel compact error={error} onAction={() => void load()} />;
  if (!list) return <p className="text-sm text-muted">Loading the versions…</p>;
  const shown = list.filter((e) => e.status !== "failed" || live.has(e.id));
  if (!shown.length) return <p className="text-base text-muted">No exports yet. Each export is kept here as a version you can download again.</p>;
  return (
    <ul className="flex max-h-[22rem] flex-col divide-y divide-line overflow-y-auto">
      {shown.map((row) => {
        const e = live.get(row.id) ?? row;
        return (
          <li key={e.id} className="flex items-center gap-3 py-3">
            <div className="h-14 w-10 shrink-0 overflow-hidden rounded-sm bg-bay">
              {e.poster_url && <img src={e.poster_url} alt="" className="h-full w-full object-cover" />}
            </div>
            <div className="min-w-0 flex-1">
              <p className="flex items-center gap-2 text-sm font-semibold">
                Version {e.version}
                {e.current && (
                  <span className="inline-flex items-center gap-1 rounded-sm bg-raised px-1.5 py-0.5 text-xs font-medium text-ok">
                    <Check aria-hidden size={12} /> On the clips page
                  </span>
                )}
              </p>
              <p className="truncate text-xs text-muted">
                {[cap(e.quality), e.preset_label, e.width && e.height ? `${e.width} × ${e.height}` : null, e.size_bytes ? fileSize(e.size_bytes) : null, when(e.finished_at ?? e.created_at)]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {isActive(e) && (
                <div className="mt-1.5 max-w-xs">
                  <ProgressBar size="sm" value={e.progress} label={e.status === "queued" ? "Waiting its turn" : `Exporting${e.eta_seconds ? `, ${aboutTime(e.eta_seconds)} left` : ""}`} />
                </div>
              )}
              {e.status === "failed" && e.error && <p className="mt-1 text-xs text-danger">{e.error.title}</p>}
            </div>
            {isActive(e) ? (
              <IconButton size="sm" label="Stop this export" icon={X} onClick={() => void api.cancelExport(e.id).then(load)} />
            ) : (
              e.status === "done" && (
                <div className="flex shrink-0 items-center gap-1">
                  {e.download_url && (
                    <AnchorButton href={e.download_url} download size="sm">
                      Download
                    </AnchorButton>
                  )}
                  <IconButton
                    size="sm"
                    label={e.current ? "The clips page shows this version, so it stays" : `Delete version ${e.version}`}
                    icon={Trash2}
                    disabled={e.current}
                    onClick={() => void api.deleteExport(e.id).then(setList).catch((x) => toast(toFriendly(x).title))}
                  />
                </div>
              )
            )}
          </li>
        );
      })}
    </ul>
  );
}

function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function when(t: number): string {
  const d = new Date(t * 1000);
  const today = new Date();
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === today.toDateString() ? time : `${d.toLocaleDateString([], { month: "short", day: "numeric" })}, ${time}`;
}
