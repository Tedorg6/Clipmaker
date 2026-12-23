import { useEffect, useState } from "react";
import { api, toFriendly, type FriendlyError, type HealthReport } from "../api/client";
import { Button, ErrorPanel, Spinner, toast } from "../components/ui";
import { Link, navigate } from "../router";

export default function SetupCheck() {
  const [report, setReport] = useState<HealthReport | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [fixing, setFixing] = useState<string | null>(null);

  const load = () => {
    setError(null);
    setReport(null);
    api.health().then(setReport).catch((e) => setError(toFriendly(e)));
  };
  useEffect(load, []);

  const fix = async (id: string) => {
    if (id === "settings") return navigate("/settings");
    if (id === "storage") return navigate("/library");
    setFixing(id);
    try {
      const res = await api.fix(id);
      toast(res.message);
      if (id === "setup" || id === "ffmpeg") {
        window.location.href = "/";
        return;
      }
      load();
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setFixing(null);
    }
  };

  return (
    <div className="mx-auto max-w-3xl px-4 py-10">
      <Link href="/settings" className="text-sm text-muted underline underline-offset-4">
        ← Settings
      </Link>
      <h1 className="mt-3 text-3xl font-bold tracking-tight">Check my setup</h1>
      <p className="mt-2 text-muted">Everything ClipMaker needs, and whether it's working.</p>
      {error && (
        <div className="mt-6">
          <ErrorPanel error={error} onAction={load} />
        </div>
      )}
      {!report && !error && (
        <div className="mt-10">
          <Spinner label="Checking…" />
        </div>
      )}
      {report && (
        <>
          <p className={`mt-6 rounded-2xl px-4 py-3 font-medium ${report.ok ? "bg-ok/10 text-ok" : "bg-danger/10 text-danger"}`} role="status">
            {report.ok ? "Everything needed is working." : "Something needs fixing. Use the buttons below."}
          </p>
          <ul className="mt-6 divide-y divide-line rounded-3xl border border-line bg-surface">
            {report.items.map((item) => (
              <li key={item.id} className="flex items-start gap-4 px-5 py-4">
                <span aria-hidden className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-sm font-bold ${item.ok ? "bg-ok/15 text-ok" : "bg-danger/15 text-danger"}`}>
                  {item.ok ? "✓" : "!"}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-medium">
                    {item.label}
                    <span className="sr-only">{item.ok ? ": working" : ": problem"}</span>
                  </p>
                  <p className="text-sm text-muted">{item.message}</p>
                </div>
                {item.fix && item.fix_label && (!item.ok || item.fix === "ytdlp") && (
                  <Button size="sm" variant={item.ok ? "secondary" : "primary"} busy={fixing === item.fix} onClick={() => void fix(item.fix!)}>
                    {item.fix_label}
                  </Button>
                )}
              </li>
            ))}
          </ul>
          <Button className="mt-6" onClick={load}>
            Check again
          </Button>
        </>
      )}
    </div>
  );
}
