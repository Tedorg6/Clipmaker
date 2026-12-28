// An item's menu on the timeline: a long press on a phone, a right click, or Shift+F10 (or the menu key) on the
// focused item. It holds the same actions as the keys: split, duplicate, copy, paste, delete, and delete and
// close the gap. Every item element carries data-item={id}, so one set of handlers on the timeline serves
// all lanes.
import { useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import { ClipboardPaste, Copy, CopyPlus, Scissors, Trash2, type LucideIcon } from "lucide-react";
import type { MenuItem } from "../ui";
import { mainTrack } from "./doc";
import { copyOf } from "./edit-ops";
import { canPaste, copySelected, deleteSelected, duplicateSelected, modKey, pasteAtPlayhead, rippleDeleteSelected, splitAtPlayhead } from "./keys";
import { isInset } from "./motion-ops";
import { isLayer } from "./overlay-ops";
import type { PreviewEngine } from "./preview/engine";
import { isSound } from "./sound-ops";
import type { EditorStore } from "./store";

const HOLD_MS = 500;
const SLOP_PX = 8;

type At = { x: number; y: number; returnTo?: HTMLElement | null };

export function itemMenuItems(store: EditorStore, engine: PreviewEngine | null, onCantSplit: () => void): { label: string; items: MenuItem[] } {
  const { doc, selection } = store.getState();
  const sel = selection.filter((s) => s !== "captions");
  const first = sel[0];
  const kind = !first ? "piece" : isSound(doc, first) ? "sound" : isLayer(doc, first) ? "layer" : isInset(doc, first) ? "inset" : "piece";
  const pieces = mainTrack(doc).items.length;
  const item = (label: string, icon: LucideIcon, shortcut: string, onSelect: () => void, disabled = false, danger = false): MenuItem => ({ label, icon, shortcut, onSelect, disabled, danger });
  const mod = modKey();
  const items: MenuItem[] = [];
  if (kind === "piece") items.push(item("Split at the playhead", Scissors, "S", () => void (splitAtPlayhead(store, engine) || onCantSplit())));
  items.push(
    item("Duplicate", CopyPlus, `${mod}+D`, () => void duplicateSelected(store), sel.length !== 1 || kind === "sound" || kind === "inset"),
    item("Copy", Copy, `${mod}+C`, () => void copySelected(store), copyOf(doc, sel) === null),
  );
  // Paste only once something was copied: a greyed-out item would be one more line to read.
  if (canPaste()) items.push(item("Paste at the playhead", ClipboardPaste, `${mod}+V`, () => void pasteAtPlayhead(store, engine)));
  items.push(
    item("Delete", Trash2, "Delete", () => deleteSelected(store), !sel.length || (kind === "piece" && sel.length >= pieces), true),
    item("Delete and close the gap", Trash2, "Shift+Delete", () => rippleDeleteSelected(store), !sel.length || (kind === "piece" && sel.length >= pieces) || kind === "inset", true),
  );
  const label = { piece: "Piece", layer: "Layer", sound: "Sound", inset: "Inset" }[kind];
  return { label: sel.length > 1 ? `${sel.length} selected` : label, items };
}

export function useItemMenu(store: EditorStore, engine: PreviewEngine | null, onCantSplit: () => void, cancelDrag: () => void) {
  const [at, setAt] = useState<At | null>(null);
  const hold = useRef<{ timer: number; x: number; y: number; opened: boolean } | null>(null);

  const itemOf = (target: EventTarget | null): HTMLElement | null => (target instanceof Element ? target.closest<HTMLElement>("[data-item]") : null);
  const open = (el: HTMLElement, point: At) => {
    const id = el.dataset.item!;
    if (!store.getState().selection.includes(id)) store.getState().select([id]);
    setAt({ ...point, returnTo: el });
  };
  const stopHold = () => {
    if (hold.current) window.clearTimeout(hold.current.timer);
  };

  const handlers = {
    onPointerDownCapture: (e: PointerEvent) => {
      stopHold();
      hold.current = null;
      if (e.pointerType !== "touch") return;
      const el = itemOf(e.target);
      if (!el) return;
      const { clientX: x, clientY: y } = e;
      hold.current = {
        x, y, opened: false,
        timer: window.setTimeout(() => {
          if (!hold.current) return;
          hold.current.opened = true;
          cancelDrag(); // the press was for the menu, not for moving the item
          open(el, { x, y });
        }, HOLD_MS),
      };
    },
    onPointerMoveCapture: (e: PointerEvent) => {
      if (hold.current && !hold.current.opened && Math.hypot(e.clientX - hold.current.x, e.clientY - hold.current.y) > SLOP_PX) stopHold();
    },
    onPointerUpCapture: () => stopHold(),
    onPointerCancelCapture: () => stopHold(),
    onContextMenu: (e: MouseEvent) => {
      const el = itemOf(e.target);
      if (!el) return;
      e.preventDefault();
      if (hold.current?.opened) return; // a phone sends this too after a long press
      stopHold();
      open(el, { x: e.clientX, y: e.clientY });
    },
    onKeyDownCapture: (e: KeyboardEvent) => {
      if (!(e.key === "ContextMenu" || (e.shiftKey && e.key === "F10"))) return;
      const el = itemOf(e.target);
      if (!el) return;
      e.preventDefault();
      e.stopPropagation();
      const r = el.getBoundingClientRect();
      open(el, { x: r.left, y: r.bottom + 4 });
    },
  };

  const menu = at ? itemMenuItems(store, engine, onCantSplit) : { label: "", items: [] };
  return { at, items: menu.items, label: `${menu.label} actions`, close: () => setAt(null), handlers };
}
