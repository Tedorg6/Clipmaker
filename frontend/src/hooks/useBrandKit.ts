// The brand kit (Settings): my colors, fonts and logo. Every color and font picker offers them first, so it's
// loaded once and shared.
import { useSyncExternalStore } from "react";
import { api, type BrandKitOut } from "../api/client";

let kit: BrandKitOut | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

export function setBrandKit(next: BrandKitOut) {
  kit = next;
  listeners.forEach((l) => l());
}

export function reloadBrandKit(): Promise<void> {
  loading = api
    .brandKit()
    .then(setBrandKit)
    .catch(() => {
      loading = null; // tried again by the next picker that opens
    });
  return loading;
}

function subscribe(l: () => void) {
  listeners.add(l);
  if (!kit && !loading) void reloadBrandKit();
  return () => void listeners.delete(l);
}

export function useBrandKit(): BrandKitOut | null {
  return useSyncExternalStore(subscribe, () => kit, () => kit);
}

/** The brand colors, as swatches for a color picker. */
export function useBrandSwatches(): { value: string; label: string }[] {
  const k = useBrandKit();
  return (k?.colors ?? []).map((c, i) => ({ value: c, label: `My color ${i + 1} (${c})` }));
}
