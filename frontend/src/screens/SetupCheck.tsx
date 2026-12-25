import { useEffect, useState } from "react";
import { api, toFriendly, type FriendlyError, type HealthReport } from "../api/client";
import { CircleAlert, CircleCheck, RefreshCw } from "lucide-react";
import { Button, ErrorPanel, Skeleton, toast } from "../ui";
import { navigate } from "../router";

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
    <div className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
      <h1 className="font-display text-3xl font-semibold">Check my setup</h1>
      <p className="mt-2 text-base text-muted">Everything ClipMaker needs, and whether it's working.</p>
      {error && (
        <div className="mt-6">
          <ErrorPanel error={error} onAction={load} />
        </div>
      )}
      {!report && !error && (
        <ul aria-label="Checking" className="mt-6 divide-y divide-line rounded-lg bg-panel">
          {[0, 1, 2, 3, 4].map((i) => (
            <li key={i} className="flex items-start gap-4 px-5 py-4">
              <Skeleton className="h-6 w-6 rounded-full" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-4 w-1/3" />
                <Skeleton className="h-4 w-2/3" />
              </div>
            </li>
          ))}
        </ul>
      )}
      {report && (
        <>
          <p className={`mt-6 flex items-center gap-2 text-base font-semibold ${report.ok ? "text-ok" : "text-danger"}`} role="status">
            {report.ok ? <CircleCheck aria-hidden size={20} /> : <CircleAlert aria-hidden size={20} />}
            {report.ok ? "Everything needed is working." : "Something needs fixing. Use the buttons below."}
          </p>
          <ul className="mt-4 divide-y divide-line rounded-lg bg-panel">
            {report.items.map((item) => (
              <li key={item.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-5 py-4">
                {item.ok ? (
                  <CircleCheck aria-hidden size={22} className="mt-0.5 shrink-0 text-ok" />
                ) : (
                  <CircleAlert aria-hidden size={22} className="mt-0.5 shrink-0 text-danger" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="text-base font-semibold">
                    {item.label}
                    <span className="sr-only">{item.ok ? ": working" : ": problem"}</span>
                  </p>
                  <p className="text-sm text-muted">{item.message}</p>
                </div>
                {item.fix && item.fix_label && (!item.ok || item.fix === "ytdlp") && (
                  <Button size="sm" variant={item.ok ? "secondary" : "primary"} busy={fixing === item.fix} onClick={() => void fix(item.fix!)} className="ml-10 sm:ml-0">
                    {item.fix_label}
                  </Button>
                )}
              </li>
            ))}
          </ul>
          <Button className="mt-6" icon={RefreshCw} onClick={load}>
            Check again
          </Button>
        </>
      )}
    </div>
  );
}
