// Settings: "Speed on this computer". The editor's targets next to what was measured here while you edited and
// exported (nothing is run on purpose, and nothing leaves the computer). "Copy as a table" gives the numbers
// as Markdown, for the README.
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { clearSpeed, readSpeed, speedRows, speedTable, type Exported, type SpeedLog } from "../speed";
import { Button, toast } from "../ui";

export function SpeedCheck() {
  const [log, setLog] = useState<SpeedLog>(() => readSpeed());
  const [exports, setExports] = useState<Exported[]>([]);
  useEffect(() => {
    api.exportSpeed().then(setExports).catch(() => undefined);
  }, []);
  const rows = speedRows(log, exports);
  const copy = async () => {
    const browser = /Edg\//.test(navigator.userAgent) ? "Edge" : /Chrome\//.test(navigator.userAgent) ? "Chrome" : /Firefox\//.test(navigator.userAgent) ? "Firefox" : "Safari";
    try {
      await navigator.clipboard.writeText(speedTable(rows, new Date(), browser));
      toast("Copied. Paste it into the README under “Speed”.");
    } catch {
      toast("The browser didn't allow copying. Select the table and copy it instead.");
    }
  };
  return (
    <>
      <ul className="divide-y divide-line border-y border-line text-sm" aria-label="Speed targets and what was measured here">
        {rows.map((r) => (
          <li key={r.what} className="grid gap-x-6 gap-y-1 py-2.5 sm:grid-cols-2">
            <div>
              <p className="font-medium text-paper">{r.what}</p>
              <p className="text-muted">Target: {r.target}</p>
            </div>
            <p>
              {r.got ? (
                <>
                  <span className={`mr-2 inline-block rounded-sm border px-1.5 text-xs font-semibold ${r.met ? "border-ok text-ok" : "border-amber text-amber-text"}`}>{r.met ? "Met" : "Slower"}</span>
                  {r.got}
                </>
              ) : (
                <span className="text-muted">Not measured yet. {r.how}</span>
              )}
            </p>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-3">
        <Button size="sm" onClick={() => void copy()}>Copy as a table</Button>
        <Button size="sm" variant="quiet" onClick={() => {
          clearSpeed();
          setLog({});
        }}>Clear the measurements</Button>
      </div>
    </>
  );
}
