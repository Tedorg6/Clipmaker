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
      {open &&
        createPortal(
          <div
            ref={list}
            id={id}
            role="menu"
            aria-label={label}
            onKeyDown={onListKey}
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
                    close();
                    item.onSelect();
                  }}
                  className={`flex h-9 w-full items-center gap-2.5 rounded-sm px-2.5 text-left text-sm font-semibold transition-colors duration-100 hover:bg-line focus-visible:bg-line focus-visible:-outline-offset-2 disabled:opacity-45 pointer-coarse:h-11 ${
                    item.danger ? "text-danger" : "text-paper"
                  }`}
                >
                  {item.checked !== undefined && <Check aria-hidden size={16} className={item.checked ? "text-amber-text" : "invisible"} />}
                  {Icon && <Icon aria-hidden size={16} className={item.danger ? "" : "text-muted"} />}
                  <span className="flex-1">{item.label}</span>
                  {item.shortcut && <Kbd>{item.shortcut}</Kbd>}
                </button>
              );
            })}
          </div>,
          document.body,
        )}
    </>
  );
}
