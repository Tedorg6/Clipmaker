// The pictures, fonts, music and sounds imported into a project, shared by the drawers and the inspector.
import { useEffect, useState } from "react";
import { api, toFriendly, type AssetKind, type AssetOut } from "../api/client";
import { toast } from "../ui";

type Lib = { images: AssetOut[]; fonts: AssetOut[]; sounds: AssetOut[]; videos: AssetOut[]; loaded: boolean };

const libs = new Map<number, Lib>();
const listeners = new Map<number, Set<() => void>>();

function changed(projectId: number): void {
  for (const fn of listeners.get(projectId) ?? []) fn();
}

export async function refreshLibrary(projectId: number): Promise<void> {
  const all = await api.assets(projectId);
  libs.set(projectId, {
    images: all.filter((a) => a.kind === "image"), fonts: all.filter((a) => a.kind === "font"), sounds: all.filter((a) => a.kind === "audio"),
    videos: all.filter((a) => a.kind === "video"), loaded: true,
  });
  changed(projectId);
}

export function useLibrary(projectId: number): Lib {
  const [, bump] = useState(0);
  useEffect(() => {
    const set = listeners.get(projectId) ?? new Set();
    listeners.set(projectId, set);
    const fn = () => bump((n) => n + 1);
    set.add(fn);
    if (!libs.has(projectId)) {
      libs.set(projectId, { images: [], fonts: [], sounds: [], videos: [], loaded: false });
      refreshLibrary(projectId).catch(() => undefined);
    }
    return () => void set.delete(fn);
  }, [projectId]);
  return libs.get(projectId) ?? { images: [], fonts: [], sounds: [], videos: [], loaded: false };
}

/** Import a file the person chose. Returns the new asset, or null (a message was shown). */
export async function importFile(projectId: number, kind: AssetKind, file: File): Promise<AssetOut | null> {
  try {
    const a = await api.importAsset(projectId, kind, file);
    await refreshLibrary(projectId);
    return a;
  } catch (e) {
    const f = toFriendly(e);
    toast(f.message ? `${f.title} ${f.message}` : f.title);
    return null;
  }
}
