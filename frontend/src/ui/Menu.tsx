import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, type LucideIcon } from "lucide-react";
import { Kbd } from "./Button";

export type MenuItem = {
  label: string;
  onSelect: () => void;
  icon?: LucideIcon;
  shortcut?: string;
  danger?: boolean;
  disabled?: boolean;
  /** Set on every item to make the menu a list of choices (menuitemradio) with a check on the chosen one. */
  checked?: boolean;
};

/**
 * A button that opens a list of actions. Arrow keys, Home and End move; Enter chooses; Escape,
 * Tab or a click outside closes it and puts focus back on the button.
 */
export function Menu({
  trigger,
  items,
  align = "start",
  label,
}: {
  /** Renders the button. Spread the props onto a <button>. */
  trigger: (props: {
    ref: (el: HTMLButtonElement | null) => void;
    "aria-haspopup": "menu";
    "aria-expanded": boolean;
    "aria-controls": string;
    onClick: () => void;
    onKeyDown: (e: KeyboardEvent) => void;
  }) => ReactNode;
  items: MenuItem[];
  align?: "start" | "end";
  /** Accessible name of the list, for menus of choices ("Shape"). */
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const button = useRef<HTMLButtonElement | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const firstFocus = useRef<"first" | "last">("first");
  const id = useId();

  const close = (refocus = true) => {
    setOpen(false);
    setPos(null);
    if (refocus) button.current?.focus();
  };

  const focusItem = (which: "first" | "last" | number) => {
    const els = [...(list.current?.querySelectorAll<HTMLButtonElement>("[role^=menuitem]:not(:disabled)") ?? [])];
    if (!els.length) return;
    const checkedAt = els.findIndex((el) => el.getAttribute("aria-checked") === "true");
    if (which === "first" && checkedAt >= 0) which = checkedAt;
    const i = which === "first" ? 0 : which === "last" ? els.length - 1 : (which + els.length) % els.length;
    els[i].focus();
  };

  useLayoutEffect(() => {
    if (!open || !button.current || !list.current) return;
    const r = button.current.getBoundingClientRect();
    const m = list.current.getBoundingClientRect();
    let top = r.bottom + 6;
    if (top + m.height > window.innerHeight - 8 && r.top - m.height - 6 > 8) top = r.top - m.height - 6;
    let left = align === "end" ? r.right - m.width : r.left;
    left = Math.min(Math.max(8, left), window.innerWidth - m.width - 8);
    setPos({ left, top });
    focusItem(firstFocus.current);
  }, [open, align]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!list.current?.contains(t) && !button.current?.contains(t)) close(false);
    };
    const onScroll = () => close(false);
    document.addEventListener("pointerdown", onDown);
    window.addEventListener("resize", onScroll);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      window.removeEventListener("resize", onScroll);
    };
  }, [open]);

  const onListKey = (e: KeyboardEvent) => {
    const els = [...(list.current?.querySelectorAll<HTMLButtonElement>("[role^=menuitem]:not(:disabled)") ?? [])];
    const i = els.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === "ArrowDown") focusItem(i + 1);
    else if (e.key === "ArrowUp") focusItem(i - 1);
    else if (e.key === "Home") focusItem("first");
    else if (e.key === "End") focusItem("last");
    else if (e.key === "Escape") close();
    else if (e.key === "Tab") close(false);
    else return;
    if (e.key !== "Tab") e.preventDefault();
  };

  return (
    <>
      {trigger({
        ref: (el) => {
          button.current = el;
        },
        "aria-haspopup": "menu",
        "aria-expanded": open,
        "aria-controls": id,
        onClick: () => {
          firstFocus.current = "first";
          if (open) close();
          else setOpen(true);
        },
        onKeyDown: (e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            firstFocus.current = e.key === "ArrowUp" ? "last" : "first";
            setOpen(true);
          }
        },
      })}
      {open && <MenuList listRef={list} id={id} label={label} items={items} pos={pos} onKeyDown={onListKey} onChosen={() => close()} />}
    </>
  );
}

function MenuList({ listRef, id, label, items, pos, onKeyDown, onChosen }: {
  listRef: React.RefObject<HTMLDivElement | null>;
  id?: string;
  label?: string;
  items: MenuItem[];
  pos: { left: number; top: number } | null;
  onKeyDown: (e: KeyboardEvent) => void;
  onChosen: () => void;
}) {
  return createPortal(
    <div
      ref={listRef}
      id={id}
      role="menu"
      aria-label={label}
      onKeyDown={onKeyDown}
      className="fixed z-[55] min-w-48 rounded-md border border-line bg-raised p-1 shadow-float"
      style={pos ?? { left: -9999, top: -9999 }}
    >
      {items.map((item) => {
        const Icon = item.icon;
        return (
          <button
            key={item.label}
            type="button"
            role={item.checked === undefined ? "menuitem" : "menuitemradio"}
            aria-checked={item.checked}
            tabIndex={-1}
            disabled={item.disabled}
            onClick={() => {
              onChosen();
              item.onSelect();
            }}
            className={`flex h-9 w-full items-center gap-2.5 rounded-sm px-2.5 text-left text-sm font-semibold transition-colors duration-100 hover:bg-line focus-visible:bg-line focus-visible:-outline-offset-2 disabled:opacity-45 pointer-coarse:h-11 ${
              item.danger ? "text-danger" : "text-paper"
            }`}
          >
            {item.checked !== undefined && <Check aria-hidden size={16} className={item.checked ? "text-amber-text" : "invisible"} />}
            {Icon && <Icon aria-hidden size={16} className={item.danger ? "" : "text-muted"} />}
            <span className="flex-1">{item.label}</span>
            {item.shortcut && <span className="pointer-coarse:hidden"><Kbd>{item.shortcut}</Kbd></span>}
          </button>
        );
      })}
    </div>,
    // Inside the page's main landmark, where screen readers look for content (focus moves into it anyway).
    document.getElementById("main") ?? document.body,
  );
}

function menuKeys(list: HTMLDivElement | null, e: KeyboardEvent, close: (refocus?: boolean) => void): void {
  const els = [...(list?.querySelectorAll<HTMLButtonElement>("[role^=menuitem]:not(:disabled)") ?? [])];
  if (!els.length) return;
  const i = els.indexOf(document.activeElement as HTMLButtonElement);
  const go = (k: number) => els[(k + els.length) % els.length].focus();
  if (e.key === "ArrowDown") go(i + 1);
  else if (e.key === "ArrowUp") go(i - 1);
  else if (e.key === "Home") go(0);
  else if (e.key === "End") go(els.length - 1);
  else if (e.key === "Escape") close();
  else if (e.key === "Tab") close(false);
  else return;
  if (e.key !== "Tab") e.preventDefault();
}

/**
 * A menu opened at a point: by a long press, a right click, or Shift+F10 / the menu key on the focused item.
 * It works like Menu: arrows move, Enter chooses, Escape or a click outside closes it and focus goes back.
 */
export function ContextMenu({ at, items, label, onClose }: {
  at: { x: number; y: number; returnTo?: HTMLElement | null } | null;
  items: MenuItem[];
  label: string;
  onClose: () => void;
}) {
  const list = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const close = (refocus = true) => {
    const back = at?.returnTo;
    setPos(null);
    onClose();
    if (refocus) back?.focus();
  };
  useLayoutEffect(() => {
    if (!at || !list.current) return;
    const m = list.current.getBoundingClientRect();
    const left = Math.min(Math.max(8, at.x), window.innerWidth - m.width - 8);
    const top = at.y + m.height > window.innerHeight - 8 ? Math.max(8, at.y - m.height) : at.y;
    setPos({ left, top });
    list.current.querySelector<HTMLButtonElement>("[role^=menuitem]:not(:disabled)")?.focus();
  }, [at]);
  useEffect(() => {
    if (!at) return;
    const onDown = (e: PointerEvent) => {
      if (!list.current?.contains(e.target as Node)) close(false);
    };
    const onResize = () => close(false);
    // After the press that opened it has ended, so it doesn't close at once.
    const id = window.setTimeout(() => document.addEventListener("pointerdown", onDown), 0);
    window.addEventListener("resize", onResize);
    return () => {
      window.clearTimeout(id);
      document.removeEventListener("pointerdown", onDown);
      window.removeEventListener("resize", onResize);
    };
  });
  if (!at) return null;
  return <MenuList listRef={list} label={label} items={items} pos={pos} onKeyDown={(e) => menuKeys(list.current, e, close)} onChosen={() => close()} />;
}
