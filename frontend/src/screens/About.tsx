// Settings > About and licenses: everything ClipMaker includes or downloads, what each part is for and its
// license. A license's text is fetched when you ask for it.
import { useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { api, toFriendly, type AboutOut, type FriendlyError } from "../api/client";
import { Button, Dialog, ErrorPanel, LinkButton, Skeleton } from "../ui";

type Part = AboutOut["groups"][number]["parts"][number];
type Reading = { name: string; text: string | null; error: string | null };

function PartRow({ part, onRead, compact, showSource }: { part: Part; onRead: (p: Part) => void; compact: boolean; showSource: boolean }) {
  return (
    <li className={`grid items-start gap-x-6 gap-y-1 ${compact ? "py-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_9rem]" : "py-3 sm:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_9rem]"}`}>
      <div className="min-w-0">
        <p className="break-words font-medium text-paper">
          {part.name}
          {part.version && <span className="ml-2 text-sm font-normal text-muted tabular">{part.version}</span>}
        </p>
        {part.use && <p className="text-sm text-muted">{part.use}</p>}
      </div>
      <div className="min-w-0 text-sm">
        <p className="break-words">{part.license}</p>
        {showSource && <p className="text-muted">{part.source}</p>}
      </div>
      <div className="sm:justify-self-end">
        {part.license_id && (
          <Button size="sm" variant="quiet" onClick={() => onRead(part)} aria-label={`Read the license of ${part.name}`}>
            Read the license
          </Button>
        )}
      </div>
    </li>
  );
}

export default function About() {
  const [about, setAbout] = useState<AboutOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [reading, setReading] = useState<Reading | null>(null);
  const [showAll, setShowAll] = useState<Record<string, boolean>>({});

  const load = () => {
    setError(null);
    api.about().then(setAbout).catch((e) => setError(toFriendly(e)));
  };
  useEffect(load, []);

  const read = (p: Part) => {
    if (!p.license_id) return;
    setReading({ name: p.name, text: null, error: null });
    api
      .licenseText(p.license_id)
      .then((l) => setReading({ name: p.name, text: l.text, error: null }))
      .catch((e) => setReading({ name: p.name, text: null, error: toFriendly(e).title }));
  };

  return (
    <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6">
      <LinkButton href="/settings" variant="quiet" size="sm" icon={ArrowLeft} className="-ml-2 mb-4">
        Settings
      </LinkButton>
      <h1 className="font-display text-3xl font-semibold">About and licenses</h1>
      <p className="mt-3 max-w-prose text-base text-muted">
        ClipMaker <span className="tabular">{about?.version ?? ""}</span> is made from these parts, each with its license.
      </p>

      {error && (
        <div className="mt-8">
          <ErrorPanel error={error} onAction={load} />
        </div>
      )}
      {!about && !error && (
        <div className="mt-8 space-y-3" aria-hidden>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-12" />
          ))}
        </div>
      )}

      {about?.groups.map((g) => {
        const long = g.parts.length > 15;
        const shown = long && !showAll[g.title] ? [] : g.parts;
        const listId = `parts-${g.title.replace(/\W+/g, "-").toLowerCase()}`;
        const compact = long || g.title.startsWith("Libraries");
        // Said once under the heading when every part of the group shares it.
        const same = g.parts.every((p) => p.source === g.parts[0]?.source);
        return (
          <section key={g.title} aria-labelledby={`${listId}-title`} className="mt-10">
            <h2 id={`${listId}-title`} className="font-display text-xl font-semibold">
              {g.title}
            </h2>
            {g.note && <p className="mt-1 max-w-prose text-sm text-muted">{g.note}</p>}
            {same && !compact && !g.note && g.parts[0] && <p className="mt-1 text-sm text-muted">{g.parts[0].source}.</p>}
            {long && (
              <Button size="sm" className="mt-3" aria-expanded={!!showAll[g.title]} aria-controls={listId} onClick={() => setShowAll((s) => ({ ...s, [g.title]: !s[g.title] }))}>
                {showAll[g.title] ? "Hide them" : `Show all ${g.parts.length}`}
              </Button>
            )}
            <ul id={listId} className={`divide-y divide-line ${shown.length ? "mt-3 border-y border-line" : ""}`}>
              {shown.map((p) => (
                <PartRow key={p.name} part={p} onRead={read} compact={compact} showSource={!same && !compact} />
              ))}
            </ul>
          </section>
        );
      })}

      <Dialog wide open={!!reading} title={reading ? `License: ${reading.name}` : "License"} onClose={() => setReading(null)} actions={<Button onClick={() => setReading(null)}>Close</Button>}>
        {reading?.error ? (
          <p role="alert">{reading.error}</p>
        ) : reading?.text == null ? (
          <Skeleton className="h-40" />
        ) : (
          <pre className="whitespace-pre-wrap break-words font-sans text-sm text-muted">{reading.text}</pre>
        )}
      </Dialog>
    </div>
  );
}
