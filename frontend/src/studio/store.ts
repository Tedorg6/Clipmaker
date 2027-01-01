// The editor's state: the timeline document (undoable, 200 steps) and everything around it that isn't
// part of the clip (selection, playhead, zoom, mode, saving). One store per opened clip.
import { createStore, type StoreApi } from "zustand/vanilla";
import { onPhone } from "../phone/mode";
import { useStore } from "zustand";
import { immer } from "zustand/middleware/immer";
import { temporal, type TemporalState } from "zundo";
import type { Doc } from "./doc";

export type Mode = "simple" | "advanced";
export type SaveState = "saved" | "pending" | "saving" | "retrying" | "conflict";

/** The part undo and redo move through: the document, and in plain words what made it. */
export type Undoable = { doc: Doc; label: string };

export type EditorState = Undoable & {
  clipId: number;
  version: number; // the saved version this document builds on
  selection: string[]; // item ids, or "captions" for the captions lane
  playhead: number;
  playing: boolean;
  zoom: number; // timeline pixels per second
  mode: Mode;
  save: SaveState;
  snapLine: number | null; // where something just snapped (seconds), shown as a thin amber line
  beats: number[]; // where the music's beats fall on the timeline (seconds): edges snap to them
  /** The clip's title (saved with the clip, not part of the edit, so not undone). */
  title: string;
  /** A look at a choice before making it (hovering a caption style): shown on the preview, not saved. */
  peek: Doc | null;

  /** Change the document. Calls with the same `group` in a row (a drag, a slider) make one undo step. */
  edit: (label: string, recipe: (d: Doc) => void, group?: string) => void;
  endGroup: () => void;
  select: (ids: string[]) => void;
  setPlayhead: (t: number) => void;
  set: (patch: Partial<Omit<EditorState, "doc" | "label">>) => void;
  /** The server saved a version (or sent a newer document after a reload). */
  saved: (version: number) => void;
  replaceDoc: (doc: Doc, version: number, label: string) => void;
};

export type EditorStore = StoreApi<EditorState> & { temporal: StoreApi<TemporalState<Undoable>> };

export const UNDO_LIMIT = 200;
const MODE_KEY = "clipmaker-editor-mode";

export function savedMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === "advanced" ? "advanced" : "simple";
  } catch {
    return "simple";
  }
}

export function rememberMode(mode: Mode): void {
  try {
    localStorage.setItem(MODE_KEY, mode);
  } catch {
    /* private browsing: not remembered */
  }
}

export function createEditorStore(clipId: number, doc: Doc, version: number, title = ""): EditorStore {
  let openGroup: string | null = null;
  const store = createStore<EditorState>()(
    temporal(
      immer((set, get) => ({
        doc,
        label: "Opened the clip",
        clipId,
        version,
        selection: [],
        playhead: 0,
        playing: false,
        zoom: 40,
        mode: onPhone() ? "simple" : savedMode(), // a phone gets Simple mode editing (brief section 5.6)
        save: "saved" as SaveState,
        snapLine: null,
        beats: [],
        peek: null,
        title,

        edit: (label, recipe, group) => {
          const t = (store as EditorStore).temporal.getState();
          const continuing = group !== undefined && group === openGroup;
          const before = get().doc;
          if (continuing) t.pause();
          set((s) => {
            recipe(s.doc);
            s.peek = null;
          });
          if (continuing) t.resume();
          // A change that changed nothing (a split too near an edge) is no step and needs no save. The name goes
          // on separately: the history records the state before, with its own name.
          if (get().doc !== before) {
            set((s) => {
              s.label = label;
              if (s.save !== "conflict") s.save = "pending";
            });
            openGroup = group ?? null;
          }
        },
        endGroup: () => {
          openGroup = null;
          set((s) => {
            s.snapLine = null;
          });
        },
        select: (ids) =>
          set((s) => {
            s.selection = ids;
          }),
        setPlayhead: (t) =>
          set((s) => {
            s.playhead = Math.min(Math.max(0, t), get().doc.duration);
          }),
        set: (patch) => set(patch),
        saved: (v) =>
          set((s) => {
            s.version = v;
          }),
        replaceDoc: (d, v, label) => {
          set((s) => {
            s.doc = d;
            s.version = v;
            s.label = label;
            s.save = "saved";
            s.selection = [];
          });
          (store as EditorStore).temporal.getState().clear();
        },
      })),
      {
        limit: UNDO_LIMIT,
        partialize: (s): Undoable => ({ doc: s.doc, label: s.label }),
        equality: (a, b) => a.doc === b.doc, // selection, playhead and the rest never make an undo step
      },
    ),
  ) as EditorStore;
  return store;
}

export function useEditor<T>(store: EditorStore, pick: (s: EditorState) => T): T {
  return useStore(store, pick);
}

export function useHistory<T>(store: EditorStore, pick: (s: TemporalState<Undoable>) => T): T {
  return useStore(store.temporal, pick);
}

/** Undo or redo, and mark the document as needing a save. */
export function undo(store: EditorStore, steps = 1): void {
  store.temporal.getState().undo(steps);
  store.setState({ peek: null, save: store.getState().save === "conflict" ? "conflict" : "pending" });
}

export function redo(store: EditorStore, steps = 1): void {
  store.temporal.getState().redo(steps);
  store.setState({ peek: null, save: store.getState().save === "conflict" ? "conflict" : "pending" });
}

/** Show what a change would look like on the preview, without making it. `null` stops showing it. */
export function peek(store: EditorStore, recipe: ((d: Doc) => void) | null): void {
  if (!recipe) {
    if (store.getState().peek) store.setState({ peek: null });
    return;
  }
  const d = structuredClone(store.getState().doc) as Doc;
  recipe(d);
  store.setState({ peek: d });
}

/** The document the preview shows: a peek while there is one, otherwise the real one. */
export const shownDoc = (s: EditorState): Doc => s.peek ?? s.doc;
