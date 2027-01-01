import { useSyncExternalStore } from "react";
import { toFriendly, uploadFile, type ClipOptions, type FriendlyError } from "./api/client";

/** A file waiting to be uploaded, or being uploaded, before it joins the queue. */
export type PendingUpload = { key: number; name: string; progress: number; started: boolean };

type Entry = PendingUpload & { file: File; options: ClipOptions; abort?: () => void };

// Several files are uploaded one after another, whichever screen is open, so leaving Home doesn't drop them.
let entries: Entry[] = [];
let shown: PendingUpload[] = [];
let lastKey = 0;
const listeners = new Set<() => void>();
const doneListeners = new Set<(error: FriendlyError | null, name: string) => void>();

function changed(next: Entry[]) {
  entries = next;
  shown = entries.map(({ key, name, progress, started }) => ({ key, name, progress, started }));
  listeners.forEach((l) => l());
}

function pump() {
  const next = entries[0];
  if (!next || next.started) return;
  const job = uploadFile(next.file, next.options, (p) => changed(entries.map((u) => (u.key === next.key ? { ...u, progress: p } : u))));
  changed(entries.map((u) => (u.key === next.key ? { ...u, started: true, abort: job.abort } : u)));
  job.promise
    .then(() => doneListeners.forEach((l) => l(null, next.name)))
    .catch((err) => {
      const f = toFriendly(err);
      if (f.code !== "cancelled") doneListeners.forEach((l) => l(f, next.name));
    })
    .finally(() => {
      changed(entries.filter((u) => u.key !== next.key));
      pump();
    });
}

export function queueUploads(files: File[], options: ClipOptions) {
  changed([...entries, ...files.map((file) => ({ key: ++lastKey, name: file.name, progress: 0, started: false, file, options }))]);
  pump();
}

export function cancelUpload(key: number) {
  const u = entries.find((x) => x.key === key);
  if (u?.started) u.abort?.();
  else changed(entries.filter((x) => x.key !== key));
}

/** Called after each upload ends: with null when it joined the queue, or with what went wrong. */
export function onUploadDone(f: (error: FriendlyError | null, name: string) => void): () => void {
  doneListeners.add(f);
  return () => doneListeners.delete(f);
}

export function useUploads(): PendingUpload[] {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => shown,
  );
}
