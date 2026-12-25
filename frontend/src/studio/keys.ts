// Keyboard shortcuts for the editor. Keys meant for a focused control (typing in a box, arrows on a slider
// or a timeline clip) are left to that control.
import { useEffect } from "react";
import { mainTrack } from "./doc";
import { duplicateItem, newId, removeItems, split } from "./ops";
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
  const sel = store.getState().selection.filter((s) => s !== "captions");
  if (!sel.length) return;
  const all = mainTrack(store.getState().doc).items.length;
  if (sel.length >= all) return; // a clip keeps at least one piece
  store.getState().edit(sel.length > 1 ? "Deleted pieces" : "Deleted a piece", (d) => void removeItems(d, sel));
  store.getState().select([]);
}

export function useShortcuts(store: EditorStore, engine: PreviewEngine | null, onCantSplit: () => void): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key;
      if (mod && (key === "z" || key === "Z" || key === "y")) {
        if (isTyping(e.target)) return;
        e.preventDefault();
        if (key === "y" || e.shiftKey) redo(store);
        else undo(store);
        return;
      }
      if (mod && (key === "d" || key === "D")) {
        if (isTyping(e.target)) return;
        const sel = store.getState().selection.filter((s) => s !== "captions");
        if (sel.length !== 1) return;
        e.preventDefault();
        store.getState().edit("Duplicated a piece", (d) => {
          const id = duplicateItem(d, sel[0], newId(d, "v"));
          if (id) store.getState().select([id]);
        });
        return;
      }
      if (mod || e.altKey || isTyping(e.target)) return;
      const target = e.target as HTMLElement | null;
      const role = target?.getAttribute?.("role") ?? "";
      const onControl = !!target && (target.tagName === "BUTTON" || target.tagName === "A" || ["radio", "tab", "checkbox", "switch", "menuitem", "menuitemradio"].includes(role));
      switch (key) {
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
          const list = [0, ...mainTrack(doc).items.slice(1).map((i) => i.start), doc.duration];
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
  }, [store, engine, onCantSplit]);
}
