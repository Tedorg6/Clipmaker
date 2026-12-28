import { lazy, Suspense, useEffect, useState } from "react";
import { api, type SetupStatus } from "./api/client";
import { Link, usePath } from "./router";
import { EmptyState, LinkButton, ScreenErrorBoundary, Spinner, Toasts } from "./ui";
import Home from "./screens/Home";
import Library from "./screens/Library";
import Settings from "./screens/Settings";
import SetupCheck from "./screens/SetupCheck";
import About from "./screens/About";
import FirstRun from "./screens/FirstRun";
import ProjectScreen from "./screens/Project";
import Studio from "./studio/Studio";
import { ExportQueue, ExportToasts } from "./components/ExportQueue";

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
    <div role="alert" className="sticky top-14 z-20 border-b border-danger/50 bg-panel px-4 py-3 text-center text-base">
      <span className="font-semibold">ClipMaker isn't running.</span> Your work is saved. Start ClipMaker again with its start file to carry on.
    </div>
  );
}

function TopBar({ path }: { path: string }) {
  const links = [
    { href: "/", label: "New", active: path === "/" },
    { href: "/library", label: "Library", active: path.startsWith("/library") || path.startsWith("/project") },
    { href: "/settings", label: "Settings", active: path.startsWith("/settings") },
  ];
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-bay">
      <nav aria-label="Main" className="mx-auto flex h-14 max-w-6xl items-center gap-1 px-4 sm:px-6">
        <Link href="/" className="mr-auto flex shrink-0 items-center gap-2.5 rounded-md py-1 pr-2">
          <img src="/favicon.svg" alt="" width={26} height={26} />
          <span className="font-display text-lg font-semibold max-[400px]:sr-only">ClipMaker</span>
        </Link>
        <ExportQueue />
        {links.map((l) => (
          <Link
            key={l.href}
            href={l.href}
            aria-current={l.active ? "page" : undefined}
            className={`relative inline-flex h-14 shrink-0 items-center whitespace-nowrap px-2.5 text-sm font-semibold transition-colors duration-150 sm:px-3 ${
              l.active ? "text-paper" : "text-muted hover:text-paper"
            }`}
          >
            {l.label}
            {l.active && <span aria-hidden className="absolute inset-x-2.5 bottom-0 h-0.5 rounded-full bg-amber sm:inset-x-3" />}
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
  if (path === "/settings/about") return <About />;
  if ((m = path.match(/^\/project\/(\d+)$/))) return <ProjectScreen key={m[1]} id={Number(m[1])} />;
  if (Styleguide && path === "/styleguide")
    return (
      <Suspense fallback={<Spinner label="Loading" />}>
        <Styleguide />
      </Suspense>
    );
  return (
    <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
      <EmptyState page title="This page doesn't exist." action={<LinkButton href="/">Go to the start page</LinkButton>}>
        The link may be old, or it was typed with a mistake.
      </EmptyState>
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
  const clip = path.match(/^\/clip\/(\d+)$/);
  if (clip && !needsSetup) {
    // The editor takes the whole window and has its own top bar.
    return (
      <>
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-amber-fill focus:px-4 focus:py-2 focus:text-amber-ink">
          Skip to content
        </a>
        <ConnectionBanner />
        <main id="main">
          <ScreenErrorBoundary resetKey={path}>
            <Studio key={clip[1]} id={Number(clip[1])} />
          </ScreenErrorBoundary>
        </main>
        <Toasts />
        <ExportToasts />
      </>
    );
  }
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
      <ExportToasts />
    </>
  );
}
