import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Kbd } from "./Button";

/**
 * A short label that appears above (or below, if there's no room) its trigger: after a moment of
 * hovering, or at once when the trigger gets keyboard focus. Escape hides it.
 * The trigger keeps its own accessible name; the tooltip only repeats it visually.
 */
export function Tooltip({
  content,
  shortcut,
  children,
  delay = 450,
  className = "inline-flex",
}: {
  content: ReactNode;
  shortcut?: string;
  children: ReactNode;
  delay?: number;
  /** The wrapper's layout: inline by default; "flex w-full" or "block" when the trigger fills its cell. */
  className?: string;
}) {
  const wrap = useRef<HTMLSpanElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const id = useId();

  const hide = useCallback(() => {
    window.clearTimeout(timer.current);
    setOpen(false);
    setPos(null);
  }, []);

  const showSoon = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(true), delay);
  };

  useLayoutEffect(() => {
    if (!open || !wrap.current || !tip.current) return;
    const r = wrap.current.getBoundingClientRect();
    const t = tip.current.getBoundingClientRect();
    const gap = 8;
    let top = r.top - t.height - gap;
    if (top < 4) top = r.bottom + gap;
    const left = Math.min(Math.max(4, r.left + r.width / 2 - t.width / 2), window.innerWidth - t.width - 4);
    setPos({ left, top });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && hide();
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", hide, true);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", hide, true);
    };
  }, [open, hide]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  return (
    <span
      ref={wrap}
      className={className}
      onPointerEnter={(e) => e.pointerType === "mouse" && showSoon()}
      onPointerLeave={hide}
      onPointerDown={hide}
      onFocus={(e) => {
        if ((e.target as HTMLElement).matches(":focus-visible")) setOpen(true);
      }}
      onBlur={hide}
    >
      {children}
      {open &&
        createPortal(
          <div
            ref={tip}
            id={id}
            aria-hidden
            className="pointer-events-none fixed z-[60] flex items-center gap-2 rounded-md bg-raised px-2.5 py-1.5 text-sm font-semibold text-paper shadow-float"
            style={pos ? { left: pos.left, top: pos.top } : { left: -9999, top: -9999 }}
          >
            {content}
            {shortcut && <Kbd>{shortcut}</Kbd>}
          </div>,
          document.body,
        )}
    </span>
  );
}
