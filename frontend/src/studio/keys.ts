// Keyboard shortcuts for the editor. Keys meant for a focused control (typing in a box, arrows on a slider
// or a timeline clip) are left to that control.
import { useEffect } from "react";
import { mainTrack } from "./doc";
import { duplicateItem, newId, removeItems, split } from "./ops";
import { addText, duplicateLayer, findLayer, isLayer, removeLayers, shownFrom, TEXT_PRESETS, updateLayer } from "./overlay-ops";
import { isSound, removeSounds } from "./sound-ops";
import { isInset, removeInsets } from "./motion-ops";
import { copyOf, edgeAtPlayhead, pasteAt, rippleDelete, toggleMarker, type Clipboard } from "./edit-ops";
import type { PreviewEngine } from "./preview/engine";
import { redo, undo, type EditorStore } from "./store";

export function isTyping(el: EventTarget | null): boolean {
  const t = el as HTMLElement | null;
  if (!t) return false;
  return t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);
}

export const zoomTimeline = (what: "in" | "out" | "fit") => window.dispatchEvent(new CustomEvent("studio-zoom", { detail: what }));

export function splitAtPlayhead(store: EditorStore, engine: PreviewEngine | null): boolean {
  const t = engine?.time ?? store.getState().playhead;
  let made: string | null = null;
  store.getState().edit("Split a piece", (d) => void (made = split(d, t, newId(d, "v"))));
  if (made) store.getState().select([made]);
  return made !== null;
}

export function deleteSelected(store: EditorStore): void {
  const all0 = store.getState().selection.filter((s) => s !== "captions");
  const doc0 = store.getState().doc;
  const sounds = all0.filter((id) => isSound(doc0, id));
  if (sounds.length) {
    store.getState().edit(sounds.length > 1 ? "Deleted sounds" : "Deleted a sound", (d) => removeSounds(d, sounds));
    store.getState().select(all0.filter((id) => !sounds.includes(id)));
    return;
  }
  const layers = all0.filter((id) => isLayer(doc0, id));
  if (layers.length) {
    store.getState().edit(layers.length > 1 ? "Deleted layers" : "Deleted a layer", (d) => void removeLayers(d, layers));
    store.getState().select(all0.filter((id) => !layers.includes(id)));
    return;
  }
  const insets = all0.filter((id) => isInset(doc0, id));
  if (insets.length) {
    store.getState().edit(insets.length > 1 ? "Deleted insets" : "Deleted an inset", (d) => removeInsets(d, insets));
    store.getState().select(all0.filter((id) => !insets.includes(id)));
    return;
  }
  const sel = all0;
  if (!sel.length) return;
  const all = mainTrack(store.getState().doc).items.length;
  if (sel.length >= all) return; // a clip keeps at least one piece
  store.getState().edit(sel.length > 1 ? "Deleted pieces" : "Deleted a piece", (d) => void removeItems(d, sel));
  store.getState().select([]);
}

/** The one selected layer that can be moved (not a progress bar, not on a locked track). */
function layerSelected(store: EditorStore): string | null {
  const sel = store.getState().selection;
  if (sel.length !== 1) return null;
  const f = findLayer(store.getState().doc, sel[0]);
  return f && !f.track.locked && f.item.type !== "progress" ? f.item.id : null;
}

/** "Ctrl" or "⌘", for showing shortcuts. */
export function modKey(): string {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "") ? "⌘" : "Ctrl";
}

/** Every editor shortcut, for the list that ? shows and the command palette. "Mod" is Ctrl, or ⌘ on a Mac. */
export const SHORTCUTS: { label: string; keys: string[] }[] = [
  { label: "Play or pause", keys: ["Space"] },
  { label: "Play backward, stop, play forward (press again to go faster)", keys: ["J", "K", "L"] },
  { label: "One frame back or forward", keys: ["←", "→"] },
  { label: "One second back or forward", keys: ["Shift ←", "Shift →"] },
  { label: "Previous or next cut or marker", keys: ["↑", "↓"] },
  { label: "Start or end of the clip", keys: ["Home", "End"] },
  { label: "Split at the playhead", keys: ["S", "Mod B"] },
  { label: "Delete; delete and close the gap", keys: ["Delete", "Shift Delete"] },
  { label: "Duplicate", keys: ["Mod D"] },
  { label: "Copy; paste at the playhead", keys: ["Mod C", "Mod V"] },
  { label: "Undo; redo", keys: ["Mod Z", "Mod Shift Z"] },
  { label: "Start or end of the selected item at the playhead", keys: ["I", "O"] },
  { label: "Add text", keys: ["T"] },
  { label: "Add or remove a marker", keys: ["M"] },
  { label: "Zoom the timeline in or out; show the whole clip", keys: ["+", "−", "\\"] },
  { label: "Move the selected layer (with Shift, 10 pixels)", keys: ["Arrows"] },
  { label: "Clear the selection", keys: ["Escape"] },
  { label: "Export", keys: ["Mod E"] },
  { label: "Search all commands", keys: ["Mod K"] },
  { label: "Show the shortcuts", keys: ["?"] },
];

// J, K and L: playing backward (and forward faster than normal) steps the picture with seeks, without sound.
let shuttle: { rate: number; raf: number; last: number } | null = null;

export function stopShuttle(): void {
  if (shuttle) cancelAnimationFrame(shuttle.raf);
  shuttle = null;
}

function runShuttle(store: EditorStore, engine: PreviewEngine, rate: number): void {
  stopShuttle();
  engine.pause();
  const s = { rate, raf: 0, last: performance.now() };
  shuttle = s;
  const step = (now: number) => {
    if (shuttle !== s) return;
    const dt = Math.min(0.1, (now - s.last) / 1000);
    s.last = now;
    const end = store.getState().doc.duration;
    const t = Math.max(0, Math.min(end, engine.time + dt * s.rate));
    engine.seek(t);
    if (t <= 0 || t >= end) return stopShuttle();
    s.raf = requestAnimationFrame(step);
  };
  s.raf = requestAnimationFrame(step);
}

/** The shuttle's speed after pressing J (-1) or L (+1): the same way again doubles it, up to 8 times. */
export function nextShuttleRate(current: number, playing: boolean, dir: -1 | 1): number {
  if (dir === 1 && current <= 0) return playing ? 2 : 1;
  if (Math.sign(current) === dir) return dir * Math.min(8, Math.abs(current) * 2);
  return dir;
}

let clipboard: Clipboard | null = null;

export const CANT_SPLIT = "Move the playhead inside a piece, a little away from its edges, to split it there.";

/** Copy the selection (pieces, layers or sounds). False when there's nothing to copy. */
export function copySelected(store: EditorStore): boolean {
  const copied = copyOf(store.getState().doc, store.getState().selection);
  if (copied) clipboard = copied;
  return !!copied;
}

export function canPaste(): boolean {
  return clipboard !== null;
}

/** Select what was just added. When paused, show it too: a new title or sticker starts at the playhead with its
 * way in (it pops or fades in), so at that very frame it can't be seen yet. The playhead moves on to the first
 * frame where it is fully in. */
export function selectAdded(store: EditorStore, engine: PreviewEngine | null, ids: string[]): void {
  if (!ids.length) return;
  store.getState().select(ids);
  if (!engine || engine.playing) return;
  const { doc } = store.getState();
  const found = findLayer(doc, ids[0]);
  if (!found) return;
  const fps = doc.canvas.fps;
  const at = Math.min(Math.ceil(shownFrom(found.item) * fps - 1e-6) / fps, found.item.start + found.item.duration - 1 / fps);
  const t = engine.time;
  if (t < at - 1e-6 || t >= found.item.start + found.item.duration) engine.seek(at);
}

/** Paste what was copied at the playhead, and select it. */
export function pasteAtPlayhead(store: EditorStore, engine: PreviewEngine | null): boolean {
  const clip = clipboard;
  if (!clip) return false;
  const t = engine?.time ?? store.getState().playhead;
  let made: string[] = [];
  store.getState().edit(clip.kind === "pieces" ? "Pasted pieces" : clip.kind === "layers" ? "Pasted layers" : "Pasted sounds", (d) => void (made = pasteAt(d, clip, t)));
  selectAdded(store, engine, made);
  return made.length > 0;
}

/** Duplicate the one selected piece or layer, and select the copy. */
export function duplicateSelected(store: EditorStore): boolean {
  const sel = store.getState().selection.filter((s) => s !== "captions");
  if (sel.length !== 1) return false;
  if (isLayer(store.getState().doc, sel[0])) {
    store.getState().edit("Duplicated a layer", (d) => {
      const id = duplicateLayer(d, sel[0]);
      if (id) store.getState().select([id]);
    });
    return true;
  }
  store.getState().edit("Duplicated a piece", (d) => {
    const id = duplicateItem(d, sel[0], newId(d, "v"));
    if (id) store.getState().select([id]);
  });
  return true;
}

/** Delete the selection and close the gap it leaves (Shift+Delete). */
export function rippleDeleteSelected(store: EditorStore): void {
  const sel = store.getState().selection.filter((s) => s !== "captions");
  if (!sel.length) return;
  store.getState().edit(sel.length > 1 ? "Deleted and closed the gaps" : "Deleted and closed the gap", (d) => void rippleDelete(d, sel));
  store.getState().select([]);
}

export function useShortcuts(store: EditorStore, engine: PreviewEngine | null, onCantSplit: () => void, onShowShortcuts?: () => void): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key;
      if (mod && !e.altKey && (key === "b" || key === "B")) {
        if (isTyping(e.target)) return;
        e.preventDefault();
        if (!splitAtPlayhead(store, engine)) onCantSplit();
        return;
      }
      if (mod && !e.altKey && !e.shiftKey && (key === "c" || key === "C")) {
        if (isTyping(e.target) || window.getSelection()?.toString()) return; // copying text stays the browser's
        if (copySelected(store)) e.preventDefault();
        return;
      }
      if (mod && !e.altKey && !e.shiftKey && (key === "v" || key === "V")) {
        if (isTyping(e.target) || !clipboard) return;
        e.preventDefault();
        pasteAtPlayhead(store, engine);
        return;
      }
      if (mod && (key === "z" || key === "Z" || key === "y")) {
        if (isTyping(e.target)) return;
        e.preventDefault();
        if (key === "y" || e.shiftKey) redo(store);
        else undo(store);
        return;
      }
      if (mod && (key === "d" || key === "D")) {
        if (isTyping(e.target)) return;
        if (duplicateSelected(store)) e.preventDefault();
        return;
      }
      if (mod || e.altKey || isTyping(e.target)) return;
      const target = e.target as HTMLElement | null;
      const role = target?.getAttribute?.("role") ?? "";
      const onControl = !!target && (target.tagName === "BUTTON" || target.tagName === "A" || ["radio", "tab", "checkbox", "switch", "menuitem", "menuitemradio"].includes(role));
      // A layer is selected: arrows nudge it 1 pixel (10 with Shift) instead of moving the playhead.
      const layer = layerSelected(store);
      if (layer && key.startsWith("Arrow") && !["slider", "radio", "tab", "menuitem", "menuitemradio", "listbox", "option"].includes(role)) {
        e.preventDefault();
        const step = e.shiftKey ? 10 : 1;
        const dx = key === "ArrowLeft" ? -step : key === "ArrowRight" ? step : 0;
        const dy = key === "ArrowUp" ? -step : key === "ArrowDown" ? step : 0;
        store.getState().edit("Nudged a layer", (d) => updateLayer(d, layer, (it) => {
          it.transform.x = Math.round(((it.transform.x * d.canvas.width + dx) / d.canvas.width) * 1e5) / 1e5;
          it.transform.y = Math.round(((it.transform.y * d.canvas.height + dy) / d.canvas.height) * 1e5) / 1e5;
        }), `nudge-${layer}`);
        return;
      }
      if (key === "?" && onShowShortcuts) {
        e.preventDefault();
        onShowShortcuts();
        return;
      }
      if (key !== "j" && key !== "J" && key !== "l" && key !== "L") stopShuttle();
      switch (key) {
        case "j":
        case "J":
        case "l":
        case "L": {
          if (!engine) return;
          e.preventDefault();
          const dir = key === "j" || key === "J" ? -1 : 1;
          const rate = nextShuttleRate(shuttle?.rate ?? 0, engine.playing, dir);
          if (rate === 1) {
            stopShuttle();
            engine.play();
          } else runShuttle(store, engine, rate);
          return;
        }
        case "k":
        case "K":
          e.preventDefault();
          stopShuttle();
          engine?.pause();
          return;
        case "i":
        case "I":
        case "o":
        case "O": {
          const sel = store.getState().selection.filter((s) => s !== "captions");
          if (sel.length !== 1) return;
          e.preventDefault();
          const t = engine?.time ?? store.getState().playhead;
          const edge = key === "i" || key === "I" ? "in" : "out";
          const d0 = structuredClone(store.getState().doc);
          if (!edgeAtPlayhead(d0, sel[0], edge, t)) return; // only when the playhead is inside the item
          store.getState().edit(edge === "in" ? "Start at the playhead" : "End at the playhead", (d) => void edgeAtPlayhead(d, sel[0], edge, t));
          return;
        }
        case "m":
        case "M": {
          e.preventDefault();
          const t = engine?.time ?? store.getState().playhead;
          const fps = store.getState().doc.canvas.fps;
          const near = store.getState().doc.markers.some((m) => Math.abs(m.t - t) <= 0.5 / fps + 1e-6);
          store.getState().edit(near ? "Removed a marker" : "Added a marker", (d) => void toggleMarker(d, t, fps));
          return;
        }
        case "t":
        case "T": {
          e.preventDefault();
          const t = engine?.time ?? store.getState().playhead;
          let id = "";
          store.getState().edit("Added a text", (d) => void (id = addText(d, TEXT_PRESETS[0], t)));
          selectAdded(store, engine, id ? [id] : []);
          return;
        }
        case " ":
          if (onControl || role === "button") return;
          e.preventDefault();
          engine?.toggle();
          return;
        case "ArrowLeft":
        case "ArrowRight": {
          if (["slider", "radio", "tab", "group", "button", "menuitem", "menuitemradio"].includes(role)) return;
          e.preventDefault();
          if (!engine) return;
          engine.pause();
          const fps = store.getState().doc.canvas.fps;
          engine.seek(engine.time + (key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 1 / fps));
          return;
        }
        case "ArrowUp":
        case "ArrowDown": {
          if (["slider", "radio", "menuitem", "menuitemradio", "listbox", "option"].includes(role)) return;
          e.preventDefault();
          if (!engine) return;
          const doc = store.getState().doc;
          const list = [0, ...mainTrack(doc).items.slice(1).map((i) => i.start), ...doc.markers.map((m) => m.t), doc.duration].sort((a, b) => a - b);
          const t = engine.time;
          engine.pause();
          engine.seek(key === "ArrowUp" ? [...list].reverse().find((c) => c < t - 0.05) ?? 0 : list.find((c) => c > t + 0.05) ?? doc.duration);
          return;
        }
        case "Home":
        case "End":
          if (!engine || role === "slider") return;
          e.preventDefault();
          engine.pause();
          engine.seek(key === "Home" ? 0 : store.getState().doc.duration);
          return;
        case "s":
        case "S":
          e.preventDefault();
          if (!splitAtPlayhead(store, engine)) onCantSplit();
          return;
        case "Delete":
        case "Backspace":
          e.preventDefault();
          if (e.shiftKey) {
            rippleDeleteSelected(store);
            return;
          }
          deleteSelected(store);
          return;
        case "+":
        case "=":
          e.preventDefault();
          zoomTimeline("in");
          return;
        case "-":
        case "_":
          e.preventDefault();
          zoomTimeline("out");
          return;
        case "\\":
          e.preventDefault();
          zoomTimeline("fit");
          return;
        case "Escape":
          if (store.getState().selection.length) store.getState().select([]);
          return;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [store, engine, onCantSplit, onShowShortcuts]);
}
