// First-time help in the editor: the list of keyboard shortcuts (?) and a four-step tour of the preview,
// timeline, tools and export, shown the first time the editor opens and again from the Help menu.
import { Fragment, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Button, Dialog, Kbd } from "../ui";
import { modKey, SHORTCUTS } from "./keys";

export const TOUR_KEY = "clipmaker-tour-done";

export function tourSeen(): boolean {
  try {
    return localStorage.getItem(TOUR_KEY) === "1";
  } catch {
    return true;
  }
}

function keyText(k: string): string {
  return k.replace(/\bMod\b/g, modKey());
}

export function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog wide open={open} title="Keyboard shortcuts" onClose={onClose} actions={<Button onClick={onClose}>Close</Button>}>
      <p className="mb-3 text-sm">They don't work while you're typing in a box.</p>
      <table className="w-full text-sm">
        <tbody>
          {SHORTCUTS.map((s) => (
            <tr key={s.label} className="border-t border-line">
              <td className="py-1.5 pr-3 text-paper">{s.label}</td>
              <td className="whitespace-nowrap py-1.5 text-right">
                {s.keys.map((k, i) => (
                  <Fragment key={k}>
                    {i > 0 && <span className="px-1 text-muted">{s.label.includes(";") ? ";" : ","}</span>}
                    {keyText(k).split(" ").map((part, j) => (
                      <Fragment key={j}>
                        {j > 0 && <span className="px-0.5 text-muted">+</span>}
                        <Kbd>{part}</Kbd>
                      </Fragment>
                    ))}
                  </Fragment>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Dialog>
  );
}

type Step = { target: string; title: string; text: string; touch?: string };

/** What each step points at: elements marked with data-tour. */
export const TOUR_STEPS: Step[] = [
  { target: "preview", title: "The preview", text: "Your clip, the way it will export. Space plays it. Drag text and stickers on it to place them.",
    touch: "Your clip, the way it will export. Drag text and stickers on it to place them." },
  { target: "timeline", title: "The timeline", text: "The clip is made of pieces of the video. Drag an edge to trim, press S to split at the playhead, and Delete to remove a piece. Undo is always there.",
    touch: "The clip is made of pieces of the video. Drag an edge to trim; Split cuts at the playhead. Undo is always there." },
  { target: "tools", title: "Tools", text: "Captions, text, stickers, music, looks, effects and more. Ctrl+K finds any of them by name.",
    touch: "Captions, text, stickers, music, looks, effects and more. Each one opens under the preview." },
  { target: "export", title: "Export", text: "When it looks right, export it. Exports run in the background, so you can keep editing." },
];

/**
 * The tour: the step's part of the editor stays lit, the rest dims, and a card says what it is.
 * Escape or "Skip the tour" ends it. Nothing in the editor changes.
 */
export function Tour({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [step, setStep] = useState(0);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const focused = useRef(-1);
  const titleId = useId();
  const touch = typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches;
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);

  const finish = useCallback(() => {
    try {
      localStorage.setItem(TOUR_KEY, "1");
    } catch {
      /* private mode: it shows again next time */
    }
    setStep(0);
    onClose();
  }, [onClose]);

  // Where the step's target is; again when the window changes size.
  useLayoutEffect(() => {
    if (!open) return;
    const measure = () => {
      const el = [...document.querySelectorAll<HTMLElement>(`[data-tour="${TOUR_STEPS[step].target}"]`)].find((e) => e.offsetParent !== null);
      setRect(el ? el.getBoundingClientRect() : null);
    };
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [open, step]);

  // The card goes below the target when there's room, otherwise above it, otherwise in the middle.
  useLayoutEffect(() => {
    if (!open || !card.current) return;
    const c = card.current.getBoundingClientRect();
    const gap = 12;
    const W = window.innerWidth;
    const H = window.innerHeight;
    if (!rect) return setPos({ left: (W - c.width) / 2, top: (H - c.height) / 2 });
    let top = rect.bottom + gap;
    if (top + c.height > H - 8) top = rect.top - c.height - gap;
    if (top < 8) top = Math.max(8, Math.min(H - c.height - 8, rect.top + rect.height / 2 - c.height / 2));
    const left = Math.max(8, Math.min(W - c.width - 8, rect.left + rect.width / 2 - c.width / 2));
    setPos({ left, top });
  }, [open, rect, step]);

  useEffect(() => {
    // Once per step, when the card has its place: focus on Next.
    if (!open || !pos || focused.current === step) return;
    focused.current = step;
    card.current?.querySelector<HTMLButtonElement>("[data-next]")?.focus();
  }, [open, step, pos]);
  useEffect(() => {
    if (!open) focused.current = -1;
  }, [open]);

  if (!open) return null;
  const s = TOUR_STEPS[step];
  const last = step === TOUR_STEPS.length - 1;
  const pad = 6;
  return (
    <div className="fixed inset-0 z-50" onKeyDown={(e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        finish();
      }
      if (e.key === "Tab") {
        // Focus stays on the card's two buttons.
        const buttons = [...(card.current?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
        const i = buttons.indexOf(document.activeElement as HTMLButtonElement);
        e.preventDefault();
        buttons[(i + (e.shiftKey ? -1 : 1) + buttons.length) % buttons.length]?.focus();
      }
    }}>
      {rect ? (
        <div aria-hidden className="pointer-events-none absolute rounded-lg ring-2 ring-amber shadow-[0_0_0_9999px_var(--scrim)]"
          style={{ left: rect.left - pad, top: rect.top - pad, width: rect.width + pad * 2, height: rect.height + pad * 2 }} />
      ) : (
        <div aria-hidden className="absolute inset-0 bg-scrim" />
      )}
      <div
        ref={card}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="absolute w-[min(22rem,calc(100vw-1rem))] rounded-lg border border-line bg-panel p-4 text-paper shadow-float"
        style={pos ?? { left: 0, top: 0, visibility: "hidden" }}
      >
        <p className="text-xs font-semibold text-muted tabular-nums">{step + 1} of {TOUR_STEPS.length}</p>
        <h2 id={titleId} className="mt-1 font-display text-lg font-semibold">{s.title}</h2>
        <p className="mt-1 text-sm text-muted">{(touch && s.touch) || s.text.replace("Ctrl+K", `${modKey()}+K`)}</p>
        <div className="mt-4 flex items-center justify-end gap-2 [&>*:first-child:not(:last-child)]:mr-auto">
          {!last && <Button size="sm" variant="quiet" onClick={finish}>Skip the tour</Button>}
          <Button data-next size="sm" variant="primary" onClick={() => (last ? finish() : setStep(step + 1))}>{last ? "Start editing" : "Next"}</Button>
        </div>
      </div>
    </div>
  );
}
