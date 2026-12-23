// Undo and redo for the editor's settings. Quick changes of the same kind (dragging a handle, typing,
// moving a slider) count as one step.
import { useCallback, useRef, useState } from "react";

const MERGE_MS = 900;
const LIMIT = 200;

type Stack<T> = { past: T[]; present: T; future: T[] };

export function useHistory<T>(initial: T) {
  const [stack, setStack] = useState<Stack<T>>({ past: [], present: initial, future: [] });
  const last = useRef<{ kind: string; at: number } | null>(null);

  /** Change the settings. Changes with the same `kind` close together are merged into one undo step. */
  const set = useCallback((update: T | ((prev: T) => T), kind = "") => {
    setStack((s) => {
      const next = typeof update === "function" ? (update as (p: T) => T)(s.present) : update;
      if (Object.is(next, s.present)) return s;
      const now = Date.now();
      const merge = kind !== "" && last.current?.kind === kind && now - last.current.at < MERGE_MS;
      last.current = { kind, at: now };
      if (merge) return { ...s, present: next, future: [] };
      return { past: [...s.past, s.present].slice(-LIMIT), present: next, future: [] };
    });
  }, []);

  const undo = useCallback(() => {
    last.current = null;
    setStack((s) => (s.past.length ? { past: s.past.slice(0, -1), present: s.past[s.past.length - 1], future: [s.present, ...s.future] } : s));
  }, []);

  const redo = useCallback(() => {
    last.current = null;
    setStack((s) => (s.future.length ? { past: [...s.past, s.present], present: s.future[0], future: s.future.slice(1) } : s));
  }, []);

  /** Start over from `value` with no history (after loading). */
  const replaceAll = useCallback((value: T) => {
    last.current = null;
    setStack({ past: [], present: value, future: [] });
  }, []);

  return { value: stack.present, set, undo, redo, replaceAll, canUndo: stack.past.length > 0, canRedo: stack.future.length > 0 };
}
