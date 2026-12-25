// Saving: about a second after the last change the document goes to the server with the version it
// builds on. A copy also waits in this browser until the server has it, so closing the tab or a crash
// loses at most the last moment. If another window saved first, the editor offers to reload.
import { api, ApiError, toFriendly } from "../api/client";
import type { Doc } from "./doc";
import type { EditorStore } from "./store";

export const SAVE_DELAY = 1000;
const RETRY_MAX = 15000;

type Unsaved = { base: number; doc: Doc; at: number };

const key = (clipId: number) => `clipmaker-unsaved-${clipId}`;

export function readUnsaved(clipId: number): Unsaved | null {
  try {
    const raw = localStorage.getItem(key(clipId));
    return raw ? (JSON.parse(raw) as Unsaved) : null;
  } catch {
    return null;
  }
}

/** Forget the copy of unsaved changes (they were saved after all, or thrown away). */
export function clearUnsaved(clipId: number): void {
  writeUnsaved(clipId, null);
}

function writeUnsaved(clipId: number, value: Unsaved | null): void {
  try {
    if (value) localStorage.setItem(key(clipId), JSON.stringify(value));
    else localStorage.removeItem(key(clipId));
  } catch {
    /* storage full or private browsing: the server copy still saves */
  }
}

export type Autosave = { flush: () => Promise<boolean>; stop: () => void };

/** Keep the store's document saved. `onError` gets a plain message when a save can't happen. */
export function startAutosave(store: EditorStore, onError: (message: string) => void, delay = SAVE_DELAY): Autosave {
  const clipId = store.getState().clipId;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let inFlight: Promise<boolean> | null = null;
  let retry = 1000;
  let stopped = false;

  const schedule = (wait = delay) => {
    clearTimeout(timer);
    timer = setTimeout(() => void send(), wait);
  };

  async function send(): Promise<boolean> {
    if (stopped) return false;
    if (inFlight) {
      await inFlight;
      return send();
    }
    const s = store.getState();
    if (s.save === "saved" || s.save === "conflict") return s.save === "saved";
    const doc = s.doc;
    store.setState({ save: "saving" });
    inFlight = api
      .saveTimeline(clipId, s.version, doc)
      .then((out) => {
        retry = 1000;
        const now = store.getState();
        store.getState().saved(out.version);
        if (now.doc === doc) {
          store.setState({ save: "saved" });
          writeUnsaved(clipId, null);
        } else {
          writeUnsaved(clipId, { base: out.version, doc: now.doc, at: Date.now() });
          store.setState({ save: "pending" });
          schedule();
        }
        return true;
      })
      .catch((e: unknown) => {
        const status = e instanceof ApiError ? e.status : 0;
        if (status === 409) {
          store.setState({ save: "conflict" });
          return false;
        }
        if (status === 422) onError(toFriendly(e).message);
        store.setState({ save: "retrying" });
        schedule(retry);
        retry = Math.min(RETRY_MAX, retry * 2);
        return false;
      })
      .finally(() => {
        inFlight = null;
      });
    return inFlight;
  }

  const unsubscribe = store.subscribe((s, prev) => {
    if (s.doc === prev.doc) return;
    writeUnsaved(clipId, { base: s.version, doc: s.doc, at: Date.now() });
    if (s.save !== "conflict") schedule();
  });

  // Leaving the page: send what's waiting right away (the browser keeps this request going).
  const onHide = () => {
    const s = store.getState();
    if (document.visibilityState !== "hidden" || s.save === "saved" || s.save === "conflict") return;
    clearTimeout(timer);
    void fetch(`/api/clips/${clipId}/timeline`, {
      method: "PUT",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: s.version, document: s.doc }),
    }).then((r) => (r.ok ? r.json() : null)).then((out: { version: number } | null) => {
      if (out && store.getState().doc === s.doc) {
        store.getState().saved(out.version);
        store.setState({ save: "saved" });
        writeUnsaved(clipId, null);
      }
    }).catch(() => undefined);
  };
  document.addEventListener("visibilitychange", onHide);
  // A change made before saving started (unsaved changes brought back as the editor opened) is saved too.
  if (store.getState().save === "pending") schedule();

  return {
    flush: () => {
      clearTimeout(timer);
      return send();
    },
    stop: () => {
      stopped = true;
      clearTimeout(timer);
      unsubscribe();
      document.removeEventListener("visibilitychange", onHide);
    },
  };
}
