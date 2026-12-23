import { useEffect, useRef, useState } from "react";
import { api, toFriendly, type FriendlyError, type SetupStatus } from "../api/client";
import { Button, Card, ErrorPanel, ProgressBar } from "../components/ui";

/** First-run screen: downloads the speech model (and ffmpeg / face finder if needed) with progress. */
export default function FirstRun({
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const failed = status.items.some((i) => i.status === "failed");
  const onlyOptionalLeft = status.items.every((i) => i.id === "yunet" || i.status === "done");
  const totalMb = status.items.reduce((a, i) => a + (i.size_mb || 0), 0);

  return (
    <div className="mx-auto max-w-xl px-4 py-12">
      <h1 className="text-3xl font-bold tracking-tight">Getting ClipMaker ready</h1>
      <p className="mt-3 text-lg text-muted">
        This happens once. After this, ClipMaker works without the internet, except for downloading videos.
        {totalMb > 0 && ` About ${Math.round(totalMb)} MB in total.`}
      </p>
      <Card className="mt-8 space-y-6">
        {status.items.map((item) => (
          <div key={item.id}>
            <div className="mb-2 flex items-baseline justify-between gap-3">
              <span className="font-medium">{item.label}</span>
              <span className="text-sm text-muted">
                {item.status === "done" ? "Done" : item.status === "failed" ? "Didn't finish" : item.size_mb ? `${item.size_mb < 1 ? "<1" : Math.round(item.size_mb)} MB` : ""}
              </span>
            </div>
            <ProgressBar value={item.status === "done" ? 1 : item.progress} label={`${item.label} download`} />
            <p className="mt-1 min-h-5 text-sm text-muted">
              {item.status === "waiting" ? "Waiting" : item.status === "failed" ? item.message : item.message}
            </p>
          </div>
        ))}
        {status.items.length === 0 && <p>Everything is ready.</p>}
      </Card>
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
