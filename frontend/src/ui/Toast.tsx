import { useEffect, useState } from "react";
import { Check } from "lucide-react";

type ToastItem = { id: number; text: string; action?: { label: string; onClick: () => void } };

let push: ((item: Omit<ToastItem, "id">) => void) | null = null;

/** A short message at the bottom of the screen: "Exported", "Saved", with an optional action. */
export function toast(text: string, action?: { label: string; onClick: () => void }) {
  push?.({ text, action });
}

export function Toasts() {
  const [items, setItems] = useState<ToastItem[]>([]);
  useEffect(() => {
    push = (item) => {
      const id = Date.now() + Math.random();
      setItems((xs) => [...xs.slice(-2), { ...item, id }]);
      setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), item.action ? 7000 : 4500);
    };
    return () => {
      push = null;
    };
  }, []);
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex flex-col items-center gap-2 px-4">
      {items.map((t) => (
        <div key={t.id} className="pointer-events-auto flex items-center gap-3 rounded-md border border-line bg-raised py-2.5 pl-3 pr-2.5 text-base text-paper shadow-float">
          <Check aria-hidden size={18} className="text-ok" />
          <span>{t.text}</span>
          {t.action && (
            <button
              type="button"
              onClick={t.action.onClick}
              className="rounded-sm px-2 py-1 text-sm font-semibold text-amber-text underline-offset-2 hover:underline"
            >
              {t.action.label}
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
