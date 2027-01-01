// Bring projects over from the browser version of ClipMaker into the desktop app (copies them; the browser
// version's folder is left as it was). Only offered while the desktop app has no projects of its own.
import { useEffect, useState } from "react";
import { FolderOpen } from "lucide-react";
import { api, chooseFolder, toFriendly, type BringOverOut, type FriendlyError } from "../api/client";
import { Button, ErrorPanel, Panel, ProgressBar } from "../ui";
import { formatBytes } from "../format";

export function useBringOver(): [BringOverOut | null, (b: BringOverOut) => void] {
  const [status, setStatus] = useState<BringOverOut | null>(null);
  const running = status?.task?.state === "running";
  useEffect(() => {
    let live = true;
    const load = () => api.bringOverStatus().then((s) => live && setStatus(s)).catch(() => undefined);
    void load();
    const timer = running ? window.setInterval(load, 700) : 0;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [running]);
  return [status, setStatus];
}

export function BringOver({ status, onChange, onStartFresh }: { status: BringOverOut; onChange: (b: BringOverOut) => void; onStartFresh?: () => void }) {
  const [error, setError] = useState<FriendlyError | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const task = status.task;

  const bring = async (path: string) => {
    setError(null);
    setBusy(path);
    try {
      onChange(await api.bringOver(path));
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(null);
    }
  };

  const choose = async () => {
    setError(null);
    try {
      const path = await chooseFolder("old_data");
      if (path) await bring(path);
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  if (task && task.kind === "bring_over" && task.state !== "failed") {
    const done = task.state === "done";
    return (
      <Panel as="section" className="space-y-3">
        <h2 className="font-display text-lg font-semibold">{done ? "Your projects are here" : "Bringing your projects over"}</h2>
        <ProgressBar value={done ? 1 : task.total_bytes ? task.copied_bytes / task.total_bytes : 0} label="Copying projects" />
        <p role="status" className="tabular text-sm text-muted">
          {done
            ? "ClipMaker is restarting to open them. This takes a few seconds."
            : `${formatBytes(task.copied_bytes)} of ${formatBytes(task.total_bytes)} copied. The browser version's folder stays as it is.`}
        </p>
      </Panel>
    );
  }

  return (
    <Panel as="section" className="space-y-4">
      <div>
        <h2 className="font-display text-lg font-semibold">Bring over your projects from the browser version</h2>
        <p className="mt-1 text-sm text-muted">
          ClipMaker copies the projects, clips, settings and downloaded models into the desktop app. The browser version's folder stays as it is.
        </p>
      </div>
      {task?.state === "failed" && task.error && (
        <p role="alert" className="text-sm font-semibold text-danger">
          The last try didn't finish: {task.error}
        </p>
      )}
      {status.folders.map((f) => (
        <div key={f.path} className="flex flex-col gap-3 rounded-md border border-line p-3 sm:flex-row sm:items-center">
          <div className="min-w-0 flex-1">
            <p className="break-all text-sm font-semibold">{f.path}</p>
            <p className="tabular text-sm text-muted">
              {f.projects} {f.projects === 1 ? "project" : "projects"} · {formatBytes(f.size_bytes)}
              {f.in_use && " · the browser version is open: close it first"}
            </p>
          </div>
          <Button variant="primary" busy={busy === f.path} disabled={f.in_use || busy !== null} onClick={() => void bring(f.path)}>
            Bring these over
          </Button>
        </div>
      ))}
      {status.folders.length === 0 && <p className="text-sm">No browser version data was found in the usual places.</p>}
      {error && <ErrorPanel error={error} compact onAction={() => setError(null)} />}
      <div className="flex flex-wrap gap-2">
        <Button icon={FolderOpen} disabled={busy !== null} onClick={() => void choose()}>
          Choose its folder…
        </Button>
        {onStartFresh && (
          <Button variant="quiet" disabled={busy !== null} onClick={onStartFresh}>
            Start fresh instead
          </Button>
        )}
      </div>
    </Panel>
  );
}
