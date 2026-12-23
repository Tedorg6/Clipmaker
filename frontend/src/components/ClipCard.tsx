import { useEffect, useRef, useState } from "react";
import { api, toFriendly, type ClipOut } from "../api/client";
import { CATEGORY_LABELS, formatDuration } from "../format";
import { Link } from "../router";
import { Button, ErrorPanel, Spinner, toast } from "./ui";

const PLAY_EVENT = "cm-play";

/** Only one clip plays at a time. */
function announcePlay(el: HTMLVideoElement) {
  window.dispatchEvent(new CustomEvent(PLAY_EVENT, { detail: el }));
}

const ASPECT: Record<string, string> = { "9:16": "aspect-[9/16]", "1:1": "aspect-square", "4:5": "aspect-[4/5]", "16:9": "aspect-video" };

export default function ClipCard({
  clip,
  selected,
  onSelect,
  waitingLabel,
}: {
  clip: ClipOut;
  selected: boolean;
  onSelect: (on: boolean) => void;
  waitingLabel?: string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [withSound, setWithSound] = useState(false);
  const [retrying, setRetrying] = useState(false);

  useEffect(() => {
    const onOther = (e: Event) => {
      const el = (e as CustomEvent).detail;
      if (el !== video.current && video.current && !video.current.paused) video.current.pause();
    };
    window.addEventListener(PLAY_EVENT, onOther);
    return () => window.removeEventListener(PLAY_EVENT, onOther);
  }, []);

  const preview = () => {
    const v = video.current;
    if (!v || withSound) return;
    v.muted = true;
    announcePlay(v);
    void v.play().catch(() => undefined);
  };
  const stopPreview = () => {
    const v = video.current;
    if (!v || withSound) return;
    v.pause();
    v.currentTime = 0;
  };
  const playWithSound = () => {
    const v = video.current;
    if (!v) return;
    if (withSound && !v.paused) {
      v.pause();
      return;
    }
    setWithSound(true);
    v.muted = false;
    announcePlay(v);
    void v.play().catch(() => undefined);
  };

  const retry = async () => {
    setRetrying(true);
    try {
      await api.renderClip(clip.id);
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setRetrying(false);
    }
  };

  const length = clip.end - clip.start;
  const ready = clip.status === "done" && clip.video_url;
  const titleId = `clip-title-${clip.id}`;

  return (
    <article aria-labelledby={titleId} className={`flex flex-col overflow-hidden rounded-3xl border bg-surface ${selected ? "border-accent-strong ring-2 ring-accent" : "border-line"}`}>
      <div className={`relative w-full bg-black ${ASPECT[clip.shape] ?? "aspect-[9/16]"} max-h-[34rem]`}>
        {ready ? (
          <>
            <video
              ref={video}
              src={clip.video_url!}
              poster={clip.poster_url ?? undefined}
              preload="metadata"
              playsInline
              loop={!withSound}
              controls={withSound}
              onMouseEnter={preview}
              onMouseLeave={stopPreview}
              onFocus={preview}
              onBlur={stopPreview}
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
              onEnded={() => setWithSound(false)}
              className="h-full w-full object-contain"
              aria-label={`Preview of ${clip.title}`}
            />
            {!withSound && (
              <button
                type="button"
                onClick={playWithSound}
                className="absolute inset-0 flex items-center justify-center"
                aria-label={`Play ${clip.title} with sound`}
              >
                <span className={`flex h-16 w-16 items-center justify-center rounded-full bg-black/55 text-white transition-opacity ${playing ? "opacity-0" : "opacity-100"}`}>
                  <svg aria-hidden width="28" height="28" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M8 5v14l11-7z" />
                  </svg>
                </span>
              </button>
            )}
          </>
        ) : clip.status === "failed" ? (
          <div className="flex h-full items-center justify-center p-4 text-center text-white/80">This clip didn't finish</div>
        ) : (
          <div className="cm-skeleton flex h-full items-center justify-center text-ink">
            <Spinner label={clip.status === "rendering" ? "Making this clip…" : waitingLabel ?? "Waiting its turn…"} />
          </div>
        )}
        {ready && (
          <label className="absolute left-3 top-3 flex items-center gap-2 rounded-xl bg-black/55 px-2.5 py-1.5 text-sm text-white">
            <input type="checkbox" checked={selected} onChange={(e) => onSelect(e.target.checked)} className="h-4 w-4" />
            <span className="sr-only">Select {clip.title}</span>
            <span aria-hidden>Select</span>
          </label>
        )}
        <span className="absolute right-3 top-3 rounded-xl bg-black/55 px-2.5 py-1 text-sm font-semibold text-white">#{clip.rank}</span>
      </div>
      <div className="flex flex-1 flex-col p-4">
        <h3 id={titleId} className="line-clamp-2 text-lg font-semibold leading-snug">
          {clip.title || `Clip ${clip.rank}`}
        </h3>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
          <span>{formatDuration(length)}</span>
          <span title="How strong this moment is, out of 100">Score {Math.round(clip.score)}</span>
          {clip.category && <span className="rounded-lg bg-surface-2 px-2 py-0.5 text-ink">{CATEGORY_LABELS[clip.category] ?? clip.category}</span>}
        </p>
        {clip.reason && <p className="mt-2 text-sm">{clip.reason}</p>}
        {clip.status === "failed" && clip.error && (
          <div className="mt-3">
            <ErrorPanel compact error={clip.error} onAction={() => void retry()} />
          </div>
        )}
        <div className="mt-auto flex gap-2 pt-4">
          {ready ? (
            <>
              <a
                href={clip.download_url!}
                download={clip.file_name ?? undefined}
                className="inline-flex flex-1 items-center justify-center rounded-xl bg-accent px-4 py-2.5 font-semibold text-accent-ink hover:bg-accent-strong"
              >
                Download
              </a>
              <Link href={`/clip/${clip.id}`} className="inline-flex flex-1 items-center justify-center rounded-xl border border-line px-4 py-2.5 font-medium hover:bg-surface-2">
                Edit
              </Link>
            </>
          ) : clip.status === "failed" ? (
            <Button variant="primary" busy={retrying} onClick={retry} className="flex-1">
              Try again
            </Button>
          ) : null}
        </div>
      </div>
    </article>
  );
}
