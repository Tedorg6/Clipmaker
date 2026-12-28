// The export queue, shared by every screen: one live connection to /api/exports/events while anything shows it.
// Exports run in the background (the worker's export lane), so the editor stays free while one runs.
import { useEffect, useSyncExternalStore } from "react";
import { api, type ExportOut } from "../api/client";

type Change = (e: ExportOut, before: string | undefined) => void;

let queue: ExportOut[] = [];
let source: EventSource | null = null;
let users = 0;
const listeners = new Set<() => void>();
const changeListeners = new Set<Change>();
const seen = new Map<number, string>();
/** Exports started from this window: one that is already done the first time it's seen still counts as landing. */
const mine = new Set<number>();

const ACTIVE = new Set(["queued", "running"]);
export const isActive = (e: ExportOut) => ACTIVE.has(e.status);

function publish(next: ExportOut[]) {
  for (const e of next) {
    const before = seen.get(e.id);
    seen.set(e.id, e.status);
    if (before === e.status) continue;
    if (before !== undefined || mine.has(e.id)) changeListeners.forEach((f) => f(e, before));
  }
  queue = next;
  listeners.forEach((l) => l());
}

function connect() {
  if (source || typeof EventSource === "undefined") return;
  source = new EventSource("/api/exports/events");
  source.onmessage = (m) => {
    try {
      publish(JSON.parse(m.data) as ExportOut[]);
    } catch {
      /* a broken message: the next one replaces it */
    }
  };
}

function subscribe(l: () => void) {
  listeners.add(l);
  users += 1;
  connect();
  return () => {
    listeners.delete(l);
    users -= 1;
    if (users === 0 && source) {
      source.close();
      source = null;
    }
  };
}

/** The exports in the queue, and those finished in the last minute. */
export function useExportQueue(): ExportOut[] {
  return useSyncExternalStore(subscribe, () => queue, () => queue);
}

/** Called when an export changes status (queued, running, done, failed, cancelled), once per change. */
export function useExportChanges(f: Change): void {
  useEffect(() => {
    changeListeners.add(f);
    return () => void changeListeners.delete(f);
  }, [f]);
}

/** After starting exports here: follow them (so a fast one still lands) and show them in the queue at once. */
export async function followExports(started: ExportOut[]): Promise<void> {
  for (const e of started) mine.add(e.id);
  try {
    publish(await api.exportQueue());
  } catch {
    /* the live connection catches up */
  }
}

/** Follow one export (a quick preview, a cover) until it's finished. Resolves with the finished export. */
export function watchExport(id: number, onProgress: (e: ExportOut) => void, signal?: AbortSignal): Promise<ExportOut> {
  return new Promise((resolve, reject) => {
    const es = new EventSource(`/api/exports/${id}/events`);
    const stop = () => es.close();
    signal?.addEventListener("abort", () => {
      stop();
      reject(new DOMException("stopped", "AbortError"));
    });
    es.onmessage = (m) => {
      const e = JSON.parse(m.data) as ExportOut;
      onProgress(e);
      if (!isActive(e)) {
        stop();
        resolve(e);
      }
    };
    es.addEventListener("deleted", () => {
      stop();
      reject(new Error("The export was removed."));
    });
  });
}

/** "about 40 s", "about 2 min". */
