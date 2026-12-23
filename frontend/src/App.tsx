import { useEffect, useState } from "react";
import { api, type SetupStatus } from "./api/client";
import { Link, usePath } from "./router";
import { Spinner, Toasts } from "./components/ui";
import Home from "./screens/Home";
import Library from "./screens/Library";
import Settings from "./screens/Settings";
import SetupCheck from "./screens/SetupCheck";
import FirstRun from "./screens/FirstRun";
import ProjectScreen from "./screens/Project";
import Editor from "./screens/Editor";


function TopBar({ path }: { path: string }) {
  const links = [
    { href: "/", label: "New", active: path === "/" },
    { href: "/library", label: "Library", active: path.startsWith("/library") },
    { href: "/settings", label: "Settings", active: path.startsWith("/settings") },
  ];
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-bg/90 backdrop-blur">
      <nav aria-label="Main" className="mx-auto flex h-14 max-w-6xl items-center gap-1 px-4">
        <Link href="/" className="mr-auto flex items-center gap-2 rounded-xl px-1 py-1 font-bold tracking-tight">
          <img src="/favicon.svg" alt="" width={28} height={28} />
          <span className="text-lg">ClipMaker</span>
        </Link>
        {links.map((l) => (
          <Link
            key={l.href}
            href={l.href}
            aria-current={l.active ? "page" : undefined}
            className={`rounded-xl px-3 py-2 text-[0.95rem] ${l.active ? "bg-surface-2 font-semibold" : "text-muted hover:text-ink"}`}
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
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-xl focus:bg-accent focus:px-4 focus:py-2 focus:text-accent-ink">
        Skip to content
      </a>
      <TopBar path={path} />
      <main id="main" className="pb-24">
        {needsSetup ? <FirstRun initial={setup} onDone={(s) => { setSetup(s); }} onSkip={() => setSkipped(true)} /> : <Routes path={path} />}
      </main>
      <Toasts />
    </>
  );
}
