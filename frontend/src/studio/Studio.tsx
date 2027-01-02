// The editor ("Studio"): a top bar, a tool rail with drawers, the preview, the inspector and the timeline.
// The clip is a timeline document (backend/timeline/document.py); every change is undoable and saved on
// its own a moment later. Export renders the saved document into the clip's video file.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Captions, CircleHelp, Clapperboard, Copy, Crop, Download as DownloadIcon, FileText, History as HistoryIcon, Music, Palette, Redo2, Scissors, SlidersHorizontal, Smile, Sparkles, Stamp, Trash2, Type, Undo2, Wand2, X, ZoomIn, ZoomOut, Maximize2, type LucideIcon } from "lucide-react";
import { api, ApiError, toFriendly, type BuiltinSound, type CaptionLayout, type ClipOut, type FriendlyError, type ProjectDetail, type RegistryEntry, type SwearOut, type TimelineOut } from "../api/client";
import { useMedia } from "../hooks/useMedia";
import { useProject } from "../hooks/useProject";
import { changedAt, Link } from "../router";
import { AnchorButton, Button, Dialog, EmptyState, ErrorPanel, IconButton, LinkButton, Menu, Notice, ProgressBar, Segmented, Spinner, toast } from "../ui";
import { clearUnsaved, readUnsaved, startAutosave, type Autosave } from "./autosave";
import { asApi, audioTracks, captionsTrack, itemDuration, mainTrack, SHAPES, speaks, type AudioItem, type Doc, type OverlayTrack, type VideoItem } from "./doc";
import { framingOf, layoutFor, mediaOf, needsServer, seedKey, usePlans } from "./framing";
import History from "./History";
import Inspector from "./Inspector";
import { CANT_SPLIT, deleteSelected, isTyping, modKey, splitAtPlayhead, useShortcuts, zoomTimeline } from "./keys";
import { buildCommands, type Drawer } from "./commands";
import { CommandPalette } from "./CommandPalette";
import { useSpeedMeter } from "./speed-meter";
import { ShortcutsDialog, Tour, tourSeen } from "./Help";
import { duplicateItem, newId, relayout } from "./ops";
import Preview from "./Preview";
import type { PreviewEngine } from "./preview/engine";
import { builtinSounds, useSoundInfo, useStrip, useWave, useWords, wordEdges } from "./sources";
import { createEditorStore, redo, rememberMode, shownDoc, undo, useEditor, useHistory, type EditorStore } from "./store";
import { onPhone } from "../phone/mode";
import Timeline, { TIMELINE_MIN } from "./Timeline";
import { stickerIndex } from "./assets";
import { duplicateLayer, isLayer } from "./overlay-ops";
import type { Env } from "./overlay-draw";
import EffectsDrawer from "./EffectsDrawer";
import LookDrawer from "./LookDrawer";
import StickersDrawer from "./StickersDrawer";
import TextDrawer from "./TextDrawer";
import TranscriptDrawer from "./TranscriptDrawer";
import ExportPanel from "./ExportPanel";
import TemplatesDrawer from "./TemplatesDrawer";
import { ExportQueue } from "../components/ExportQueue";
import AudioDrawer from "./AudioDrawer";
import { isInset } from "./motion-ops";
import MediaDrawer from "./MediaDrawer";
import SmartDrawer from "./SmartDrawer";
import { formatClock } from "./geometry";
import { useLibrary } from "./library";
import { isSound, timelineBeats } from "./sound-ops";
import type { Segment } from "./audio";
import { CAPTION_HIGHLIGHT_DEFAULT, CAPTION_TEXT_DEFAULT } from "../content/colors";
import { TEST_HOOKS } from "./test-hooks";

type Tool = "media" | "text" | "stickers" | "look" | "effects" | "audio" | "words" | "smart" | "templates" | "history";
const DRAWERS: { id: Tool; label: string; icon: LucideIcon }[] = [
  { id: "media", label: "Media", icon: Clapperboard },
  { id: "text", label: "Text", icon: Type },
  { id: "stickers", label: "Stickers", icon: Smile },
  { id: "look", label: "Look", icon: Palette },
  { id: "effects", label: "Effects", icon: Sparkles },
  { id: "audio", label: "Audio", icon: Music },
  { id: "words", label: "Words", icon: FileText },
  { id: "smart", label: "Smart", icon: Wand2 },
  { id: "templates", label: "Templates", icon: Stamp },
];
const TOOL_LABEL: Record<Tool, string> = { media: "Media", text: "Text", stickers: "Stickers", look: "Look", effects: "Effects", audio: "Audio", words: "Words", smart: "Smart tools", templates: "Templates", history: "History" };
const TL_KEY = "clipmaker-timeline-height";

function Page({ children }: { children: ReactNode }) {
  return <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">{children}</div>;
}

export default function Studio({ id }: { id: number }) {
  const [openedAt] = useState(() => changedAt); // the click that opened it, or the page load
  const [data, setData] = useState<{ clip: ClipOut; timeline: TimelineOut } | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [gone, setGone] = useState(false);
  const load = useCallback(() => {
    setError(null);
    Promise.all([api.clip(id), api.timeline(id)])
      .then(([clip, timeline]) => setData({ clip, timeline }))
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) setGone(true);
        else setError(toFriendly(e));
      });
  }, [id]);
  useEffect(load, [load]);

  if (gone) {
    return (
      <Page>
        <EmptyState page title="This clip doesn't exist anymore." action={<LinkButton href="/library">Go to the library</LinkButton>}>
          It may have been deleted.
        </EmptyState>
      </Page>
    );
  }
  if (!data) return <Page>{error ? <ErrorPanel error={error} onAction={(a) => (a === "back" ? history.back() : load())} /> : <Spinner label="Opening the editor" />}</Page>;
  return <StudioProject key={data.clip.id} clip={data.clip} timeline={data.timeline} openedAt={openedAt} />;
}

function StudioProject({ clip, timeline, openedAt }: { clip: ClipOut; timeline: TimelineOut; openedAt: number }) {
  const { project, gone } = useProject(clip.project_id);
  if (gone) {
    return (
      <Page>
        <EmptyState page title="This video isn't in your library anymore." action={<LinkButton href="/">Start a new one</LinkButton>} />
      </Page>
    );
  }
  if (!project) return <Page><Spinner label="Opening the editor" /></Page>;
  if (!project.preview_url || !project.media) {
    return (
      <Page>
        <EmptyState page title="The preview of this video is missing." action={<LinkButton href={`/project/${project.id}`}>Back to the clips</LinkButton>}>
          The editor needs it to show the clip. Opening the video again from the library makes it again.
        </EmptyState>
      </Page>
    );
  }
  return <StudioBody clip={clip} timeline={timeline} project={project} openedAt={openedAt} />;
}

function StudioBody({ clip, timeline, project, openedAt }: { clip: ClipOut; timeline: TimelineOut; project: ProjectDetail; openedAt: number }) {
  const media = project.media!;
  // A short, wide window (a phone on its side, or 200% zoom on a laptop) gets the compact layout, with the
  // preview beside the timeline instead of above it.
  const short = useMedia("(orientation: landscape) and (max-height: 560px)");
  const wide = useMedia("(min-width: 768px)") && !short;
  const roomy = useMedia("(min-width: 1024px)");
  const [winH, setWinH] = useState(() => window.innerHeight);
  useEffect(() => {
    const onResize = () => setWinH(window.innerHeight);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const store = useMemo(() => createEditorStore(clip.id, timeline.document as Doc, timeline.version, clip.title), [clip.id, timeline]); // eslint-disable-line react-hooks/exhaustive-deps
  if (TEST_HOOKS) (window as unknown as { __store?: EditorStore }).__store = store;
  const doc = useEditor(store, (s) => s.doc);
  const shown = useEditor(store, shownDoc);
  const mode = useEditor(store, (s) => s.mode);
  const selection = useEditor(store, (s) => s.selection);
  const advanced = wide && mode === "advanced";
  const [engine, setEngine] = useState<PreviewEngine | null>(null);
  const hasSpeech = project.has_transcript && !project.no_speech;

  // --- saving, and changes that didn't get saved last time ----------------------------------------------------
  const [restored, setRestored] = useState<"none" | "back" | "offer">("none");
  const unsaved = useMemo(() => readUnsaved(clip.id), [clip.id]);
  const restoredOnce = useRef(false);
  useEffect(() => {
    if (restoredOnce.current || !unsaved) return;
    restoredOnce.current = true;
    // Saved after all (by the last save as the page closed): nothing to bring back.
    if (JSON.stringify(unsaved.doc) === JSON.stringify(timeline.document)) return clearUnsaved(clip.id);
    if (unsaved.base === timeline.version) {
      store.getState().edit("Brought back changes that weren't saved", (d) => Object.assign(d, structuredClone(unsaved.doc)));
      setRestored("back");
    } else setRestored("offer");
  }, [store, unsaved, timeline, clip.id]);
  const autoRef = useRef<Autosave | null>(null);
  useEffect(() => {
    const a = startAutosave(store, (m) => toast(m));
    autoRef.current = a;
    return () => {
      autoRef.current = null;
      void a.flush().finally(() => a.stop());
    };
  }, [store]);
  const flush = useCallback(() => autoRef.current?.flush() ?? Promise.resolve(false), []);
  const save = useEditor(store, (s) => s.save);
  const title = useEditor(store, (s) => s.title);
  useEffect(() => {
    if (title === clip.title) return;
    const timer = setTimeout(() => {
      api.editClip(clip.id, { title: title.trim() || clip.title }).catch(() => toast("Couldn't rename the clip. Is ClipMaker still running?"));
    }, 700);
    return () => clearTimeout(timer);
  }, [title, clip.id, clip.title]);

  // --- what the editor draws from ----------------------------------------------------------------------------------
  const seed = useMemo(() => {
    const first = mainTrack(timeline.document as Doc).items[0];
    const plan = clip.crop_path;
    if (!plan || !first) return null;
    const d = timeline.document as Doc;
    const mode = framingOf(first.layout);
    const same = Math.abs((plan.clip_start ?? 0) - first.sourceIn) < 0.01 && clip.framing_mode === mode && needsServer(mode)
      && Math.abs(plan.crop_w / plan.crop_h - d.canvas.width / d.canvas.height) < 0.02;
    const key = seedKey(d);
    return same && key ? { plan, key } : null;
  }, [clip, timeline]);
  const lib = useLibrary(project.id);
  const plans = usePlans(clip.id, doc, media, seed, lib.videos);
  const wave = useWave(project);
  const strip = useStrip(project);
  const words = useWords(project, doc);
  const edges = useMemo(() => wordEdges(doc, words?.words ?? []), [doc, words]);
  // What the editor offers (transitions, animations, fonts, stickers). Entries whose preview doesn't match the
  // export closely enough are marked hidden by the server and left out.
  const [registry, setRegistry] = useState<RegistryEntry[]>([]);
  useEffect(() => {
    api.registry().then((r) => setRegistry(r.filter((e) => !e.hidden))).catch(() => undefined);
  }, []);
  const transitions = useMemo(() => registry.filter((e) => e.kind === "transition"), [registry]);
  const stickers = useMemo(() => registry.filter((e) => e.kind === "sticker"), [registry]);
  // An inset's box takes its shape from the video it plays (the original's size, not the light copy's).
  const sizeRef = useRef({ doc, videos: lib.videos });
  sizeRef.current = { doc, videos: lib.videos };
  const durationOf = useCallback((it: VideoItem) => mediaOf(sizeRef.current.doc, it, media, sizeRef.current.videos).duration, [media]);
  const env = useMemo<Env>(() => ({
    fonts: registry.filter((e) => e.kind === "font"),
    stickers: stickerIndex(registry),
    mediaSize: (it) => {
      const m = mediaOf(sizeRef.current.doc, it, media, sizeRef.current.videos);
      return [m.width, m.height];
    },
  }), [registry, media]);

  // Captions laid out by the server, exactly as the export will draw them, for what the preview shows.
  const [captions, setCaptions] = useState<CaptionLayout | null>(null);
  const captionKey = useMemo(
    () => JSON.stringify([shown.canvas.width, shown.canvas.height, captionsTrack(shown), mainTrack(shown).items.map((i) => [i.start, i.sourceIn, i.sourceOut, i.speed, speaks(i)])]),
    [shown],
  );
  useEffect(() => {
    if (!hasSpeech) return;
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      api.timelineCaptions(clip.id, shownDoc(store.getState()), ctl.signal).then(setCaptions).catch(() => undefined);
    }, 120);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [captionKey, hasSpeech, clip.id, store]);

  // The second caption language, as text layers the server makes exactly as the export adds them.
  const [translation, setTranslation] = useState<OverlayTrack | null>(null);
  const translationKey = useMemo(() => {
    const tr = captionsTrack(shown)?.translation;
    return tr && tr.onScreen && tr.lines.some((l) => l.text.trim()) ? JSON.stringify([tr, shown.canvas.width, shown.canvas.height, shown.duration, mainTrack(shown).items.map((i) => [i.start, i.sourceIn, i.sourceOut, i.speed, speaks(i)])]) : "";
  }, [shown]);
  useEffect(() => {
    if (!translationKey || !hasSpeech) {
      setTranslation(null);
      return;
    }
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      api.translationLayers(clip.id, shownDoc(store.getState()), ctl.signal)
        .then((r) => setTranslation({ kind: "overlay", id: "translation-track", name: "Second language", hidden: false, locked: true, items: r.items as OverlayTrack["items"] }))
        .catch(() => undefined);
    }, 150);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [translationKey, hasSpeech, clip.id, store]);

  // --- music and sounds ---------------------------------------------------------------------------------------------
  const soundInfos = useSoundInfo(doc, wave, media.duration);
  const [builtins, setBuiltins] = useState<BuiltinSound[]>([]);
  useEffect(() => void builtinSounds().then(setBuiltins), []);
  const soundName = useCallback((it: AudioItem) => {
    const a = doc.assets[it.assetId];
    if (!a || a.source === "project") return `Sound from ${formatClock(it.sourceIn)} in the video`;
    if (a.source === "library") return lib.sounds.find((x) => x.id === a.libraryId)?.name ?? "Imported sound";
    return builtins.find((b) => `sound:${b.name}` === a.name)?.label ?? "Sound";
  }, [doc.assets, lib.sounds, builtins]);
  // Where the music's beats fall: edges snap to them.
  useEffect(() => {
    store.getState().set({ beats: timelineBeats(doc, (id) => soundInfos.get(id)?.beats) });
  }, [doc, soundInfos, store]);
  // When people talk, worked out by the server as the export does: music marked to get quieter follows it.
  const [speech, setSpeech] = useState<Segment[]>([]);
  const speechKey = useMemo(() => JSON.stringify([
    mainTrack(shown).muted, mainTrack(shown).items.map((i) => [i.start, i.sourceIn, i.sourceOut, i.speed, i.muted, speaks(i)]),
    audioTracks(shown).filter((t) => t.role === "voice").map((t) => [t.muted, t.hidden, t.items.map((i) => [i.start, i.sourceIn, i.sourceOut, i.speed, i.muted])]),
  ]), [shown]);
  const needsSpeech = hasSpeech && audioTracks(shown).some((t) => t.items.some((i) => i.duck.enabled));
  useEffect(() => {
    if (!needsSpeech) return;
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      api.timelineSpeech(clip.id, asApi(shownDoc(store.getState())), ctl.signal).then((r) => setSpeech(r.segments as Segment[])).catch(() => undefined);
    }, 150);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [speechKey, needsSpeech, clip.id, store]);
  useEffect(() => engine?.setSpeech(speech), [engine, speech]);
  // Swear words heard in the edit, and what this clip does with them (brief section 6.5), for the preview's sound
  // and the Smart tools list.
  const [swears, setSwears] = useState<SwearOut | null>(null);
  const swearKey = useMemo(() => JSON.stringify([
    mainTrack(shown).items.map((i) => [i.start, i.sourceIn, i.sourceOut, i.speed, speaks(i)]), shown.clean,
    shown.tracks.find((t) => t.kind === "captions"),
  ]), [shown]);
  useEffect(() => {
    if (!hasSpeech) return;
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      api.timelineSwears(clip.id, asApi(shownDoc(store.getState())), ctl.signal).then(setSwears).catch(() => undefined);
    }, 200);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [swearKey, hasSpeech, clip.id, store]);
  useEffect(() => engine?.setSwears((swears?.spans ?? []) as [number, number][], swears?.audio ?? "leave"), [engine, swears]);

  // --- keyboard ------------------------------------------------------------------------------------------------------
  const cantSplit = useCallback(() => toast(CANT_SPLIT), []);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const showShortcuts = useCallback(() => setShortcutsOpen(true), []);
  useShortcuts(store, engine, cantSplit, showShortcuts);
  useSpeedMeter(store, engine, openedAt);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);
  // The tour starts the first time the editor opens, once the timeline is there to point at.
  useEffect(() => {
    if (engine && !tourSeen()) setTourOpen(true);
  }, [engine]);

  // --- export ----------------------------------------------------------------------------------------------------
  // Export clip opens a small panel; exports run in the background queue (the top bar shows them), so editing
  // carries on meanwhile. The clip's first file may still be on its way from making the clips.
  const liveClip = project.clips.find((c) => c.id === clip.id) ?? clip;
  const [exportOpen, setExportOpen] = useState(false);
  const rendering = liveClip.status === "pending" || liveClip.status === "rendering";
  const job = project.job && project.job.clip_id === clip.id && project.job.status === "running" ? project.job : null;
  const clipError = liveClip.status === "failed" ? liveClip.error : null;
  const saveFirst = useCallback(async () => {
    if ((await flush()) || store.getState().save === "saved") return true;
    if (store.getState().save !== "conflict") toast("The edit isn't saved yet. ClipMaker keeps trying: export again in a moment.");
    return false;
  }, [flush, store]);
  const openExport = useCallback(() => {
    if (project.has_source) setExportOpen(true);
  }, [project.has_source]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || isTyping(e.target)) return;
      if (e.key === "e" || e.key === "E") {
        e.preventDefault();
        openExport();
      } else if (e.key === "k" || e.key === "K") {
        e.preventDefault();
        setPaletteOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openExport]);

  // --- the first cut, and a conflict with another window ------------------------------------------------------------
  const firstCut = async () => {
    try {
      const o = await api.originalClip(clip.id);
      store.getState().edit("Went back to the first cut", (d) => {
        const main = mainTrack(d);
        const first = main.items[0];
        main.items = [{ ...first, start: 0, sourceIn: o.start ?? first.sourceIn, sourceOut: o.end ?? first.sourceOut, speed: 1, keepPitch: true, volumeDb: 0, muted: false, transitionOut: null, layout: layoutFor(o.framing_mode ?? "auto") }];
        [d.canvas.width, d.canvas.height] = SHAPES[(o.shape ?? "9:16") as keyof typeof SHAPES] ?? SHAPES["9:16"];
        const t = captionsTrack(d);
        if (t && o.caption_style) {
          const s = o.caption_style;
          Object.assign(t.style, { preset: s.preset ?? "bold", textColor: s.text_color ?? CAPTION_TEXT_DEFAULT, highlightColor: s.highlight_color ?? CAPTION_HIGHLIGHT_DEFAULT, size: s.size ?? 1, position: s.position ?? "low", uppercase: s.uppercase ?? true });
          t.wordEdits = {};
          t.hidden = false;
        }
        relayout(d);
      });
      store.getState().select([]);
      engine?.seek(0);
      toast("Back to how it was first picked. Press Undo to go back.");
    } catch (e) {
      toast(toFriendly(e).message);
    }
  };
  const reloadNewer = async () => {
    try {
      const t = await api.timeline(clip.id);
      store.getState().replaceDoc(t.document as Doc, t.version, "Loaded the newer version");
    } catch (e) {
      toast(toFriendly(e).message);
    }
  };
  const keepMine = async () => {
    try {
      const t = await api.timeline(clip.id);
      store.setState({ version: t.version, save: "pending" });
      await flush();
    } catch (e) {
      toast(toFriendly(e).message);
    }
  };

  // --- layout --------------------------------------------------------------------------------------------------------
  const [tool, setTool] = useState<Tool | null>(null);
  const [sheet, setSheet] = useState<"captions" | "piece" | "clip" | Tool | null>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!sheet) return;
    sheetRef.current?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !isTyping(e.target) && setSheet(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sheet]);
  const [tlHeight, setTlHeight] = useState(() => Number(localStorage.getItem(TL_KEY)) || TIMELINE_MIN);
  const tlH = wide ? Math.min(Math.max(TIMELINE_MIN, tlHeight), Math.max(TIMELINE_MIN, Math.round(window.innerHeight * 0.5))) : TIMELINE_MIN;
  const pieceIds = selection.filter((s) => s !== "captions");
  const soundSelected = pieceIds.length === 1 && isSound(doc, pieceIds[0]);
  const insetSelected = pieceIds.length === 1 && isInset(doc, pieceIds[0]);
  const layerSelected = pieceIds.length === 1 && !soundSelected && !insetSelected && !mainTrack(doc).items.some((i) => i.id === pieceIds[0]);
  const notice = (
    <>
      {!project.has_source && (
        <div className="px-4 pt-3">
          <Notice>The original video was deleted to save space, so this clip can't be exported again. To edit it, make clips from the video again.</Notice>
        </div>
      )}
      {restored === "back" && (
        <div className="px-4 pt-3">
          <Notice>
            <div className="flex flex-wrap items-center gap-3">
              <span className="flex-1">Changes that weren't saved last time are back.</span>
              <Button size="sm" onClick={() => { undo(store); setRestored("none"); }}>Throw them away</Button>
              <Button size="sm" variant="quiet" onClick={() => setRestored("none")}>Keep them</Button>
            </div>
          </Notice>
        </div>
      )}
      {restored === "offer" && unsaved && (
        <div className="px-4 pt-3">
          <Notice>
            <div className="flex flex-wrap items-center gap-3">
              <span className="flex-1">Some changes weren't saved last time, and the clip was changed since in another window.</span>
              <Button size="sm" onClick={() => { store.getState().edit("Brought back changes that weren't saved", (d) => Object.assign(d, structuredClone(unsaved.doc))); setRestored("none"); }}>Bring them back</Button>
              <Button size="sm" variant="quiet" onClick={() => { clearUnsaved(clip.id); setRestored("none"); }}>Throw them away</Button>
            </div>
          </Notice>
        </div>
      )}
      {(rendering || clipError) && (
        <div className="px-4 pt-3">
          {rendering ? (
            <div className="rounded-md border border-line bg-panel px-4 py-3" role="status">
              <p className="mb-2 text-sm font-medium">{job ? "Making the clip's first export…" : "Waiting for the other clips of this video to finish, then making this one…"}</p>
              <ProgressBar value={job ? job.progress : 0.02} label="Exporting" />
            </div>
          ) : (
            clipError && <ErrorPanel compact error={clipError} onAction={(a) => (a === "reload" ? void reloadNewer() : openExport())} />
          )}
        </div>
      )}
    </>
  );

  const preview = (
    <Preview store={store} clipId={clip.id} previewUrl={project.preview_url!} getPlan={plans.get} plansVersion={plans.version} captions={hasSpeech ? captions : null} env={env} onEngine={setEngine} translation={translation} />
  );
  const inspector = (
    <Inspector store={store} durationOf={durationOf} media={media} videos={lib.videos} words={words?.words ?? []} transitions={transitions} advanced={advanced} compact={!wide}
      registry={registry} projectId={project.id} clipId={clip.id} engine={engine} soundInfos={soundInfos} soundName={soundName} hasSpeech={hasSpeech} />
  );
  const drawer = (t: Tool) =>
    t === "history" ? <History store={store} onFirstCut={() => void firstCut()} />
    : t === "text" ? <TextDrawer store={store} engine={engine} fonts={env.fonts} projectId={project.id} />
    : t === "words" ? <TranscriptDrawer store={store} engine={engine} words={words?.words ?? []} hasSpeech={hasSpeech} projectId={project.id} speakers={project.speakers ?? []} />
    : t === "look" ? <LookDrawer store={store} engine={engine} registry={registry} />
    : t === "effects" ? <EffectsDrawer store={store} engine={engine} registry={registry} advanced={advanced && wide} />
    : t === "audio" ? <AudioDrawer store={store} engine={engine} projectId={project.id} hasSpeech={hasSpeech} />
    : t === "smart" ? <SmartDrawer store={store} engine={engine} clipId={clip.id} words={words?.words ?? []} hasSpeech={hasSpeech} swears={swears} />
    : t === "templates" ? <TemplatesDrawer store={store} clipId={clip.id} projectId={project.id} clipCount={project.clips.filter((c) => c.status !== "failed").length} saveFirst={saveFirst} reload={reloadNewer} />
    : t === "media" ? <MediaDrawer store={store} engine={engine} projectId={project.id} clipId={clip.id} clips={project.clips} sourceDuration={media.duration} />
    : <StickersDrawer store={store} engine={engine} stickers={stickers} projectId={project.id} />;

  // The command palette (Ctrl/Cmd+K) reaches every tool the same way the rail and the sheet buttons do.
  const openDrawer = (d: Drawer) => (wide ? setTool(d) : setSheet(d));
  const commands = () => buildCommands({
    store,
    engine,
    registry,
    openDrawer,
    pressInDrawer: (d, name) => {
      openDrawer(d);
      let tries = 0;
      const press = () => {
        const b = [...document.querySelectorAll<HTMLButtonElement>("[data-drawer] button")].find((x) => x.textContent?.trim() === name);
        if (b && !b.disabled) b.click();
        else if (tries++ < 20) window.setTimeout(press, 50);
      };
      window.setTimeout(press, 0);
    },
    openCaptions: () => {
      store.getState().select(["captions"]);
      if (!wide) setSheet("captions");
    },
    openClip: () => {
      store.getState().select([]);
      if (wide) setTool(null);
      else setSheet("clip");
    },
    exportClip: openExport,
    quickPreview: () => document.querySelector<HTMLButtonElement>('button[aria-label^="Quick preview"]')?.click(),
    setAdvanced: wide && !onPhone() ? (on) => {
      store.getState().set({ mode: on ? "advanced" : "simple" });
      rememberMode(on ? "advanced" : "simple");
    } : null,
    showShortcuts,
    showTour: () => setTourOpen(true),
    cantSplit,
  });
  const help = (
    <>
      <CommandPalette open={paletteOpen} commands={commands} onClose={() => setPaletteOpen(false)} />
      <ShortcutsDialog open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
      <Tour open={tourOpen} onClose={() => setTourOpen(false)} />
    </>
  );

  const bar = (
    <StudioBar
      onHelp={(what) => (what === "tour" ? setTourOpen(true) : what === "shortcuts" ? setShortcutsOpen(true) : setPaletteOpen(true))}
      store={store}
      projectId={project.id}
      compact={!wide}
      save={save}
      onExport={openExport}
      exporting={rendering}
      canExport={project.has_source}
      download={liveClip.status === "done" && liveClip.download_url ? liveClip.download_url : null}
      historyOpen={wide && tool === "history"}
      onHistory={wide ? () => setTool(tool === "history" ? null : "history") : undefined}
      onTitle={() => {
        store.getState().select([]);
        if (!wide) setSheet("clip");
        setTimeout(() => document.getElementById("clip-title")?.focus(), 50);
      }}
    />
  );

  const exportPanel = (
    <ExportPanel open={exportOpen} onClose={() => setExportOpen(false)} clipId={clip.id} projectId={project.id} doc={doc} sourceFps={media.fps}
      hasCaptions={hasSpeech} clipCount={project.clips.filter((c) => c.status !== "failed").length} playhead={engine?.time ?? 0} beforeExport={saveFirst} />
  );

  const conflict = (
    <Dialog
      open={save === "conflict"}
      title="This clip changed in another window."
      onClose={() => undefined}
      actions={
        <>
          <Button onClick={() => void keepMine()}>Keep my version</Button>
          <Button variant="primary" onClick={() => void reloadNewer()}>Load the newer version</Button>
        </>
      }
    >
      It was saved from another window or tab after you started here. Load the newer version (the changes you made here since are dropped), or keep yours (the other window's changes are replaced).
    </Dialog>
  );

  if (!wide) {
    // Phone: preview on top, a short timeline, a row of tools; tools open as sheets from the bottom.
    const sheets: { id: NonNullable<typeof sheet>; label: string; icon: LucideIcon }[] = [
      { id: "piece", label: soundSelected ? "Sound" : insetSelected ? "Inset" : layerSelected ? "Layer" : "Piece", icon: SlidersHorizontal },
      { id: "media", label: "Media", icon: Clapperboard },
      { id: "text", label: "Text", icon: Type },
      { id: "stickers", label: "Stickers", icon: Smile },
      { id: "look", label: "Look", icon: Palette },
      { id: "effects", label: "Effects", icon: Sparkles },
      { id: "audio", label: "Audio", icon: Music },
      { id: "captions", label: "Captions", icon: Captions },
      { id: "words", label: "Words", icon: FileText },
      { id: "smart", label: "Smart", icon: Wand2 },
      { id: "templates", label: "Templates", icon: Stamp },
      { id: "clip", label: "Shape", icon: Crop },
      { id: "history", label: "History", icon: HistoryIcon },
    ];
    // An open tool takes the timeline's place, so the whole picture stays in view beside or above it.
    const timelineEl = engine && !sheet && (
      <Timeline store={store} engine={engine} durationOf={durationOf} wave={wave} strip={strip} wordEdges={edges} captions={hasSpeech ? captions : null} transitions={transitions} advanced={false}
        height={short ? Math.max(TIMELINE_MIN - 60, winH - 128) : tlH} soundInfos={soundInfos} speech={speech} soundName={soundName} hasSpeech={hasSpeech} />
    );
    const sheetEl = sheet && (
          <div
            ref={sheetRef}
            tabIndex={-1}
            className={`${short ? "min-h-0 flex-1" : "h-[48dvh] shrink-0 border-t border-line"} overflow-y-auto bg-panel pb-4 outline-none`}
            role="region"
            data-drawer
            aria-label={sheets.find((s) => s.id === sheet)?.label}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.stopPropagation();
                setSheet(null);
              }
            }}
          >
            <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-panel px-4 py-2">
              <h2 className="font-display font-semibold">{sheets.find((s) => s.id === sheet)?.label}</h2>
              <IconButton label="Close" icon={X} onClick={() => setSheet(null)} />
            </div>
            {sheet === "captions" || sheet === "piece" || sheet === "clip" ? inspector : drawer(sheet)}
          </div>
    );
    return (
      <div className="flex h-dvh flex-col bg-bay">
        {bar}
        {notice}
        {short ? (
          <div className="flex min-h-0 flex-1">
            <div className="w-[42%] min-w-0 shrink-0 border-r border-line" data-tour="preview">{preview}</div>
            {/* The timeline keeps its lanes' height and scrolls up and down here when the window is shorter. */}
            <div className="flex min-w-0 flex-1 flex-col">{timelineEl && <div className="min-h-0 flex-1 overflow-y-auto">{timelineEl}</div>}{sheetEl}</div>
          </div>
        ) : (
          <>
            <div className="min-h-0 flex-1" data-tour="preview">{preview}</div>
            {timelineEl}
            {sheetEl}
          </>
        )}
        <div className="flex shrink-0 gap-0.5 overflow-x-auto border-t border-line bg-panel px-1 py-2" role="toolbar" aria-label="Tools" data-tour="tools">
          <ToolButton icon={Scissors} label="Split" onClick={() => !splitAtPlayhead(store, engine) && cantSplit()} />
          <ToolButton icon={Trash2} label="Delete" disabled={!pieceIds.length} onClick={() => deleteSelected(store)} />
          {sheets.map((s) => (
            <ToolButton key={s.id} icon={s.icon} label={s.label} pressed={sheet === s.id} onClick={() => {
              if (s.id === "piece" && !pieceIds.length && engine) {
                const items = mainTrack(store.getState().doc).items;
                const at = items.find((i) => engine.time >= i.start && engine.time < i.start + itemDuration(i)) ?? items[0];
                store.getState().select([at.id]);
              }
              if (s.id === "captions") store.getState().select(["captions"]);
              if (s.id === "clip") store.getState().select([]);
              setSheet(sheet === s.id ? null : s.id);
            }} />
          ))}
        </div>
        {conflict}
        {exportPanel}
        {help}
      </div>
    );
  }

  return (
    <div className="flex h-dvh flex-col bg-bay">
      {bar}
      {notice}
      <div className="flex min-h-0 flex-1">
        <nav aria-label="Tools" data-tour="tools" className="flex w-[4.5rem] shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-line bg-panel py-2 lg:w-20">
          <RailButton icon={Captions} label="Captions" pressed={selection.includes("captions")} controls="studio-inspector"
            onClick={() => store.getState().select(selection.includes("captions") ? [] : ["captions"])} />
          <RailButton icon={Crop} label="Layout" pressed={!selection.length && !tool} controls="studio-inspector" onClick={() => store.getState().select([])} />
          {DRAWERS.map((t) => (
            <RailButton key={t.id} icon={t.icon} label={t.label} pressed={tool === t.id} controls={tool === t.id ? "studio-drawer" : undefined} onClick={() => setTool(tool === t.id ? null : t.id)} />
          ))}
        </nav>
        {tool && (
          <aside id="studio-drawer" data-drawer aria-label={TOOL_LABEL[tool]} className="w-72 shrink-0 overflow-y-auto border-r border-line bg-panel xl:w-80">
            <div className="flex items-center justify-between px-4 pt-3">
              <h2 className="font-display text-lg font-semibold">{TOOL_LABEL[tool]}</h2>
              <IconButton size="sm" label="Close" icon={X} onClick={() => setTool(null)} />
            </div>
            {drawer(tool)}
          </aside>
        )}
        <div className="min-w-0 flex-1" data-tour="preview">{preview}</div>
        <aside id="studio-inspector" aria-label="Inspector" className={`${roomy ? "w-80" : "w-72"} shrink-0 overflow-y-auto border-l border-line bg-panel`}>
          {inspector}
        </aside>
      </div>
      <Divider height={tlH} onChange={(h) => { setTlHeight(h); localStorage.setItem(TL_KEY, String(h)); }} />
      <TimelineBar store={store} engine={engine} onCantSplit={cantSplit} />
      {engine && <Timeline store={store} engine={engine} durationOf={durationOf} wave={wave} strip={strip} wordEdges={edges} captions={hasSpeech ? captions : null} transitions={transitions} advanced={advanced} height={tlH}
        soundInfos={soundInfos} speech={speech} soundName={soundName} hasSpeech={hasSpeech} />}
      {conflict}
      {exportPanel}
      {help}
    </div>
  );
}

// --- pieces of the screen ------------------------------------------------------------------------------------------

function StudioBar({
  store,
  projectId,
  compact,
  save,
  onExport,
  exporting,
  canExport,
  download,
  onTitle,
  onHistory,
  historyOpen,
  onHelp,
}: {
  onHelp: (what: "tour" | "shortcuts" | "palette") => void;
  store: EditorStore;
  projectId: number;
  compact: boolean;
  save: string;
  onExport: () => void;
  exporting: boolean;
  canExport: boolean;
  download: string | null;
  onTitle: () => void;
  onHistory?: () => void;
  historyOpen?: boolean;
}) {
  const canUndo = useHistory(store, (s) => s.pastStates.length > 0);
  const canRedo = useHistory(store, (s) => s.futureStates.length > 0);
  const mode = useEditor(store, (s) => s.mode);
  const title = useEditor(store, (s) => s.title);
  const status = { saved: "Saved", pending: "Saving soon", saving: "Saving…", retrying: "Not saved yet. Trying again…", conflict: "Changed in another window" }[save] ?? "";
  return (
    <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line bg-panel px-2 sm:px-3">
      <Link href={`/project/${projectId}`} className="shrink-0 rounded-md px-2 py-1.5 text-sm font-semibold text-muted hover:bg-raised hover:text-paper" aria-label="Back to all clips">
        ← {compact ? "" : "All clips"}
      </Link>
      <h1 className="sr-only">Edit clip</h1>
      <button
        type="button"
        title={`${title}. Change the title`}
        aria-label={`${title || "Untitled clip"}. Change the title`}
        onClick={onTitle}
        className="min-w-0 max-w-xl flex-1 truncate rounded-md px-2 py-1 text-left font-display text-base font-semibold hover:bg-raised sm:text-lg"
      >
        {title || "Untitled clip"}
      </button>
      <div className="ml-auto flex shrink-0 items-center gap-1">
        <IconButton label="Undo" shortcut={`${modKey()}+Z`} icon={Undo2} disabled={!canUndo} onClick={() => undo(store)} />
        <IconButton label="Redo" shortcut={`${modKey()}+Shift+Z`} icon={Redo2} disabled={!canRedo} onClick={() => redo(store)} />
        {onHistory && <IconButton label="History" icon={HistoryIcon} pressed={historyOpen} aria-controls={historyOpen ? "studio-drawer" : undefined} onClick={onHistory} />}
        <Menu
          align="end"
          trigger={(p) => <IconButton {...p} label="Help" icon={CircleHelp} />}
          items={[
            { label: "Search all commands", shortcut: `${modKey()}+K`, onSelect: () => onHelp("palette") },
            { label: "Keyboard shortcuts", shortcut: "?", onSelect: () => onHelp("shortcuts") },
            { label: "Show the tour", onSelect: () => onHelp("tour") },
          ]}
        />
        {!compact && !onPhone() && (
          <div className="mx-2">
            <Segmented
              label="Editor mode"
              hideLabel
              size="sm"
              value={mode}
              options={[
                { value: "simple", label: "Simple" },
                { value: "advanced", label: "Advanced" },
              ]}
              onChange={(m) => {
                store.getState().set({ mode: m });
                rememberMode(m);
              }}
            />
          </div>
        )}
        {!compact && <span className="mr-2 hidden min-w-[6rem] text-right text-sm text-muted xl:inline" aria-live="polite">{status}</span>}
        <ExportQueue compact={compact} />
        {download && (compact ? (
          <a href={download} download aria-label="Download the last export" title="Download the last export" className="inline-flex h-10 w-10 items-center justify-center rounded-md text-paper hover:bg-raised">
            <DownloadIcon aria-hidden size={18} strokeWidth={2} />
          </a>
        ) : (
          <AnchorButton href={download} download variant="secondary" size="md" title="Download the last export">
            Download
          </AnchorButton>
        ))}
        <Button data-tour="export" variant="primary" size={compact ? "sm" : "md"} onClick={onExport} busy={exporting} disabled={!canExport} title={`Export clip (${modKey()}+E)`}>
          {compact ? "Export" : "Export clip"}
        </Button>
      </div>
    </header>
  );
}

function TimelineBar({ store, engine, onCantSplit }: { store: EditorStore; engine: PreviewEngine | null; onCantSplit: () => void }) {
  const selection = useEditor(store, (s) => s.selection);
  const doc = useEditor(store, (s) => s.doc);
  const ids = selection.filter((s) => s !== "captions");
  const sounds = ids.filter((id) => isSound(doc, id));
  const layers = ids.filter((id) => isLayer(doc, id));
  const pieces = ids.filter((id) => !layers.includes(id) && !sounds.includes(id));
  const total = mainTrack(doc).items.length;
  return (
    <div className="flex h-10 shrink-0 items-center gap-1 border-t border-line bg-panel px-2" role="toolbar" aria-label="Timeline tools">
      <IconButton size="sm" label="Split at the playhead" shortcut="S" icon={Scissors} onClick={() => !splitAtPlayhead(store, engine) && onCantSplit()} />
      <IconButton size="sm" label="Duplicate" shortcut={`${modKey()}+D`} icon={Copy} disabled={ids.length !== 1 || sounds.length > 0} onClick={() => {
        if (layers.length) {
          store.getState().edit("Duplicated a layer", (d) => {
            const id = duplicateLayer(d, layers[0]);
            if (id) store.getState().select([id]);
          });
          return;
        }
        store.getState().edit("Duplicated a piece", (d) => {
          const id = duplicateItem(d, pieces[0], newId(d, "v"));
          if (id) store.getState().select([id]);
        });
      }} />
      <IconButton size="sm" label="Delete" shortcut="Delete" icon={Trash2} disabled={!layers.length && !sounds.length && (!pieces.length || pieces.length >= total)} onClick={() => deleteSelected(store)} />
      <span className="flex-1" />
      <IconButton size="sm" label="Zoom out" shortcut="-" icon={ZoomOut} onClick={() => zoomTimeline("out")} />
      <IconButton size="sm" label="Zoom in" shortcut="+" icon={ZoomIn} onClick={() => zoomTimeline("in")} />
      <IconButton size="sm" label="Show the whole clip" shortcut="\" icon={Maximize2} onClick={() => zoomTimeline("fit")} />
    </div>
  );
}

function ToolButton({ icon: Icon, label, onClick, disabled, pressed }: { icon: LucideIcon; label: string; onClick: () => void; disabled?: boolean; pressed?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={pressed}
      className={`flex min-w-[3.25rem] flex-1 flex-col items-center gap-1 rounded-md px-1 py-1.5 text-xs font-medium disabled:opacity-45 ${pressed ? "bg-raised text-amber-text" : "text-paper"}`}
    >
      <Icon aria-hidden size={20} strokeWidth={2} />
      {label}
    </button>
  );
}

/** The line between the preview and the timeline: drag it (or use the arrow keys) to make the timeline taller. */
function Divider({ height, onChange }: { height: number; onChange: (h: number) => void }) {
  const start = useRef<{ y: number; h: number } | null>(null);
  return (
    <div
      role="separator"
      aria-orientation="horizontal"
      aria-label="Timeline height"
      aria-valuenow={height}
      aria-valuemin={TIMELINE_MIN}
      aria-valuemax={Math.max(TIMELINE_MIN, Math.round(window.innerHeight * 0.5))}
      tabIndex={0}
      className="group relative h-2 shrink-0 cursor-row-resize touch-none bg-bay"
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        start.current = { y: e.clientY, h: height };
      }}
      onPointerMove={(e) => start.current && onChange(Math.round(start.current.h - (e.clientY - start.current.y)))}
      onPointerUp={() => (start.current = null)}
      onKeyDown={(e) => {
        if (e.key === "ArrowUp" || e.key === "ArrowDown") {
          e.preventDefault();
          onChange(height + (e.key === "ArrowUp" ? 20 : -20));
        }
      }}
    >
      <span aria-hidden className="absolute left-1/2 top-1/2 h-1 w-10 -translate-x-1/2 -translate-y-1/2 rounded-full bg-line group-hover:bg-control-edge" />
    </div>
  );
}

function RailButton({ icon: Icon, label, pressed, controls, onClick }: { icon: LucideIcon; label: string; pressed: boolean; controls?: string; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      aria-controls={controls}
      onClick={onClick}
      className={`mx-1.5 flex shrink-0 flex-col items-center gap-1 rounded-md px-1 py-1.5 text-xs font-medium ${pressed ? "bg-raised text-amber-text" : "text-muted hover:bg-raised hover:text-paper"}`}
    >
      <Icon aria-hidden size={20} strokeWidth={2} />
      {label}
    </button>
  );
}
