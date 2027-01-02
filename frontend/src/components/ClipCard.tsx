import { useCallback, useEffect, useRef, useState } from "react";
import { Captions, Check, Copy, Download, MessageSquareText, MoreHorizontal, Pencil, Play, Send, ThumbsDown, ThumbsUp, Trash2 } from "lucide-react";
import { api, toFriendly, type ClipOut, type ExportOut, type Speaker } from "../api/client";
import { useExportChanges } from "../hooks/useExports";
import { CATEGORY_LABELS, formatDuration } from "../format";
import { AnchorButton, Button, ErrorPanel, IconButton, LinkButton, Menu, Spinner, toast, type MenuItem } from "../ui";
import { PostTextDialog } from "./PostText";
import { SpeakerDots } from "./Speakers";
import { WhyDialog } from "./WhyClip";
import { navigate } from "../router";
import { onPhone } from "../phone/mode";

const WHERE: Record<string, string> = { youtube: "YouTube", instagram: "Instagram", facebook: "Facebook", tiktok: "TikTok" };
const GONE_OUT = new Set(["posted", "uploaded_private", "scheduled", "sent_to_drafts", "posted_manual"]);

/** "Posted on YouTube · Sending to Instagram": where this clip went (brief section 8). */
function PostMarks({ posts }: { posts: ClipOut["posts"] }) {
  if (!posts?.length) return null;
  const out = posts.filter((p) => GONE_OUT.has(p.state)).map((p) => WHERE[p.platform]);
  const planned = posts.filter((p) => p.state === "planned").map((p) => WHERE[p.platform]);
  const going = posts.filter((p) => !GONE_OUT.has(p.state) && p.state !== "planned").map((p) => WHERE[p.platform]);
  const parts = [
    out.length > 0 && `Posted on ${out.join(", ")}`,
    going.length > 0 && `On its way to ${going.join(", ")}`,
    planned.length > 0 && `Planned for ${planned.join(", ")}`,
  ].filter(Boolean);
  return (
    <p className="mt-1 flex items-center gap-1.5 text-sm text-muted">
      <Send aria-hidden size={14} className="shrink-0" />
      <span>{parts.join(" · ")}</span>
    </p>
  );
}

const PLAY_EVENT = "cm-play";

/** Only one clip plays at a time. */
function announcePlay(el: HTMLVideoElement) {
  window.dispatchEvent(new CustomEvent(PLAY_EVENT, { detail: el }));
}

const ASPECT: Record<string, string> = { "9:16": "aspect-[9/16]", "1:1": "aspect-square", "4:5": "aspect-[4/5]", "16:9": "aspect-video" };
/** Width of the big preview of the best clip, by shape, so every shape is about the same height. */
const FEATURE_W: Record<string, string> = { "9:16": "sm:w-64 lg:w-72", "1:1": "sm:w-80 lg:w-96", "4:5": "sm:w-72 lg:w-80", "16:9": "sm:w-[26rem] lg:w-[34rem]" };

/** How strong a moment is, out of 100, as a short bar and the number. */
export function ScoreMeter({ score, large = false }: { score: number; large?: boolean }) {
  const v = Math.max(0, Math.min(100, Math.round(score)));
  return (
    <span className="inline-flex items-center gap-2" title="How strong this moment is, out of 100">
      <span
        role="meter"
        aria-label="Score"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={v}
        className={`relative overflow-hidden rounded-full bg-raised ${large ? "h-2 w-24" : "h-1.5 w-12"}`}
      >
        <span className="absolute inset-y-0 left-0 rounded-full bg-amber" style={{ width: `${v}%` }} />
      </span>
      <span className={`tabular font-semibold text-paper ${large ? "text-base" : ""}`}>{v}</span>
    </span>
  );
}

export default function ClipCard({
  clip,
  selected,
  onSelect,
  onDelete,
  feature = false,
  waitingLabel,
  speakers = [],
}: {
  clip: ClipOut;
  /** The project's voices, when more than one was told apart. */
  speakers?: Speaker[];
  selected: boolean;
  onSelect: (on: boolean) => void;
  onDelete?: () => void;
  /** The best clip: a bigger preview with the details beside it. */
  feature?: boolean;
  waitingLabel?: string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  // An export of this clip just landed: the picture settles into place with a check mark, once.
  const [landed, setLanded] = useState<number | null>(null);
  const onExport = useCallback((e: ExportOut) => {
    if (e.kind === "export" && e.clip_id === clip.id && e.status === "done") setLanded(e.id);
  }, [clip.id]);
  useExportChanges(onExport);
  useEffect(() => {
    if (landed === null) return;
    const t = setTimeout(() => setLanded(null), 2600);
    return () => clearTimeout(t);
  }, [landed]);
  const [withSound, setWithSound] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [postText, setPostText] = useState(false);
  const [why, setWhy] = useState(false);

  useEffect(() => {
    const onOther = (e: Event) => {
      const el = (e as CustomEvent).detail;
      if (el !== video.current && video.current && !video.current.paused) {
        video.current.pause();
        setWithSound(false);
      }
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
  const title = clip.title || `Clip ${clip.rank}`;

  const canPost = !onPhone(); // posting is on the computer only
  const more: MenuItem[] = [
    ...(canPost && !feature ? [{ label: "Post…", icon: Send, onSelect: () => navigate(`/clip/${clip.id}/post`) }] : []),
    { label: "Post text…", icon: MessageSquareText, onSelect: () => setPostText(true) },
    ...(clip.srt_url ? [{ label: "Download captions file", icon: Captions, onSelect: () => (window.location.href = clip.srt_url!) }] : []),
    {
      label: "Copy title",
      icon: Copy,
      onSelect: () =>
        void navigator.clipboard
          .writeText(title)
          .then(() => toast("Title copied"))
          .catch(() => toast("Couldn't copy. Select the title and copy it instead.")),
    },
    ...(onDelete ? [{ label: "Delete clip", icon: Trash2, danger: true, onSelect: onDelete }] : []),
  ];

  const frame = (
    <div
      key={landed ?? "frame"}
      className={`relative w-full overflow-hidden rounded-lg bg-black ${ASPECT[clip.shape] ?? "aspect-[9/16]"} ${feature ? "" : "max-h-[30rem]"} ${
        selected ? "outline-2 outline-offset-2 outline-amber" : ""
      } ${landed !== null ? "cm-settle" : ""}`}
    >
      {landed !== null && (
        <span role="status" className="cm-pop absolute right-2 top-2 z-10 flex h-8 w-8 items-center justify-center rounded-full bg-ok text-bay shadow-float">
          <Check aria-hidden size={18} strokeWidth={3} />
          <span className="sr-only">Exported</span>
        </span>
      )}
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
            aria-label={`Preview of ${title}`}
          />
          {!withSound && (
            <button
              type="button"
              onClick={playWithSound}
              onMouseEnter={preview}
              onMouseLeave={stopPreview}
              onFocus={preview}
              onBlur={stopPreview}
              className="absolute inset-0 flex items-center justify-center rounded-lg focus-visible:-outline-offset-4"
              aria-label={`Play ${title} with sound`}
            >
              <span
                className={`flex items-center justify-center rounded-full bg-black/60 text-white transition-opacity duration-150 ${feature ? "h-16 w-16" : "h-12 w-12"} ${
                  playing ? "opacity-0" : "opacity-100"
                }`}
              >
                <Play aria-hidden size={feature ? 28 : 22} fill="currentColor" strokeWidth={0} className="translate-x-px" />
              </span>
            </button>
          )}
          <label className="absolute left-2.5 top-2.5 flex h-8 w-8 cursor-pointer items-center justify-center rounded-md bg-black/60 pointer-coarse:h-11 pointer-coarse:w-11">
            <input type="checkbox" checked={selected} onChange={(e) => onSelect(e.target.checked)} className="h-4 w-4 accent-amber-fill" />
            <span className="sr-only">Select {title}</span>
          </label>
          <span className="tabular pointer-events-none absolute bottom-2.5 right-2.5 rounded-sm bg-black/60 px-1.5 py-0.5 text-sm font-semibold text-white">
            {formatDuration(length)}
          </span>
        </>
      ) : clip.status === "failed" ? (
        <div className="flex h-full items-center justify-center p-4 text-center text-base text-white">This clip didn't finish</div>
      ) : (
        <div className="cm-skeleton flex h-full items-center justify-center p-4 text-paper">
          <Spinner label={clip.status === "rendering" ? "Making this clip" : waitingLabel ?? "Waiting its turn"} />
        </div>
      )}
    </div>
  );

  const actions = ready ? (
    <div className="flex flex-wrap items-center gap-2">
      <LinkButton href={`/clip/${clip.id}`} variant={feature ? "primary" : "secondary"} size={feature ? "md" : "sm"} icon={Pencil} className={feature ? "" : "flex-1"}>
        Edit
      </LinkButton>
      {feature ? (
        <>
          <AnchorButton href={clip.download_url!} download={clip.file_name ?? undefined} icon={Download}>
            Download
          </AnchorButton>
          {canPost && (
            <LinkButton href={`/clip/${clip.id}/post`} variant="secondary" icon={Send}>
              Post
            </LinkButton>
          )}
        </>
      ) : (
        <AnchorButton href={clip.download_url!} download={clip.file_name ?? undefined} size="sm" iconOnly icon={Download} aria-label={`Download ${title}`} title="Download" />
      )}
      <Menu align="end" items={more} trigger={(p) => <IconButton {...p} label={`More for ${title}`} icon={MoreHorizontal} size={feature ? "md" : "sm"} />} />
    </div>
  ) : clip.status === "failed" ? (
    <Button variant="primary" busy={retrying} onClick={retry} className="w-full">
      Try again
    </Button>
  ) : null;

  const whyButton = clip.status !== "failed" && (
    <div className={`flex items-center gap-1 ${feature ? "mt-3" : "mt-1.5"}`}>
      <button
        type="button"
        onClick={() => setWhy(true)}
        className={`mr-auto font-semibold text-amber-text underline-offset-4 hover:underline ${feature ? "text-base" : "text-sm pointer-coarse:py-2"}`}
        aria-label={`Why this clip: ${title}`}
      >
        Why this clip
      </button>
      <Thumbs clipId={clip.id} rating={clip.rating ?? 0} title={title} />
    </div>
  );

  const failure = clip.status === "failed" && clip.error && (
    <div className="mt-3">
      <ErrorPanel compact error={clip.error} onAction={() => void retry()} />
    </div>
  );

  if (feature) {
    return (
      <article aria-labelledby={titleId} className="flex flex-col gap-6 sm:flex-row sm:items-start">
        <div className={`mx-auto w-full max-w-72 shrink-0 sm:mx-0 sm:max-w-none ${FEATURE_W[clip.shape] ?? FEATURE_W["9:16"]}`}>{frame}</div>
        <div className="min-w-0 flex-1 sm:py-2">
          <h2 id={titleId} className="font-display text-2xl font-semibold sm:text-3xl">
            {title}
          </h2>
          <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-base text-muted">
            <span className="font-semibold text-amber-text">Best clip</span>
            <ScoreMeter score={clip.score} large />
            <span className="tabular">{formatDuration(length)}</span>
            {clip.category && <span>{CATEGORY_LABELS[clip.category] ?? clip.category}</span>}
            <SpeakerDots shares={clip.speakers ?? []} speakers={speakers} />
          </div>
          <PostMarks posts={clip.posts} />
          {clip.reason && <p className="mt-4 max-w-prose text-lg">{clip.reason}</p>}
          {whyButton}
          {failure}
          <div className="mt-6">{actions}</div>
        </div>
        {postText && <PostTextDialog clipId={clip.id} open onClose={() => setPostText(false)} />}
        {why && <WhyDialog clip={clip} open onClose={() => setWhy(false)} />}
      </article>
    );
  }

  return (
    <article aria-labelledby={titleId} className="flex flex-col">
      {frame}
      <div className="flex flex-1 flex-col pt-3">
        <h3 id={titleId} className="line-clamp-2 text-base font-semibold">
          {title}
        </h3>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
          <ScoreMeter score={clip.score} />
          {clip.category && <span>{CATEGORY_LABELS[clip.category] ?? clip.category}</span>}
        </div>
        {(clip.speakers ?? []).length > 0 && speakers.length > 1 && (
          <div className="mt-1 flex min-w-0 text-sm text-muted">
            <SpeakerDots shares={clip.speakers ?? []} speakers={speakers} />
          </div>
        )}
        <PostMarks posts={clip.posts} />
        {clip.reason && <p className="mt-2 line-clamp-3 text-sm text-muted">{clip.reason}</p>}
        {whyButton}
        {failure}
        <div className="mt-auto pt-3">{actions}</div>
      </div>
      {postText && <PostTextDialog clipId={clip.id} open onClose={() => setPostText(false)} />}
      {why && <WhyDialog clip={clip} open onClose={() => setWhy(false)} />}
    </article>
  );
}

/** Thumbs up or down: only teaches the ranking what this person likes (brief section 6.4). */
function Thumbs({ clipId, rating, title }: { clipId: number; rating: number; title: string }) {
  const [value, setValue] = useState(rating);
  useEffect(() => setValue(rating), [rating]);
  const set = (v: number) => {
    const next = value === v ? 0 : v;
    const before = value;
    setValue(next);
    api.rateClip(clipId, next).catch((e) => {
      setValue(before);
      toast(toFriendly(e).title);
    });
  };
  return (
    <>
      <IconButton size="sm" icon={ThumbsUp} label={`More like this: ${title}`} pressed={value === 1} onClick={() => set(1)} />
      <IconButton size="sm" icon={ThumbsDown} label={`Fewer like this: ${title}`} pressed={value === -1} onClick={() => set(-1)} />
    </>
  );
}
