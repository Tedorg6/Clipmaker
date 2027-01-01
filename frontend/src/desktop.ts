// What the page knows about the desktop app around it. The page never talks to the desktop app directly: it asks
// the back end (/api/desktop), which passes requests on. In the browser version, `desktop` is false.
import { useEffect, useState } from "react";
import { api, type DesktopOut } from "./api/client";
import { onPhone } from "./phone/mode";

let first: Promise<DesktopOut | null> | null = null;

/** Once per page load: enough to know whether this is the desktop app. */
export function desktopInfo(): Promise<DesktopOut | null> {
  // A phone (brief section 5.6) is never the desktop app, and isn't told about it.
  first ??= onPhone() ? Promise.resolve(null) : api.desktop().catch(() => null);
  return first;
}

/** True in the desktop app, false in the browser, null until known. */
export function useIsDesktop(): boolean | null {
  const [is, setIs] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    void desktopInfo().then((d) => live && setIs(Boolean(d?.desktop)));
    return () => {
      live = false;
    };
  }, []);
  return is;
}

/** The desktop app's state, asked again every 1.5 seconds (for update progress, a data move, start at login). */
export function useDesktop(): [DesktopOut | null, (d: DesktopOut) => void] {
  const [d, setD] = useState<DesktopOut | null>(null);
  useEffect(() => {
    let live = true;
    let timer = 0;
    const tick = async () => {
      try {
        const v = await api.desktop();
        if (!live) return;
        setD(v);
        if (!v.desktop) return; // the browser version: nothing changes
      } catch {
        // restarting (after a move or an update): keep asking
      }
      if (live) timer = window.setTimeout(tick, 1500);
    };
    void tick();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, []);
  return [d, setD];
}
