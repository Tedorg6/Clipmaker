import { useEffect, useId, useRef, useState, type ReactNode } from "react";

/** A modal dialog (the browser's own, so focus stays inside and Escape closes it). */
export function Dialog({
  open,
  title,
  children,
  onClose,
  actions,
  wide = false,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  onClose: () => void;
  actions: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  // When the middle scrolls, it is a Tab stop, so the keyboard can scroll it too.
  const body = useRef<HTMLDivElement>(null);
  const [scrolls, setScrolls] = useState(false);
  useEffect(() => {
    const el = body.current;
    if (!el || !open) return;
    const measure = () => setScrolls(el.scrollHeight > el.clientHeight + 1);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    for (const child of Array.from(el.children)) ro.observe(child);
    return () => ro.disconnect();
  }, [open, children]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onCancel={onClose}
      aria-labelledby={titleId}
      className={`m-auto max-h-[calc(100dvh-2rem)] overflow-hidden rounded-lg border border-line bg-panel p-0 text-paper shadow-float backdrop:bg-scrim ${
        wide ? "w-[min(94vw,40rem)]" : "w-[min(92vw,28rem)]"
      }`}
    >
      {/* The title and the buttons stay in view; only the middle scrolls when it's taller than the screen. */}
      <div className="flex max-h-[calc(100dvh-2rem-2px)] flex-col py-6">
        <h2 id={titleId} className="px-6 font-display text-xl font-semibold">
          {title}
        </h2>
        <div
          ref={body}
          tabIndex={scrolls ? 0 : undefined}
          role={scrolls ? "region" : undefined}
          aria-label={scrolls ? title : undefined}
          className="mt-2 min-h-0 overflow-y-auto px-6 py-1 text-base text-muted focus-visible:-outline-offset-2"
        >
          {children}
        </div>
        <div className="mt-5 flex flex-wrap justify-end gap-3 px-6">{actions}</div>
      </div>
    </dialog>
  );
}
