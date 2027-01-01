// A tiny router: six screens don't need a library.
import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";

const listeners = new Set<() => void>();

/** performance.now() when the screen last changed: 0 for the page load itself (the editor times its opening from it). */
export let changedAt = 0;

export function navigate(path: string, replace = false): void {
  if (path === window.location.pathname + window.location.search) return;
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  changedAt = performance.now();
  listeners.forEach((l) => l());
  window.scrollTo(0, 0);
}

declare global {
  interface Window {
    /** For the desktop app: clicking a notification opens its screen (such as /project/3) without a reload. */
    clipmakerOpen?: (path: string) => void;
  }
}
window.clipmakerOpen = (path: string) => {
  if (typeof path === "string" && path.startsWith("/") && !path.startsWith("//")) navigate(path);
};

window.addEventListener("popstate", () => {
  changedAt = performance.now();
  listeners.forEach((l) => l());
});

export function usePath(): string {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const update = () => setPath(window.location.pathname);
    listeners.add(update);
    return () => {
      listeners.delete(update);
    };
  }, []);
  return path;
}

export function Link({ href, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
  const handle = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(href);
  };
  return <a href={href} onClick={handle} {...rest} />;
}
