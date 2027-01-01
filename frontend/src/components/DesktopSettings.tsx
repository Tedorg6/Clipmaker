// Settings that only exist in the desktop app: start at login, updates, and where the data lives.
import { useEffect, useState } from "react";
import { Download, FolderInput, FolderOpen, RefreshCw } from "lucide-react";
import { api, chooseFolder, toFriendly, type DesktopOut, type FriendlyError } from "../api/client";
import { Button, Dialog, ErrorPanel, ProgressBar, Spinner, Toggle, toast } from "../ui";
import { formatBytes } from "../format";

const RELEASES = "https://github.com/Tedorg6/clipmaker/releases";

export function StartAtLogin({ d, onChange }: { d: DesktopOut; onChange: (d: DesktopOut) => void }) {
  const [wanted, setWanted] = useState<boolean | null>(null);
  useEffect(() => {
    if (wanted !== null && d.autostart === wanted) setWanted(null); // the desktop app has done it
  }, [d.autostart, wanted]);
  return (
    <Toggle
      label="Start ClipMaker when you log in"
      hint="It starts in the tray, without opening its window."
      checked={wanted ?? Boolean(d.autostart)}
      disabled={d.autostart === null || !d.connected}
      onChange={async (on) => {
        setWanted(on);
        try {
          onChange(await api.setAutostart(on));
        } catch (e) {
          setWanted(null);
          toast(toFriendly(e).message);
        }
      }}
    />
  );
}

export function Updates({ d, onChange }: { d: DesktopOut; onChange: (d: DesktopOut) => void }) {
  const [error, setError] = useState<FriendlyError | null>(null);
  const u = d.update;
  const run = async (f: () => Promise<DesktopOut>) => {
    setError(null);
    try {
      onChange(await f());
    } catch (e) {
      setError(toFriendly(e));
    }
  };
  const check = (
    <Button icon={RefreshCw} onClick={() => void run(api.checkUpdate)} disabled={!d.connected}>
      {u.state === "none" || u.state === "error" ? "Check again" : "Check for updates"}
    </Button>
  );

  let body;
  switch (u.state) {
    case "checking":
      body = <Spinner label="Checking for a new version" />;
      break;
    case "available":
      body = (
        <>
          <p className="font-semibold">Version {u.version} is ready to install.</p>
          {u.notes && (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted">What's new</summary>
              <p className="mt-2 whitespace-pre-line">{u.notes}</p>
            </details>
          )}
          <div>
            <Button variant="primary" icon={Download} onClick={() => void run(api.installUpdate)}>
              Restart to update
            </Button>
          </div>
          <p className="text-sm text-muted">ClipMaker downloads it, checks that it's genuine, then restarts into the new version.</p>
        </>
      );
      break;
    case "downloading":
      body = (
        <>
          <ProgressBar value={u.progress ?? 0} label={`Downloading version ${u.version}`} />
          <p role="status" className="tabular text-sm text-muted">
            Downloading version {u.version}
            {u.progress != null ? `: ${Math.round(u.progress * 100)}%` : "…"}
          </p>
        </>
      );
      break;
    case "installing":
      body = <Spinner label={`Installing version ${u.version}. ClipMaker restarts in a moment.`} />;
      break;
    case "error":
      body = (
        <>
          <p role="alert" className="text-sm font-semibold text-danger">
            {u.error}
          </p>
          <div className="flex flex-wrap gap-2">
            {u.version && (
              <Button variant="primary" onClick={() => void run(api.installUpdate)}>
                Try the update again
              </Button>
            )}
            {check}
          </div>
        </>
      );
      break;
    case "off":
      body = (
        <p className="text-sm">
          This copy of ClipMaker was built without automatic updates. New versions are on the{" "}
          <a className="underline underline-offset-4" href={RELEASES}>
            releases page
          </a>
          .
        </p>
      );
      break;
    default:
      body = (
        <>
          {u.state === "none" && <p>This is the newest version.</p>}
          <div>{check}</div>
        </>
      );
  }

  return (
    <div className="space-y-3">
      <p className="text-sm font-semibold">
        Updates <span className="tabular font-normal text-muted">· you have version {d.version}</span>
      </p>
      {body}
      {u.state !== "off" && <p className="text-sm text-muted">ClipMaker looks for a new version when it starts and once a day. It only installs one when you click Restart to update.</p>}
      {error && <ErrorPanel error={error} compact onAction={() => setError(null)} />}
    </div>
  );
}

export function DataFolder({ d, onChange }: { d: DesktopOut; onChange: (d: DesktopOut) => void }) {
  const [target, setTarget] = useState<string | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const task = d.task?.kind === "move" ? d.task : null;

  const pick = async () => {
    setError(null);
    try {
      const path = await chooseFolder("data_folder");
      if (path) setTarget(path);
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  const move = async () => {
    const path = target!;
    setTarget(null);
    try {
      onChange(await api.moveData(path));
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  return (
    <div className="space-y-3">
      <div>
        <p className="text-sm font-semibold">Where ClipMaker keeps its data</p>
        <p className="mt-1 break-all text-sm">{d.data_dir}</p>
        <p className="text-sm text-muted">
          Settings, downloaded models and, unless Storage above points somewhere else, your videos and clips.
          {d.data_dir !== d.default_data_dir && " Moved from the usual place."}
        </p>
      </div>
      {task && task.state === "running" && (
        <>
          <ProgressBar value={task.total_bytes ? task.copied_bytes / task.total_bytes : 0} label="Moving the data" />
          <p role="status" className="tabular text-sm text-muted">
            {formatBytes(task.copied_bytes)} of {formatBytes(task.total_bytes)} copied. Keep ClipMaker open until it's done.
          </p>
        </>
      )}
      {task && task.state === "done" && (
        <p role="status" className="text-sm font-semibold text-ok">
          Copied. ClipMaker is restarting from the new place and then removes the old copy.
        </p>
      )}
      {task && task.state === "failed" && (
        <p role="alert" className="text-sm font-semibold text-danger">
          The move didn't finish, so nothing changed: {task.error}
        </p>
      )}
      {error && <ErrorPanel error={error} compact onAction={() => setError(null)} />}
      <div className="flex flex-wrap gap-2">
        <Button icon={FolderInput} onClick={() => void pick()} disabled={!d.connected || task?.state === "running"}>
          Move…
        </Button>
        <Button icon={FolderOpen} onClick={() => api.openFolder("data").then((r) => toast(r.ok ? "Opened" : r.message))}>
          Open folder
        </Button>
      </div>
      <Dialog
        open={target !== null}
        title="Move ClipMaker's data?"
        onClose={() => setTarget(null)}
        actions={
          <>
            <Button onClick={() => setTarget(null)}>Cancel</Button>
            <Button variant="primary" onClick={() => void move()}>
              Move
            </Button>
          </>
        }
      >
        <p>
          To <span className="break-all font-semibold">{target}</span>
        </p>
        <p className="mt-3">
          ClipMaker copies everything there, restarts from the new place, and only then removes the old copy. Wait until nothing is being made or exported.
        </p>
      </Dialog>
    </div>
  );
}
