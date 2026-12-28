import type { ReactNode } from "react";
import { Button } from "../ui";

/** What a drawer shows while the clip has nothing of its kind yet: one line, and one thing to try. */
export function DrawerEmpty({ title, children, action, onAction }: { title: string; children: ReactNode; action: string; onAction: () => void }) {
  return (
    <div className="rounded-md border border-dashed border-line px-3 py-2.5">
      <p className="text-sm"><span className="font-semibold text-paper">{title}</span> <span className="text-muted">{children}</span></p>
      <Button size="sm" className="mt-2" onClick={onAction}>{action}</Button>
    </div>
  );
}
