// The command palette's list: every editor action by name ("add text", "remove pauses", "warm look"), and the
// search over it. Building the list needs the editor (what to call); searching it is plain text work.
import type { RegistryEntry } from "../api/client";
import { mainTrack } from "./doc";
import { toggleMarker } from "./edit-ops";
import { deleteSelected, selectAdded, splitAtPlayhead, zoomTimeline } from "./keys";
import { addEffect, setLook, targetPieces, transitionToAll } from "./look-ops";
import { punchIn } from "./motion-ops";
import { addProgress, addShape, addSticker, addText, CALLOUT_SIZE, CALLOUTS, hookWords, SHAPES, TEXT_PRESETS } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import { redo, undo, type EditorStore } from "./store";

export type Command = {
  id: string;
  label: string;
  group: string;
  /** Other words people might type for it. */
  keywords?: string;
  /** As SHORTCUTS writes it ("Mod E", "S"). */
  shortcut?: string;
  run: () => void;
};

export type Drawer = "media" | "text" | "stickers" | "look" | "effects" | "audio" | "words" | "smart" | "templates" | "history";

export type CommandContext = {
  store: EditorStore;
  engine: PreviewEngine | null;
  registry: RegistryEntry[];
  openDrawer: (d: Drawer) => void;
  /** Open a drawer and press one of its buttons (one that shows what it found before anything changes). */
  pressInDrawer: (d: Drawer, button: string) => void;
  openCaptions: () => void;
  openClip: () => void;
  exportClip: () => void;
  quickPreview: () => void;
  setAdvanced: ((on: boolean) => void) | null;
  showShortcuts: () => void;
  showTour: () => void;
  cantSplit: () => void;
};

export function buildCommands(c: CommandContext): Command[] {
  const { store, engine } = c;
  const now = () => engine?.time ?? store.getState().playhead;
  const edit = (label: string, recipe: Parameters<ReturnType<EditorStore["getState"]>["edit"]>[1]) => store.getState().edit(label, recipe);
  const pieces = () => targetPieces(store.getState().doc, store.getState().selection, now()).map((p) => p.id);
  const addAndSelect = (label: string, make: (d: ReturnType<EditorStore["getState"]>["doc"]) => string | null) => {
    let id: string | null = null;
    edit(label, (d) => void (id = make(d)));
    selectAdded(store, engine, id ? [id] : []);
  };
  const of = (kind: string) => c.registry.filter((e) => e.kind === kind);
  const list: Command[] = [
    // Editing
    { id: "play", label: "Play or pause", group: "Edit", keywords: "start stop", shortcut: "Space", run: () => engine?.toggle() },
    { id: "split", label: "Split at the playhead", group: "Edit", keywords: "cut", shortcut: "S", run: () => void (splitAtPlayhead(store, engine) || c.cantSplit()) },
    { id: "delete", label: "Delete the selection", group: "Edit", keywords: "remove", shortcut: "Delete", run: () => deleteSelected(store) },
    { id: "undo", label: "Undo", group: "Edit", shortcut: "Mod Z", run: () => undo(store) },
    { id: "redo", label: "Redo", group: "Edit", shortcut: "Mod Shift Z", run: () => redo(store) },
    {
      id: "marker", label: "Add or remove a marker", group: "Edit", keywords: "bookmark flag", shortcut: "M",
      run: () => edit("Changed a marker", (d) => void toggleMarker(d, now(), d.canvas.fps)),
    },
    { id: "zoom-in", label: "Zoom the timeline in", group: "Edit", shortcut: "+", run: () => zoomTimeline("in") },
    { id: "zoom-out", label: "Zoom the timeline out", group: "Edit", shortcut: "-", run: () => zoomTimeline("out") },
    { id: "zoom-fit", label: "Show the whole clip on the timeline", group: "Edit", keywords: "fit zoom", shortcut: "\\", run: () => zoomTimeline("fit") },
    // Adding
    ...TEXT_PRESETS.map((p): Command => ({
      id: `text-${p.id}`, label: `Add text: ${p.label}`, group: "Add", keywords: `text title words ${p.help}`, shortcut: p.id === TEXT_PRESETS[0].id ? "T" : undefined,
      run: () => addAndSelect(`Added a text: ${p.label}`, (d) => addText(d, p, now(), hookWords(p, store.getState().title))),
    })),
    { id: "stickers", label: "Add an emoji or sticker", group: "Add", keywords: "emoji sticker", run: () => c.openDrawer("stickers") },
    ...CALLOUTS.map((k): Command => ({
      id: `callout-${k.name.toLowerCase()}`, label: `Add a callout: ${k.name}`, group: "Add", keywords: "callout button follow like comment subscribe sticker",
      run: () => addAndSelect(`Added a callout: ${k.name}`, (d) => addSticker(d, k.char, now(), CALLOUT_SIZE)),
    })),
    ...SHAPES.map((s): Command => ({
      id: `shape-${s.id}`, label: `Add a shape: ${s.label}`, group: "Add", keywords: "shape",
      run: () => addAndSelect(`Added a shape: ${s.label}`, (d) => addShape(d, s.id, now())),
    })),
    { id: "progress", label: "Add a progress bar", group: "Add", run: () => addAndSelect("Added a progress bar", (d) => addProgress(d)) },
    { id: "music", label: "Add music", group: "Add", keywords: "song audio", run: () => c.openDrawer("audio") },
    { id: "sound", label: "Add a sound effect", group: "Add", keywords: "whoosh pop audio sfx", run: () => c.openDrawer("audio") },
    { id: "media", label: "Add a video or picture", group: "Add", keywords: "import image photo b-roll media", run: () => c.openDrawer("media") },
    {
      id: "punch-in", label: "Punch in at the playhead", group: "Add", keywords: "zoom in motion",
      run: () => edit("Punched in", (d) => void punchIn(d, now())),
    },
    // Looks, effects and transitions, from the registry
    ...of("look").map((l): Command => ({
      id: `look-${l.id}`, label: `${l.name} look`, group: "Look", keywords: `look filter color colour grade ${l.description ?? ""}`,
      run: () => {
        const ids = pieces();
        edit(`Applied the ${l.name} look`, (d) => setLook(d, ids, l.id));
      },
    })),
    { id: "look-none", label: "Take the look off", group: "Look", keywords: "no look filter original", run: () => { const ids = pieces(); edit("Took the look off", (d) => setLook(d, ids, null)); } },
    { id: "adjust", label: "Brightness, contrast and color", group: "Look", keywords: "adjust saturation sharpness grain vignette", run: () => c.openDrawer("look") },
    ...of("effect").map((e): Command => ({
      id: `effect-${e.id}`, label: `Add effect: ${e.name}`, group: "Effects", keywords: `effect ${e.description ?? ""}`,
      run: () => {
        const ids = pieces();
        const t = now();
        edit(`Added the ${e.name} effect`, (d) => addEffect(d, ids, e.id, t));
      },
    })),
    ...(mainTrack(store.getState().doc).items.length > 1 ? of("transition").map((tr): Command => ({
      id: `transition-${tr.id}`, label: `${tr.name} at every cut`, group: "Transitions", keywords: `transition ${tr.description ?? ""}`,
      run: () => edit(`${tr.name} at every cut`, (d) => transitionToAll(d, { id: tr.id, duration: 0.5 })),
    })) : []),
    // Smart tools: each shows what it found first
    { id: "fillers", label: "Remove filler words", group: "Smart", keywords: "um uh smart", run: () => c.pressInDrawer("smart", "Find filler words") },
    { id: "pauses", label: "Remove pauses", group: "Smart", keywords: "silence gaps smart", run: () => c.pressInDrawer("smart", "Find pauses") },
    { id: "fit", label: "Fit to length", group: "Smart", keywords: "shorter trim duration smart", run: () => c.openDrawer("smart") },
    { id: "jump-zoom", label: "Zoom in at every other cut", group: "Smart", keywords: "jump cut smart", run: () => c.openDrawer("smart") },
    // Captions and words
    { id: "captions", label: "Caption style", group: "Captions", keywords: "subtitles font karaoke", run: c.openCaptions },
    { id: "keywords", label: "Pick key words", group: "Captions", keywords: "highlight emphasis", run: c.openCaptions },
    { id: "words", label: "Edit by words", group: "Captions", keywords: "transcript text cut words", run: () => c.openDrawer("words") },
    // The clip
    { id: "shape", label: "Shape and background", group: "Clip", keywords: "aspect ratio 9:16 square layout blur", run: c.openClip },
    { id: "template-save", label: "Save this clip as a template", group: "Clip", keywords: "template style", run: () => c.pressInDrawer("templates", "Save this clip as a template") },
    { id: "apply-all", label: "Apply to all clips", group: "Clip", keywords: "template every clip", run: () => c.pressInDrawer("templates", "Apply to all clips…") },
    { id: "history", label: "History and restore points", group: "Clip", keywords: "versions undo", run: () => c.openDrawer("history") },
    { id: "export", label: "Export clip", group: "Export", keywords: "render save download", shortcut: "Mod E", run: c.exportClip },
    { id: "quick", label: "Quick preview of the next 5 seconds", group: "Export", keywords: "render check", run: c.quickPreview },
    // Mode and help
    ...(c.setAdvanced ? [
      { id: "simple", label: "Simple mode", group: "View", run: () => c.setAdvanced!(false) },
      { id: "advanced", label: "Advanced mode", group: "View", keywords: "keyframes tracks", run: () => c.setAdvanced!(true) },
    ] : []),
    { id: "shortcuts", label: "Keyboard shortcuts", group: "Help", keywords: "keys", shortcut: "?", run: c.showShortcuts },
    { id: "tour", label: "Show the tour", group: "Help", keywords: "help start", run: c.showTour },
  ];
  return list;
}

const words = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").split(/[^a-z0-9:]+/).filter(Boolean);

/**
 * The commands that match what was typed, best first: every word typed must start a word of the name, its
 * group or its other words. Names that start with what was typed come first, then names that contain every
 * word, then the rest. An empty search lists everything in order.
 */
export function searchCommands(list: Command[], query: string): Command[] {
  const q = words(query);
  if (!q.length) return list;
  const scored: { c: Command; score: number; i: number }[] = [];
  list.forEach((c, i) => {
    const name = words(c.label);
    const all = [...name, ...words(c.group), ...words(c.keywords ?? "")];
    if (!q.every((w) => all.some((x) => x.startsWith(w)))) return;
    const label = c.label.toLowerCase();
    const score = label.startsWith(query.trim().toLowerCase()) ? 0 : q.every((w) => name.some((x) => x.startsWith(w))) ? 1 : 2;
    scored.push({ c, score, i });
  });
  return scored.sort((a, b) => a.score - b.score || a.i - b.i).map((s) => s.c);
}
