// A second caption language (brief section 5.5): translate the clip's caption groups with the AI, offline with a
// downloaded Argos model, or type it yourself; every line stays editable; shown on the video or only as its own
// .srt file. The translation lives in the captions track of the edit, so Undo and autosave cover it.
import { useEffect, useRef, useState } from "react";
import { Download, Languages, Trash2 } from "lucide-react";
import { api, toFriendly, type TranslateOptions, type TranslationModel, type WindowWord } from "../api/client";
import { Button, ProgressBar, Segmented, Select, TextArea, Toggle, toast } from "../ui";
import { captionsTrack, type Doc } from "./doc";
import { Section } from "./panel-parts";
import { dollars, useAi } from "./ai";
import type { EditorStore } from "./store";

type CaptionTranslation = NonNullable<NonNullable<ReturnType<typeof captionsTrack>>["translation"]>;

const MADE_BY: Record<CaptionTranslation["source"], string> = { ai: "Translated by the AI", offline: "Translated offline", typed: "Typed by you" };

function mb(bytes?: number | null): string {
  return bytes ? `${Math.max(1, Math.round(bytes / 1024 / 1024))} MB` : "";
}

export default function TranslationSection({ store, doc, heard, clipId }: { store: EditorStore; doc: Doc; heard: WindowWord[]; clipId: number }) {
  const tr = captionsTrack(doc)?.translation ?? null;
  const [opts, setOpts] = useState<TranslateOptions | null>(null);
  const [failed, setFailed] = useState(false);
  const reload = () => api.translateOptions(clipId).then((o) => {
    setOpts(o);
    setFailed(false);
  }).catch(() => setFailed(true));
  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipId]);
  const edit = store.getState().edit;
  const put = (label: string, change: (t: CaptionTranslation) => void, group?: string) =>
    edit(label, (d) => {
      const t = captionsTrack(d)?.translation;
      if (t) change(t);
    }, group);

  return (
    <Section title="Second language">
      {!tr && <Start store={store} clipId={clipId} opts={opts} failed={failed} heard={heard} onModel={reload} />}
      {tr && (
        <>
          <p className="text-sm text-muted">
            {opts?.languages.find((l) => l.code === tr.lang)?.name ?? tr.lang} · {MADE_BY[tr.source]}
          </p>
          <Toggle label="Show it on the video" checked={tr.onScreen}
            hint={tr.onScreen ? "Under or over your captions, in its own plain style." : "Only in its own .srt file, to upload as subtitles."}
            onChange={(on) => put(on ? "Showed the translation" : "Hid the translation", (t) => void (t.onScreen = on))} />
          {tr.onScreen && (
            <Segmented label="Where the translation goes" value={tr.position}
              options={[{ value: "top", label: "Top" }, { value: "bottom", label: "Bottom" }]}
              onChange={(v) => put("Moved the translation", (t) => void (t.position = v))} />
          )}
          <ol aria-label="Translated lines" className="space-y-3">
            {tr.lines.map((line, n) => (
              <li key={`${line.first}-${line.last}`} className="space-y-1">
                <p className="text-sm text-muted" lang={opts?.source}>{line.source}</p>
                <TextArea rows={2} className="min-h-0 resize-y" aria-label={`Translation of: ${line.source}`} lang={tr.lang} value={line.text} maxLength={300}
                  placeholder="Type the translation"
                  onChange={(e) => put("Edited the translation", (t) => void (t.lines[n].text = e.target.value), `tr-line-${n}`)}
                  onBlur={() => store.getState().endGroup()} />
              </li>
            ))}
          </ol>
          <p className="rounded-md bg-raised px-3 py-2 text-sm">{opts?.native_note ?? "Machine translations can be wrong. Ask someone who speaks the language to check an important post."}</p>
          <div className="flex flex-wrap items-center gap-3">
            <a href={`/api/clips/${clipId}/translation.srt`} download
              className="inline-flex items-center gap-1.5 font-semibold text-amber-text underline-offset-2 hover:underline">
              <Download aria-hidden size={16} /> Download the {tr.lang} .srt
            </a>
            <Button size="sm" variant="quiet" onClick={() => edit("Removed the translation", (d) => {
              const t = captionsTrack(d);
              if (t) t.translation = null;
            })}>
              <Trash2 aria-hidden size={16} /> Remove the translation
            </Button>
          </div>
        </>
      )}
    </Section>
  );
}

function Start({ store, clipId, opts, failed, heard, onModel }: {
  store: EditorStore; clipId: number; opts: TranslateOptions | null; failed: boolean; heard: WindowWord[]; onModel: () => void;
}) {
  const ai = useAi();
  const [lang, setLang] = useState("es");
  const [busy, setBusy] = useState<"" | "ai" | "offline" | "blank">("");
  const choice = opts?.languages.find((l) => l.code === lang) ?? opts?.languages[0];
  useEffect(() => {
    if (opts && !opts.languages.some((l) => l.code === lang) && opts.languages[0]) setLang(opts.languages[0].code);
  }, [opts, lang]);
  if (failed) return <p className="text-muted">The languages couldn't be loaded. Reopen the panel to try again.</p>;
  if (!opts || !choice) return <p className="text-muted">Loading the languages…</p>;
  const chars = heard.reduce((n, w) => n + w.text.length + 1, 0);
  const cost = ai.estimate(chars / 3.5 + 200, chars / 2.5 + 1500);

  const go = async (how: "ai" | "offline" | "blank") => {
    setBusy(how);
    try {
      const r = await api.translate(clipId, store.getState().doc, choice.code, how);
      store.getState().edit(`Translated the captions into ${choice.name}`, (d) => {
        const t = captionsTrack(d);
        if (t) t.translation = r.translation as CaptionTranslation;
      });
      if (r.source === "ai") toast(`Translated into ${choice.name}. That cost ${dollars(r.cost_usd)}.`);
      else if (r.source === "offline") toast(`Translated into ${choice.name} on this computer.${r.note ? ` ${r.note}` : ""}`);
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">
        Add captions in another language, spoken in {opts.source_name} now. Each line follows its own words, also when you cut.
      </p>
      <label className="block space-y-1">
        <span className="text-sm font-semibold">Translate into</span>
        <Select value={choice.code} onChange={(e) => setLang(e.target.value)}>
          {opts.languages.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
        </Select>
      </label>
      <div className="flex flex-wrap gap-2">
        {opts.ai && (
          <Button size="sm" variant="primary" disabled={!!busy} aria-busy={busy === "ai"} onClick={() => go("ai")}>
            <Languages aria-hidden size={16} /> {busy === "ai" ? "Translating…" : "Translate with AI"}
          </Button>
        )}
        {choice.offline === "ready" && (
          <Button size="sm" variant={opts.ai ? "secondary" : "primary"} disabled={!!busy} aria-busy={busy === "offline"} onClick={() => go("offline")}>
            {busy === "offline" ? "Translating…" : "Translate offline"}
          </Button>
        )}
        <Button size="sm" variant="quiet" disabled={!!busy} onClick={() => go("blank")}>Type it myself</Button>
      </div>
      {opts.ai && <p className="text-sm text-muted">With the AI: {dollars(cost)} on your Anthropic account, from this month's AI budget.</p>}
      {!opts.ai && opts.ai_note && <p className="text-sm text-muted">{opts.ai_note}</p>}
      {choice.offline === "download" && <ModelDownload pairs={choice.download} name={choice.name} viaEnglish={choice.via_english} onDone={onModel} />}
      {choice.offline === "none" && <p className="text-sm text-muted">There's no offline model for {choice.name} yet.</p>}
      {choice.offline === "ready" && <ModelLicenses pairs={choice.models} name={choice.name} />}
      <p className="text-sm text-muted">{opts.offline_about}</p>
    </div>
  );
}

function ModelDownload({ pairs, name, viaEnglish, onDone }: { pairs: string[]; name: string; viaEnglish: boolean; onDone: () => void }) {
  const [states, setStates] = useState<Record<string, TranslationModel>>({});
  const timer = useRef<number | null>(null);
  useEffect(() => {
    let alive = true;
    Promise.all(pairs.map((p) => api.translationModel(p))).then((all) => alive && setStates(Object.fromEntries(all.map((m) => [m.pair, m])))).catch(() => undefined);
    return () => {
      alive = false;
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [pairs]);
  const list = pairs.map((p) => states[p]).filter(Boolean);
  const running = list.some((m) => m.state === "running");
  const total = list.reduce((n, m) => n + (m.total ?? 0), 0);
  const done = list.reduce((n, m) => n + (m.state === "done" ? m.total ?? 0 : m.done), 0);
  const error = list.find((m) => m.state === "failed")?.error;

  const poll = () => {
    timer.current = window.setTimeout(async () => {
      const all = await Promise.all(pairs.map((p) => api.translationModel(p))).catch(() => null);
      if (!all) return poll();
      setStates(Object.fromEntries(all.map((m) => [m.pair, m])));
      if (all.every((m) => m.state === "done")) {
        toast(`The ${name} model is ready.`);
        onDone();
      } else if (all.some((m) => m.state === "running")) poll();
    }, 700);
  };
  const start = async () => {
    try {
      const all = await Promise.all(pairs.map((p) => api.downloadTranslationModel(p)));
      setStates(Object.fromEntries(all.map((m) => [m.pair, m])));
      poll();
    } catch (e) {
      toast(toFriendly(e).message);
    }
  };

  return (
    <div className="space-y-2 rounded-md border border-line p-3">
      <p className="text-sm">
        To translate into {name} offline, download its model once{total ? ` (${mb(total)})` : ""}.
        {viaEnglish ? " It goes through English, so that needs two models." : ""}
      </p>
      {running ? (
        <ProgressBar value={total ? done / total : 0} label={`Downloading the ${name} model`} size="sm" />
      ) : (
        <Button size="sm" onClick={start}><Download aria-hidden size={16} /> Download the {name} model</Button>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}

/** The downloaded models' licenses: named when their README names one, and the README itself to read. */
function ModelLicenses({ pairs, name }: { pairs: string[]; name: string }) {
  const [models, setModels] = useState<TranslationModel[] | null>(null);
  useEffect(() => {
    let alive = true;
    Promise.all(pairs.map((p) => api.translationModel(p))).then((m) => alive && setModels(m)).catch(() => alive && setModels([]));
    return () => {
      alive = false;
    };
  }, [pairs]);
  if (!models) return null;
  const named = models.map((m) => m.license_name).filter(Boolean);
  const unnamed = models.some((m) => !m.license_name);
  return (
    <div className="space-y-1 text-sm">
      {named.length > 0 && !unnamed && (
        <p className="text-muted">
          The {name} model{models.length > 1 ? "s are" : " is"} under {[...new Set(named)].join(" and ")}.
          {named.some((n) => n.startsWith("CC BY")) ? " That license allows any use, also for money, with credit to the authors named below." : ""}
        </p>
      )}
      {unnamed && (
        <p className="text-muted">
          {models.length > 1 ? "One of the models for " + name : "The " + name + " model"} names no license, only the data it learnt from.
          For a post that earns money, the safer choice is the AI or typing it yourself.
        </p>
      )}
      <details>
        <summary className="cursor-pointer font-semibold">Read what the model says about itself</summary>
        {models.map((m) => (
          <pre key={m.pair} className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-raised p-2 text-xs">
            {m.license || "This model came without a README."}
          </pre>
        ))}
      </details>
    </div>
  );
}
