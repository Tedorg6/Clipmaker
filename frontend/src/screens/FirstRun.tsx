import { Check } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, toFriendly, type BringOverOut, type FriendlyError, type SetupStatus } from "../api/client";
import { Button, Panel, ErrorPanel, ProgressBar, Spinner } from "../ui";
import { BringOver, useBringOver } from "../components/BringOver";
import { useIsDesktop } from "../desktop";

/** First-run screen. In the desktop app, if the browser version was used before, it first offers to bring its
 * projects over (which also brings the downloaded models); otherwise it goes straight to the downloads. */
export default function FirstRun(props: { initial: SetupStatus; onDone: (s: SetupStatus) => void; onSkip: () => void }) {
  const isDesktop = useIsDesktop();
  if (isDesktop === null) return <Waiting />;
  return isDesktop ? <DesktopFirstRun {...props} /> : <Downloads {...props} />;
}

function Waiting() {
  return (
    <div className="mx-auto max-w-2xl px-4 py-16">
      <Spinner label="Getting ClipMaker ready" />
    </div>
  );
}

function DesktopFirstRun(props: { initial: SetupStatus; onDone: (s: SetupStatus) => void; onSkip: () => void }) {
  const [status, setStatus] = useBringOver();
  const [fresh, setFresh] = useState(false);
  if (!status) return <Waiting />;
  const offer = status.can_bring_over && (status.folders.length > 0 || status.task);
  if (!offer || fresh) return <Downloads {...props} />;
  return <Offer status={status} onChange={setStatus} onStartFresh={() => setFresh(true)} />;
}

function Offer({ status, onChange, onStartFresh }: { status: BringOverOut; onChange: (b: BringOverOut) => void; onStartFresh: () => void }) {
  return (
    <div className="mx-auto max-w-2xl px-4 py-12 sm:px-6 sm:py-16">
      <h1 className="font-display text-3xl font-semibold sm:text-4xl">Welcome to the ClipMaker app</h1>
      <p className="mt-3 text-lg text-muted">You've used ClipMaker in the browser on this computer. Bring your projects along, or start with an empty library.</p>
      <div className="mt-8">
        <BringOver status={status} onChange={onChange} onStartFresh={status.task?.state === "running" || status.task?.state === "done" ? undefined : onStartFresh} />
      </div>
    </div>
  );
}

/** Downloads the speech model (and ffmpeg / face finder if needed) with progress. */
function Downloads({
  initial,
  onDone,
  onSkip,
}: {
  initial: SetupStatus;
  onDone: (s: SetupStatus) => void;
  onSkip: () => void;
}) {
  const [status, setStatus] = useState<SetupStatus>(initial);
  const [error, setError] = useState<FriendlyError | null>(null);
  const started = useRef(false);

  const start = async () => {
    setError(null);
    try {
      setStatus(await api.startSetup());
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  useEffect(() => {
    if (!started.current) {
      started.current = true;
      void start();
    }
    const timer = setInterval(async () => {
      try {
        const s = await api.setup();
        setStatus(s);
        if (s.ready) {
          clearInterval(timer);
          onDone(s);
        }
      } catch (e) {
        setError(toFriendly(e));
      }
    }, 800);
    return () => clearInterval(timer);
  }, []);

  const failed = status.items.some((i) => i.status === "failed");
  const onlyOptionalLeft = status.items.every((i) => i.id === "yunet" || i.status === "done");
  const totalMb = status.items.reduce((a, i) => a + (i.size_mb || 0), 0);

  return (
    <div className="mx-auto max-w-2xl px-4 py-12 sm:px-6 sm:py-16">
      <h1 className="font-display text-3xl font-semibold sm:text-4xl">Getting ClipMaker ready</h1>
      <p className="mt-3 text-lg text-muted">
        This happens once. After this, ClipMaker works without the internet, except for downloading videos.
        {totalMb > 0 && <span className="tabular">{` About ${Math.round(totalMb)} MB in total.`}</span>}
      </p>
      <Panel className="mt-8 space-y-6">
        {status.items.map((item) => (
          <div key={item.id}>
            <div className="mb-2 flex items-baseline justify-between gap-3">
              <span className="text-base font-semibold">{item.label}</span>
              <span className={`tabular inline-flex items-center gap-1.5 text-sm ${item.status === "done" ? "text-ok" : item.status === "failed" ? "text-danger" : "text-muted"}`}>
                {item.status === "done" && <Check aria-hidden size={16} />}
                {item.status === "done" ? "Done" : item.status === "failed" ? "Didn't finish" : item.size_mb ? `${item.size_mb < 1 ? "<1" : Math.round(item.size_mb)} MB` : ""}
              </span>
            </div>
            <ProgressBar value={item.status === "done" ? 1 : item.progress} label={`${item.label} download`} />
            {item.status !== "waiting" && item.message && <p className="mt-1 text-sm text-muted">{item.message}</p>}
          </div>
        ))}
        {status.items.length === 0 && <p>Everything is ready.</p>}
      </Panel>
      {error && (
        <div className="mt-6">
          <ErrorPanel error={error} onAction={() => void start()} />
        </div>
      )}
      <div className="mt-6 flex flex-wrap gap-3">
        {failed && (
          <Button variant="primary" onClick={() => void start()}>
            Try again
          </Button>
        )}
        {(failed && onlyOptionalLeft) && (
          <Button onClick={onSkip}>Continue without face finding</Button>
        )}
      </div>
    </div>
  );
}
