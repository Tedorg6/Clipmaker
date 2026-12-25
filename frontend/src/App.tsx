import { lazy, Suspense, useEffect, useState } from "react";
import { api, type SetupStatus } from "./api/client";
import { Link, usePath } from "./router";
import { ScreenErrorBoundary, Spinner, Toasts } from "./ui";
import Home from "./screens/Home";
import Library from "./screens/Library";
import Settings from "./screens/Settings";
import SetupCheck from "./screens/SetupCheck";
import FirstRun from "./screens/FirstRun";
import ProjectScreen from "./screens/Project";
import Editor from "./screens/Editor";

// Development only: the build drops this (import.meta.env.DEV is false there), so users never get it.
const Styleguide = import.meta.env.DEV ? lazy(() => import("./screens/Styleguide")) : null;

/** Tells people when ClipMaker has stopped (its window was closed), instead of leaving a frozen page. */
function ConnectionBanner() {
  const [down, setDown] = useState(false);
  useEffect(() => {
    let alive = true;
    let failures = 0;
    const check = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const res = await fetch("/api/ping", { cache: "no-store" });
        failures = res.ok ? 0 : failures + 1;
      } catch {
        failures += 1;
      }
      if (alive) setDown(failures >= 2);
    };
    const timer = setInterval(check, 4000);
    document.addEventListener("visibilitychange", check);
    return () => {
      alive = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, []);
  if (!down) return null;
  return (
    <div role="alert" className="sticky top-14 z-20 border-b border-danger/40 bg-panel px-4 py-3 text-center">
      <span className="font-semibold">ClipMaker isn't running.</span> Your work is saved. Start ClipMaker again with its start file to carry on.
    </div>
  );
}

function TopBar({ path }: { path: string }) {
  const links = [
    { href: "/", label: "New", active: path === "/" },
    { href: "/library", label: "Library", active: path.startsWith("/library") },
    { href: "/settings", label: "Settings", active: path.startsWith("/settings") },
  ];
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-bay/90 backdrop-blur">
      <nav aria-label="Main" className="mx-auto flex h-14 max-w-6xl items-center gap-1 px-4">
        <Link href="/" className="mr-auto flex shrink-0 items-center gap-2 rounded-md px-1 py-1 font-bold tracking-tight">
          <img src="/favicon.svg" alt="" width={28} height={28} />
          <span className="text-lg max-[400px]:sr-only">ClipMaker</span>
        </Link>
        {links.map((l) => (
          <Link
            key={l.href}
            href={l.href}
            aria-current={l.active ? "page" : undefined}
            className={`shrink-0 whitespace-nowrap rounded-md px-2 py-2 text-[0.95rem] sm:px-3 ${l.active ? "bg-raised font-semibold" : "text-muted hover:text-paper"}`}
          >
            {l.label}
          </Link>
        ))}
      </nav>
    </header>
  );
}

function Routes({ path }: { path: string }) {
  let m: RegExpMatchArray | null;
  if (path === "/") return <Home />;
  if (path === "/library") return <Library />;
  if (path === "/settings") return <Settings />;
  if (path === "/settings/check") return <SetupCheck />;
  if ((m = path.match(/^\/project\/(\d+)$/))) return <ProjectScreen key={m[1]} id={Number(m[1])} />;
  if ((m = path.match(/^\/clip\/(\d+)$/))) return <Editor key={m[1]} id={Number(m[1])} />;
  if (Styleguide && path === "/styleguide")
    return (
      <Suspense fallback={<Spinner label="Loading" />}>
        <Styleguide />
      </Suspense>
    );
  return (
    <div className="mx-auto max-w-xl px-4 py-20 text-center">
      <h1 className="text-2xl font-semibold">This page doesn't exist.</h1>
      <p className="mt-3 text-muted">
        <Link href="/" className="underline">
          Go to the start page
        </Link>
      </p>
    </div>
  );
}

export default function App() {
  const path = usePath();
  const [setup, setSetup] = useState<SetupStatus | null>(null);
  const [setupError, setSetupError] = useState(false);
  const [skipped, setSkipped] = useState(false);

  useEffect(() => {
    api
      .setup()
      .then(setSetup)
      .catch(() => setSetupError(true));
  }, []);

  if (!setup && !setupError) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner label="Starting ClipMaker" />
      </div>
    );
  }
  const needsSetup = setup && !setup.ready && !skipped && path !== "/settings/check";
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-amber-fill focus:px-4 focus:py-2 focus:text-amber-ink">
        Skip to content
      </a>
      <TopBar path={path} />
      <ConnectionBanner />
      <main id="main" className="pb-24">
        <ScreenErrorBoundary resetKey={path}>
          {needsSetup ? <FirstRun initial={setup} onDone={(s) => { setSetup(s); }} onSkip={() => setSkipped(true)} /> : <Routes path={path} />}
        </ScreenErrorBoundary>
      </main>
      <Toasts />
    </>
  );
}
