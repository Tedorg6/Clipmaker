// History: every change by name (click one to go back to it), and restore points kept by ClipMaker (every
// few minutes while you work and before each export), which survive closing the editor.
import { useEffect, useState } from "react";
import { api, toFriendly, type SnapshotOut } from "../api/client";
import { Button, toast } from "../ui";
import type { Doc } from "./doc";
import { Section } from "./panel-parts";
import { redo, undo, useEditor, useHistory, type EditorStore } from "./store";

const REASONS: Record<string, string> = { autosave: "While you worked", export: "Before an export", "before restore": "Before going back" };

function when(seconds: number): string {
  const d = new Date(seconds * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export default function History({ store, onFirstCut }: { store: EditorStore; onFirstCut: () => void }) {
  const past = useHistory(store, (s) => s.pastStates);
  const future = useHistory(store, (s) => s.futureStates);
  const label = useEditor(store, (s) => s.label);
  const clipId = useEditor(store, (s) => s.clipId);
  const [points, setPoints] = useState<SnapshotOut[] | null>(null);
  const [busy, setBusy] = useState<number | null>(null);

  useEffect(() => {
    let alive = true;
    api.snapshots(clipId).then((s) => alive && setPoints(s)).catch(() => alive && setPoints([]));
    return () => {
      alive = false;
    };
  }, [clipId]);

  const restore = async (p: SnapshotOut) => {
    setBusy(p.id);
    try {
      const out = await api.restoreSnapshot(clipId, p.id);
      store.getState().replaceDoc(out.document as Doc, out.version, "Went back to a restore point");
      toast("Back to how the clip was then. The version before is kept as a restore point.");
      setPoints(await api.snapshots(clipId));
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setBusy(null);
    }
  };

  // Newest first: undone changes (the furthest redo at the top), then now, then earlier steps. zundo keeps the
  // next redo at the end of futureStates and the last undo at the end of pastStates.
  const futureRows = future.map((f, i) => ({ label: f.label, steps: future.length - i }));
  const pastRows = past.map((p, i) => ({ label: p.label, steps: past.length - i })).reverse();

  return (
    <div>
      <Section title="Changes">
        <ol className="max-h-72 space-y-0.5 overflow-y-auto text-sm" aria-label="Changes, newest first">
          {futureRows.map((r) => (
            <li key={`f${r.steps}`}>
              <button type="button" className="w-full rounded px-2 py-1 text-left text-muted line-through decoration-muted/60 hover:bg-raised" onClick={() => redo(store, r.steps)}>
                {r.label}
              </button>
            </li>
          ))}
          <li>
            <span aria-current="step" className="block w-full rounded bg-raised px-2 py-1 font-semibold text-paper">
              {label}
            </span>
          </li>
          {pastRows.map((r) => (
            <li key={`p${r.steps}`}>
              <button type="button" className="w-full rounded px-2 py-1 text-left hover:bg-raised" onClick={() => undo(store, r.steps)}>
                {r.label}
              </button>
            </li>
          ))}
        </ol>
        <p className="text-sm text-muted">Undone changes are crossed out until you make a new one.</p>
      </Section>
      <Section title="Restore points">
        {points === null ? (
          <p className="text-sm text-muted">Loading…</p>
        ) : points.length === 0 ? (
          <p className="text-sm text-muted">ClipMaker keeps one every few minutes while you work, and one before each export.</p>
        ) : (
          <ul className="max-h-64 space-y-1 overflow-y-auto text-sm">
            {points.map((p) => (
              <li key={p.id} className="flex items-center gap-2 rounded px-2 py-1 hover:bg-raised">
                <span className="flex-1">
                  {REASONS[p.reason] ?? "Saved"} <span className="text-muted">· {when(p.created_at)}</span>
                </span>
                <Button size="sm" variant="quiet" busy={busy === p.id} onClick={() => void restore(p)}>
                  Go back
                </Button>
              </li>
            ))}
          </ul>
        )}
        <Button size="sm" onClick={onFirstCut}>
          Back to the first cut
        </Button>
      </Section>
    </div>
  );
}
