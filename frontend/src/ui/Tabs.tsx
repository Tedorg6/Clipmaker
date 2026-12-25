import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { rovingKeys } from "./Segmented";

export type TabDef<T extends string> = { id: T; label: string; icon?: LucideIcon };

/** A tab list (arrow keys move and choose). Pair each tab with a <TabPanel> using the same idPrefix. */
export function Tabs<T extends string>({
  label,
  tabs,
  value,
  onChange,
  idPrefix,
  className = "",
}: {
  label: string;
  tabs: TabDef<T>[];
  value: T;
  onChange: (v: T) => void;
  idPrefix: string;
  className?: string;
}) {
  const ids = tabs.map((t) => t.id);
  return (
    <div role="tablist" aria-label={label} className={`flex min-w-0 gap-1 border-b border-line ${className}`}>
      {tabs.map((t) => {
        const on = t.id === value;
        const Icon = t.icon;
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`${idPrefix}-tab-${t.id}`}
            aria-selected={on}
            aria-controls={`${idPrefix}-panel-${t.id}`}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.id)}
            onKeyDown={(e) => rovingKeys(e, ids, value, onChange)}
            className={`relative -mb-px inline-flex h-10 items-center gap-2 whitespace-nowrap border-b-2 px-3 text-sm font-semibold transition-colors duration-150 pointer-coarse:h-11 ${
              on ? "border-amber text-paper" : "border-transparent text-muted hover:text-paper"
            }`}
          >
            {Icon && <Icon aria-hidden size={16} />}
            {t.label}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({ id, idPrefix, value, children, className = "" }: { id: string; idPrefix: string; value: string; children: ReactNode; className?: string }) {
  if (id !== value) return null;
  return (
    <div role="tabpanel" id={`${idPrefix}-panel-${id}`} aria-labelledby={`${idPrefix}-tab-${id}`} tabIndex={0} className={className}>
      {children}
    </div>
  );
}
