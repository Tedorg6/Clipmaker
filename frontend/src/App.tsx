import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { CalendarDays, ChartColumn, CircleUserRound, LibraryBig, Plus, Settings as SettingsIcon, TrendingUp, type LucideIcon } from "lucide-react";
import { api, type PhoneMe, type PlatformId, type SetupStatus } from "./api/client";
import { Link, navigate, usePath } from "./router";
import { EmptyState, LinkButton, ScreenErrorBoundary, Spinner, Toasts } from "./ui";
import Home from "./screens/Home";
import Library from "./screens/Library";
import Settings from "./screens/Settings";
import Accounts from "./screens/Accounts";
import SetupCheck from "./screens/SetupCheck";
import About from "./screens/About";
import FirstRun from "./screens/FirstRun";
import ProjectScreen from "./screens/Project";
import PostScreen from "./screens/Post";
import PlanScreen from "./screens/Plan";
import InsightsScreen from "./screens/Insights";
import TrendsScreen from "./screens/Trends";
import ApproveScreen from "./screens/Approve";
import { desktopInfo } from "./desktop";
import Studio from "./studio/Studio";
import { ExportQueue, ExportToasts } from "./components/ExportQueue";
import PairScreen from "./phone/PairScreen";
import { onPhone, setPhoneMode } from "./phone/mode";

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
      {onPhone() ? (
        <>
          <span className="font-semibold">Can't reach ClipMaker.</span> Check that the computer is on, ClipMaker is running and phone access is still turned on.
        </>
      ) : (
        <>
          <span className="font-semibold">ClipMaker isn't running.</span> Your work is saved. Start ClipMaker again with its start file to carry on.
        </>
      )}
    </div>
  );
}

/** How many account cards need the user (Reconnect, or a sign-in ending within a week): a dot on Accounts. */
function useAccountsAttention(path: string): number {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (onPhone()) return;
    let alive = true;
    const check = () =>
      api
        .accounts()
        .then((a) => alive && setCount(a.attention))
        .catch(() => undefined);
    void check();
    const timer = setInterval(check, 5 * 60_000);
    window.addEventListener("clipmaker:accounts-changed", check);
    return () => {
      alive = false;
      clearInterval(timer);
      window.removeEventListener("clipmaker:accounts-changed", check);
    };
  }, [path]);
  return count;
}

/** How many planned posts need the user (an OK, a failure, a TikTok post to do): a dot on Plan. In the browser
 * version, a new one also shows a browser notification when that's allowed (the desktop app shows its own). */
function usePlanAttention(path: string): number {
  const [count, setCount] = useState(0);
  const last = useRef<number | null>(null);
  useEffect(() => {
    let alive = true;
    const check = () =>
      api
        .planAttention()
        .then(async (a) => {
          if (!alive) return;
          const before = last.current;
          last.current = a.needs_you;
          setCount(a.needs_you);
          if (before === null || a.needs_you <= before || !document.hidden || onPhone()) return;
          if (!("Notification" in window) || Notification.permission !== "granted" || (await desktopInfo())) return;
          const s = await api.settings().catch(() => null);
          if (s?.notify_when_done) {
            const n = new Notification("A planned post needs you", { body: "Approve it, change it or skip it. It won't go out without your OK." });
            n.onclick = () => {
              window.focus();
              navigate("/plan");
            };
          }
        })
        .catch(() => undefined);
    void check();
    const timer = setInterval(check, 60_000);
    window.addEventListener("clipmaker:plan-changed", check);
    return () => {
      alive = false;
      clearInterval(timer);
      window.removeEventListener("clipmaker:plan-changed", check);
    };
  }, [path]);
  return count;
}

function TopBar({ path, onSignOut }: { path: string; onSignOut: () => void }) {
  const phone = onPhone();
  const attention = useAccountsAttention(path);
  const planAttention = usePlanAttention(path);
  // On a narrow window the links shrink to their icons so the bar still fits: Plan, Insights, Trends, Accounts and Settings
  // below 768px, New and Library too below 520px.
  const links: { href: string; label: string; active: boolean; dot: boolean; icon: LucideIcon; narrow?: boolean }[] = [
    { href: "/", label: "New", active: path === "/", dot: false, icon: Plus, narrow: true },
    { href: "/library", label: "Library", active: path.startsWith("/library") || path.startsWith("/project"), dot: false, icon: LibraryBig, narrow: true },
    { href: "/plan", label: "Plan", active: path.startsWith("/plan") || path.startsWith("/approve"), dot: planAttention > 0, icon: CalendarDays },
    { href: "/insights", label: "Insights", active: path.startsWith("/insights"), dot: false, icon: ChartColumn },
    { href: "/trends", label: "Trends", active: path.startsWith("/trends"), dot: false, icon: TrendingUp },
    ...(phone
      ? []
      : [
          { href: "/accounts", label: "Accounts", active: path.startsWith("/accounts"), dot: attention > 0, icon: CircleUserRound },
          { href: "/settings", label: "Settings", active: path.startsWith("/settings"), dot: false, icon: SettingsIcon },
        ]),
  ];
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-bay">
      <nav aria-label="Main" className="mx-auto flex h-14 max-w-6xl items-center gap-1 px-4 sm:px-6">
        <Link href="/" className="mr-auto flex shrink-0 items-center gap-2.5 rounded-md py-1 pr-2">
          <img src="/favicon.svg" alt="" width={26} height={26} />
          <span className="font-display text-lg font-semibold max-[519.98px]:sr-only">ClipMaker</span>
        </Link>
        <ExportQueue />
        {links.map((l) => (
          <Link
            key={l.href}
            href={l.href}
            aria-current={l.active ? "page" : undefined}
            className={`relative inline-flex h-14 shrink-0 items-center whitespace-nowrap px-1.5 text-sm font-semibold transition-colors duration-150 min-[400px]:px-2.5 sm:px-3 ${
              l.active ? "text-paper" : "text-muted hover:text-paper"
            }`}
            title={l.label}
          >
            <l.icon aria-hidden size={20} className={l.narrow ? "min-[520px]:hidden" : "md:hidden"} />
            <span className={l.narrow ? "max-[519.98px]:sr-only" : "max-md:sr-only"}>{l.label}</span>
            {l.dot && (
              <>
                <span aria-hidden className="ml-1.5 h-2 w-2 rounded-full bg-danger max-md:absolute max-md:top-3.5 max-md:right-1 max-md:ml-0" />
                <span className="sr-only"> (needs you)</span>
              </>
            )}
            {l.active && <span aria-hidden className="absolute inset-x-1.5 bottom-0 h-0.5 rounded-full bg-amber min-[400px]:inset-x-2.5 sm:inset-x-3" />}
          </Link>
        ))}
        {phone && (
          <button type="button" onClick={onSignOut} className="inline-flex h-14 shrink-0 items-center whitespace-nowrap px-2.5 text-sm font-semibold text-muted hover:text-paper sm:px-3">
            Sign out
          </button>
        )}
      </nav>
    </header>
  );
}

function Routes({ path }: { path: string }) {
  let m: RegExpMatchArray | null;
  if (path === "/") return <Home />;
  if (path === "/library") return <Library />;
  if (path === "/plan") return <PlanScreen />;
  if (path === "/insights") return <InsightsScreen />;
  if (path === "/trends") return <TrendsScreen />;
  if ((m = path.match(/^\/approve\/(\d+)$/))) return <ApproveScreen key={m[1]} postId={Number(m[1])} />;
  if (path.startsWith("/settings") && onPhone())
    return (
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <EmptyState page title="Settings are on your computer." action={<LinkButton href="/">Go to the start page</LinkButton>}>
          From a phone you can make clips, see results and do simple edits. Change settings in ClipMaker on your computer.
        </EmptyState>
      </div>
    );
  if (path === "/accounts" && onPhone())
    return (
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <EmptyState page title="Accounts are on your computer." action={<LinkButton href="/">Go to the start page</LinkButton>}>
          Connect and manage your YouTube, Instagram, Facebook and TikTok accounts in ClipMaker on your computer.
        </EmptyState>
      </div>
    );
  if (path === "/accounts") return <Accounts />;
  if (path === "/settings") return <Settings />;
  if (path === "/settings/check") return <SetupCheck />;
  if (path === "/settings/about") return <About />;
  if ((m = path.match(/^\/project\/(\d+)$/))) return <ProjectScreen key={m[1]} id={Number(m[1])} />;
  if ((m = path.match(/^\/clip\/(\d+)\/post(?:\/(youtube|instagram|facebook|tiktok))?$/))) {
    if (onPhone())
      return (
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <EmptyState page title="Posting is on your computer." action={<LinkButton href="/">Go to the start page</LinkButton>}>
            Check and post clips from ClipMaker on your computer. From a phone you can make clips and see results.
          </EmptyState>
        </div>
      );
    return <PostScreen key={m[1]} clipId={Number(m[1])} initial={m[2] as PlatformId | undefined} />;
  }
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
  // On a phone (brief section 5.6) the server says so first; until it's paired, only the pairing page shows.
  const [me, setMe] = useState<PhoneMe | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  useEffect(() => {
    api
      .phoneMe()
      .catch((): PhoneMe => ({ phone: false, paired: false, name: "", expires_at: null }))
      .then((m) => {
        setPhoneMode(m.phone);
        setMe(m);
      });
    const out = () => {
      setSignedOut(true);
      setMe((m) => (m && m.phone ? { ...m, paired: false } : m));
    };
    window.addEventListener("clipmaker:phone-signed-out", out);
    return () => window.removeEventListener("clipmaker:phone-signed-out", out);
  }, []);
  const ready = me !== null && (!me.phone || me.paired);
  useEffect(() => {
    if (ready && path === "/pair") navigate("/", true); // the QR code's address, once the phone is paired
  }, [ready, path]);
  useEffect(() => {
    if (!ready) return;
    api
      .setup()
      .then(setSetup)
      .catch(() => setSetupError(true));
  }, [ready]);

  const signOut = () => {
    void api
      .signOutPhone()
      .catch(() => undefined)
      .then(() => {
        setSignedOut(false);
        setMe((m) => (m ? { ...m, paired: false } : m));
        navigate("/");
      });
  };

  if (me && me.phone && !me.paired) {
    return (
      <PairScreen
        signedOut={signedOut}
        onPaired={(m) => {
          setSignedOut(false);
          setMe(m);
        }}
      />
    );
  }
  if (!setup && !setupError) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner label="Starting ClipMaker" />
      </div>
    );
  }
  const needsSetup = setup && !setup.ready && !skipped && path !== "/settings/check" && !onPhone();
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
      <TopBar path={path} onSignOut={signOut} />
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
