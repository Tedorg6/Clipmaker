// Exports in the top bar: progress while any run (the editor stays free meanwhile), a list to stop one, and a
// short confirmation when one lands: the clip's picture settles into place with a check mark.
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Check, X } from "lucide-react";
import { api, toFriendly, type ExportOut } from "../api/client";
import { isActive, useExportChanges, useExportQueue } from "../hooks/useExports";
import { aboutTime, fileSize } from "../studio/export-helpers";
import { IconButton, ProgressBar, toast } from "../ui";

const LANDED_MS = 4000;

/** A ring that fills with the progress. */
function Ring({ value }: { value: number }) {
  const r = 9;
  const c = 2 * Math.PI * r;
  return (
    <svg aria-hidden width={22} height={22} viewBox="0 0 22 22" className="-rotate-90">
      <circle cx={11} cy={11} r={r} fill="none" strokeWidth={3} className="stroke-line" />
      <circle cx={11} cy={11} r={r} fill="none" strokeWidth={3} strokeLinecap="round" className="stroke-amber transition-[stroke-dashoffset] duration-300"
        strokeDasharray={c} strokeDashoffset={c * (1 - Math.max(0.02, Math.min(1, value)))} />
    </svg>
  );
}

export function ExportQueue({ compact = false }: { compact?: boolean }) {
  const queue = useExportQueue();
  const active = queue.filter(isActive);
  const [landed, setLanded] = useState<ExportOut | null>(null);
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  const onChange = useCallback((e: ExportOut) => {
    if (e.status === "done") setLanded(e);
  }, []);
  useExportChanges(onChange);
  useEffect(() => {
    if (!landed) return;
    const t = setTimeout(() => setLanded(null), LANDED_MS);
    return () => clearTimeout(t);
  }, [landed]);

  useEffect(() => {
    if (!open) return;
    const away = (ev: PointerEvent) => {
      if (wrap.current && !wrap.current.contains(ev.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const recent = queue.filter((e) => !isActive(e)).slice(-4);
  if (!active.length && !landed && !open) return null;

  const total = active.length ? active.reduce((s, e) => s + (e.status === "running" ? e.progress : 0), 0) / active.length : 1;
  const label = active.length
    ? `${active.length === 1 ? "Exporting" : `Exporting ${active.length} clips`}, ${Math.round(total * 100)}%`
    : "Exported";

  return (
    <div ref={wrap} className="relative" onKeyDown={(e) => {
      if (e.key === "Escape" && open) {
        e.stopPropagation();
        setOpen(false);
        button.current?.focus();
      }
    }}>
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex h-10 items-center gap-2 rounded-md px-2 text-sm font-semibold text-paper hover:bg-raised"
      >
        {!active.length && landed ? (
          <span key={landed.id} className="relative inline-block h-8 w-6">
            <span className="cm-settle block h-8 w-6 overflow-hidden rounded-[4px] bg-raised shadow-float">
              {landed.poster_url && <img src={landed.poster_url} alt="" className="h-full w-full object-cover" />}
            </span>
            <span className="cm-pop absolute -bottom-1 -right-1.5 flex h-4 w-4 items-center justify-center rounded-full bg-ok text-bay">
              <Check aria-hidden size={11} strokeWidth={3} />
            </span>
          </span>
        ) : (
          <Ring value={total} />
        )}
        <span className={compact ? "sr-only" : "max-md:sr-only"} aria-live="polite">{label}</span>
      </button>
      {open && (
        <div id={panelId} role="region" aria-label="Exports" className="absolute right-0 top-full z-40 mt-2 w-[min(92vw,22rem)] rounded-lg border border-line bg-panel p-2 shadow-float">
          {!active.length && !recent.length && <p className="p-3 text-sm text-muted">No exports right now.</p>}
          <ul className="flex flex-col">
            {[...active, ...recent.reverse()].map((e) => (
              <li key={e.id} className="flex items-center gap-3 rounded-md p-2">
                <div className="h-10 w-7 shrink-0 overflow-hidden rounded-sm bg-bay">
                  {e.poster_url && <img src={e.poster_url} alt="" className="h-full w-full object-cover" />}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold">{e.clip_title || "Untitled clip"}</p>
                  {isActive(e) ? (
                    <div className="mt-1">
                      <ProgressBar size="sm" value={e.status === "running" ? e.progress : 0} label={`Exporting ${e.clip_title || "the clip"}`} />
                      <p className="mt-1 text-xs text-muted">
                        {e.status === "queued" ? "Waiting its turn" : e.eta_seconds != null ? `${aboutTime(e.eta_seconds)} left` : "Starting"}
                        {` · ${e.quality.charAt(0).toUpperCase()}${e.quality.slice(1)}`}
                      </p>
                    </div>
                  ) : (
                    <p className={`truncate text-xs ${e.status === "failed" ? "text-danger" : "text-muted"}`}>
                      {e.status === "done" ? `Exported, version ${e.version}${e.size_bytes ? `, ${fileSize(e.size_bytes)}` : ""}` : e.status === "failed" ? e.error?.title ?? "It didn't finish." : "Stopped"}
                    </p>
                  )}
                </div>
                {isActive(e) ? (
                  <IconButton size="sm" label={`Stop exporting ${e.clip_title || "this clip"}`} icon={X}
                    onClick={() => void api.cancelExport(e.id).catch((x) => toast(toFriendly(x).title))} />
                ) : (
                  e.status === "done" && e.download_url && (
                    <a href={e.download_url} download className="shrink-0 rounded-md px-2 py-1 text-sm font-semibold text-amber-text hover:underline">
                      Download
                    </a>
                  )
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Mounted once: says "Exported" when an export started in this window lands, or why it didn't. */
export function ExportToasts() {
  useExportQueue(); // keeps the live connection while the app is open
  const onChange = useCallback((e: ExportOut) => {
    if (e.kind !== "export") return;
    if (e.status === "done") {
      toast("Exported", e.download_url ? { label: "Download", onClick: () => download(e.download_url!) } : undefined);
    } else if (e.status === "failed") {
      toast(`${e.clip_title || "The clip"} didn't export. ${e.error?.title ?? ""}`.trim());
    }
  }, []);
  useExportChanges(onChange);
  return null;
}

function download(url: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}
