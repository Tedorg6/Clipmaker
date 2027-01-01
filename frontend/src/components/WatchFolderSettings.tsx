import { useEffect, useState } from "react";
import { FolderSearch } from "lucide-react";
import { api, chooseFolder, toFriendly, type FriendlyError, type WatchFolderOut } from "../api/client";
import { Button, ErrorPanel, Field, Input, Notice, toast } from "../ui";
import { Link } from "../router";
import { useIsDesktop } from "../desktop";

const STATUS: Record<string, string> = { added: "Added to the queue", skipped: "Couldn't use it" };

/** Settings: a folder ClipMaker watches; every video put in it is made into clips with the usual choices. */
export default function WatchFolderSettings() {
  const desktop = useIsDesktop();
  const [w, setW] = useState<WatchFolderOut | null>(null);
  const [folder, setFolder] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);

  useEffect(() => {
    let live = true;
    const load = () =>
      api
        .watchFolder()
        .then((r) => {
          if (!live) return;
          setW((cur) => {
            if (cur === null || cur.folder !== r.folder) setFolder(r.folder ?? "");
            return r;
          });
        })
        .catch((e) => live && setError(toFriendly(e)));
    void load();
    const t = setInterval(load, 5000); // new files show up below as they're found
    return () => {
      live = false;
      clearInterval(t);
    };
  }, []);

  const save = async (value: string) => {
    setSaving(true);
    setError(null);
    try {
      const r = await api.setWatchFolder(value);
      setW(r);
      setFolder(r.folder ?? "");
      toast(r.folder ? "Watching the folder. Videos already in it are left alone." : "Stopped watching the folder.");
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setSaving(false);
    }
  };

  const pick = async () => {
    setError(null);
    try {
      const path = await chooseFolder("watch_folder");
      if (path) await save(path);
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  if (!w) return null;
  return (
    <div className="space-y-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save(folder.trim());
        }}
      >
        <Field label="Folder to watch" hint={desktop ? undefined : "The full path of a folder on this computer, like /home/you/Videos/To clip."}>
          {(p) => (
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input {...p} value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="No folder" className="min-w-0 flex-1 text-sm" />
              {desktop && (
                <Button icon={FolderSearch} onClick={() => void pick()} disabled={saving}>
                  Choose…
                </Button>
              )}
              <Button type="submit" busy={saving} disabled={folder.trim() === (w.folder ?? "")}>
                Save
              </Button>
              {w.folder && (
                <Button variant="quiet" onClick={() => void save("")} disabled={saving}>
                  Stop watching
                </Button>
              )}
            </div>
          )}
        </Field>
      </form>
      {w.folder && w.ok && (
        <p className="text-sm text-muted">
          Watching. A video you put in this folder joins the queue once it has finished copying, and is made into clips with the choices under{" "}
          <a href="#new-clips-title" className="underline underline-offset-4">
            New clips
          </a>
          . The video is copied into ClipMaker; the one in the folder is left as it is. Videos that were there before you chose the folder are left alone.
        </p>
      )}
      {w.folder && !w.ok && w.problem && <Notice>{w.problem}</Notice>}
      {error && <ErrorPanel error={error} compact onAction={() => setError(null)} />}
      {w.recent.length > 0 && (
        <div>
          <p className="text-sm font-semibold">Found lately</p>
          <ul className="mt-2 divide-y divide-line rounded-md bg-raised text-sm">
            {w.recent.map((f) => (
              <li key={`${f.name}-${f.seen_at}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 px-3 py-2">
                <span className="min-w-0 break-all font-semibold">{f.name}</span>
                <span className={f.status === "skipped" ? "text-danger" : "text-muted"}>
                  {f.project_id ? (
                    <Link href={`/project/${f.project_id}`} className="underline underline-offset-4">
                      {STATUS[f.status] ?? f.status}
                    </Link>
                  ) : (
                    STATUS[f.status] ?? f.status
                  )}
                </span>
                {f.note && <span className="w-full text-muted">{f.note}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
