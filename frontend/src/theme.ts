// Light or dark: "system" follows the computer. The choice lives in this browser (public/theme.js
// applies it before the first paint; this module changes it while the app runs).
import { useSyncExternalStore } from "react";

export type ThemeChoice = "system" | "dark" | "light";
const KEY = "clipmaker-theme";
const media = window.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();

export function themeChoice(): ThemeChoice {
  try {
    const v = localStorage.getItem(KEY);
    return v === "dark" || v === "light" ? v : "system";
  } catch {
    return "system";
  }
}

function apply(): void {
  const choice = themeChoice();
  const dark = choice === "dark" || (choice === "system" && media.matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  listeners.forEach((l) => l());
}

export function setThemeChoice(choice: ThemeChoice): void {
  try {
    if (choice === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, choice);
  } catch {
    // Private windows can refuse storage; the theme still changes for this visit.
  }
  apply();
}

media.addEventListener("change", apply);

export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    themeChoice,
  );
}

/** The value of a design token (for drawing on a canvas, which can't use CSS classes). */
export function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
