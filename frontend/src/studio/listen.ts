// Listen to a song, a sound or the Clean up voice sample from a drawer or the inspector: one at a time, outside
// the timeline (the preview keeps its own sound). Starting another stops the one playing.
import { useEffect, useSyncExternalStore } from "react";

let player: HTMLAudioElement | null = null;
let current: string | null = null;
let ownedUrl: string | null = null;
const listeners = new Set<() => void>();

function changed(): void {
  for (const fn of listeners) fn();
}

export function stopListening(): void {
  player?.pause();
  player = null;
  current = null;
  if (ownedUrl) URL.revokeObjectURL(ownedUrl);
  ownedUrl = null;
  changed();
}

/** Play `url` (named `id`), or stop it if it is the one playing. A blob URL made for it is let go afterwards. */
export function listen(id: string, url: string, owned = false): void {
  const same = current === id;
  stopListening();
  if (same) return;
  const a = new Audio(url);
  player = a;
  current = id;
  if (owned) ownedUrl = url;
  a.addEventListener("ended", () => player === a && stopListening());
  a.addEventListener("error", () => player === a && stopListening());
  void a.play().catch(() => player === a && stopListening());
  changed();
}

/** Which sound is playing (its id), kept up to date. Stops it when the component that started it goes. */
export function useListening(): string | null {
  const now = useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => void listeners.delete(fn);
    },
    () => current,
  );
  useEffect(() => stopListening, []);
  return now;
}
