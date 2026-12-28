// Templates: save this clip's style (captions, text, look, layout, logo, music volume, an intro or outro card)
// and use it on other clips; Apply to all copies a style to every clip of the video, after a look at three.
import { useCallback, useEffect, useState } from "react";
import { Check, MoreHorizontal, Plus } from "lucide-react";
import { api, toFriendly, type ExportOut, type FriendlyError, type TemplateOut, type TemplatePart } from "../api/client";
import { useBrandKit } from "../hooks/useBrandKit";
import { isActive, watchExport } from "../hooks/useExports";
import { Button, Dialog, ErrorPanel, Input, Menu, ProgressBar, Segmented, Select, Slider, Spinner, Toggle, toast } from "../ui";
import { asApi, type Doc } from "./doc";
import { PART_LABELS, partsIn, STYLE_PARTS } from "./export-helpers";
import { refreshLibrary } from "./library";
import type { EditorStore } from "./store";
import { useEditor } from "./store";
import { Section } from "./panel-parts";
import { DrawerEmpty } from "./DrawerEmpty";

let cache: TemplateOut[] | null = null;
function useTemplates(): [TemplateOut[] | null, (xs: TemplateOut[]) => void, FriendlyError | null, () => void] {
  const [list, setList] = useState<TemplateOut[] | null>(cache);
  const [error, setError] = useState<FriendlyError | null>(null);
  const set = useCallback((xs: TemplateOut[]) => {
    cache = xs;
    setList(xs);
  }, []);
  const load = useCallback(() => {
    setError(null);
    api.templates().then(set).catch((e) => setError(toFriendly(e)));
  }, [set]);
  useEffect(load, [load]);
  return [list, set, error, load];
}

export default function TemplatesDrawer({ store, clipId, projectId, clipCount, saveFirst, reload: reloadDoc }: {
  store: EditorStore; clipId: number; projectId: number; clipCount: number;
  /** Save the edit before Apply to all reads the clips from disk. */
  saveFirst: () => Promise<boolean>;
  /** Load this clip again after Apply to all changed it. */
  reload: () => Promise<void>;
}) {
  const [list, setList, error, reload] = useTemplates();
  const [saving, setSaving] = useState(false);
  const [applyAll, setApplyAll] = useState<{ source: "clip" | "template" | "brand"; templateId?: number } | null>(null);
  const [renaming, setRenaming] = useState<TemplateOut | null>(null);

  const applyHere = async (t: TemplateOut) => {
    try {
      const res = await api.applyTemplate(t.id, clipId, asApi(store.getState().doc));
      await refreshLibrary(projectId); // a logo or font of the template is now in this video's library
      store.getState().edit(`Used the template "${t.name}"`, (d) => Object.assign(d, structuredClone(res.document as Doc)));
      toast(`Used "${t.name}". Press Undo to go back.`);
    } catch (e) {
      toast(toFriendly(e).title);
    }
  };

  return (
    <div className="pb-6">
      {/* The drawer's own title says Templates, so the list needs no heading of its own. */}
      <section aria-label="My templates" className="space-y-4 border-b border-line px-4 py-4">
        {saving ? (
          <SaveForm store={store} clipId={clipId} onDone={(t) => {
            setSaving(false);
            if (t) {
              setList([t, ...(list ?? []).filter((x) => x.id !== t.id)]);
              toast(`Saved the template "${t.name}".`);
            }
          }} />
        ) : (
          list?.length !== 0 && <Button icon={Plus} className="w-full" onClick={() => setSaving(true)}>Save this clip as a template</Button>
        )}
        {error && <ErrorPanel compact error={error} onAction={reload} />}
        {!list && !error && <Spinner small label="Loading templates" />}
        {list && list.length === 0 && !saving && (
          <DrawerEmpty title="No templates yet." action="Save this clip as a template" onAction={() => setSaving(true)}>
            A template keeps a clip's captions, text styles, look, layout, logo and music volume, to use on other clips.
          </DrawerEmpty>
        )}
        {list && list.length > 0 && (
          <ul className="flex flex-col gap-2">
            {list.map((t) => (
              <li key={t.id} className="rounded-md border border-line p-3">
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold">{t.name}</p>
                    <p className="mt-0.5 text-xs text-muted">{t.part_labels.join(" · ")}</p>
                  </div>
                  <Menu
                    align="end"
                    trigger={(p) => (
                      <button {...p} type="button" aria-label={`More for ${t.name}`} className="-mr-1 -mt-1 inline-flex h-8 w-8 items-center justify-center rounded-md text-muted hover:bg-raised hover:text-paper">
                        <MoreHorizontal aria-hidden size={18} />
                      </button>
                    )}
                    items={[
                      ...(clipCount > 1 ? [{ label: "Use on all clips…", onSelect: () => setApplyAll({ source: "template", templateId: t.id }) }] : []),
                      { label: "Rename", onSelect: () => setRenaming(t) },
                      {
                        label: "Delete",
                        danger: true,
                        onSelect: () => void api.deleteTemplate(t.id).then((xs) => {
                          setList(xs);
                          toast(`Deleted the template "${t.name}".`);
                        }).catch((e) => toast(toFriendly(e).title)),
                      },
                    ]}
                  />
                </div>
                <Button size="sm" className="mt-2" onClick={() => void applyHere(t)}>Use on this clip</Button>
              </li>
            ))}
          </ul>
        )}
      </section>
      {clipCount > 1 && (
        <Section title="Apply to all clips">
          <p className="text-sm text-muted">Copy captions, look, layout or the logo from this clip, a template or your brand kit to every clip of this video. You see three of them first.</p>
          <Button className="w-full" onClick={() => setApplyAll({ source: "clip" })}>Apply to all clips…</Button>
        </Section>
      )}
      {applyAll && (
        <ApplyAllDialog store={store} clipId={clipId} projectId={projectId} templates={list ?? []} initial={applyAll} onClose={() => setApplyAll(null)}
          saveFirst={saveFirst} onChanged={(ids) => (ids.includes(clipId) ? reloadDoc() : Promise.resolve())} />
      )}
      <RenameDialog template={renaming} onClose={() => setRenaming(null)} onRenamed={(t) => setList((list ?? []).map((x) => (x.id === t.id ? t : x)))} />
    </div>
  );
}

function SaveForm({ store, clipId, onDone }: { store: EditorStore; clipId: number; onDone: (t: TemplateOut | null) => void }) {
  const doc = useEditor(store, (s) => s.doc);
  const available = partsIn(doc);
  const [name, setName] = useState("");
  const [parts, setParts] = useState<TemplatePart[]>(available);
  const [intro, setIntro] = useState({ on: false, text: "", duration: 2 });
  const [outro, setOutro] = useState({ on: false, text: "", duration: 2 });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);
  const chosen = [...parts, ...(intro.on && intro.text.trim() ? ["intro" as const] : []), ...(outro.on && outro.text.trim() ? ["outro" as const] : [])];

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const t = await api.saveTemplate({
        name: name.trim(),
        clip_id: clipId,
        parts: chosen,
        document: asApi(store.getState().doc),
        intro: intro.on && intro.text.trim() ? { text: intro.text.trim(), duration: intro.duration } : null,
        outro: outro.on && outro.text.trim() ? { text: outro.text.trim(), duration: outro.duration } : null,
      });
      onDone(t);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="flex flex-col gap-4 rounded-md border border-line p-3" onSubmit={(e) => {
      e.preventDefault();
      if (name.trim() && chosen.length) void save();
    }}>
      <div>
        <label htmlFor="template-name" className="mb-1.5 block text-sm font-semibold">Name</label>
        <Input id="template-name" value={name} maxLength={60} placeholder="Podcast, orange" autoFocus onChange={(e) => setName(e.target.value)} />
      </div>
      <fieldset>
        <legend className="mb-1.5 text-sm font-semibold">What it keeps</legend>
        <div className="flex flex-col gap-1">
          {STYLE_PARTS.map((p) => {
            const there = available.includes(p);
            return (
              <label key={p} className={`flex items-center gap-2 text-sm ${there ? "" : "text-muted"}`}>
                <input type="checkbox" className="h-4 w-4 accent-[var(--amber)]" disabled={!there} checked={there && parts.includes(p)}
                  onChange={(e) => setParts(e.target.checked ? [...parts, p] : parts.filter((x) => x !== p))} />
                {PART_LABELS[p]}
                {!there && <span className="text-xs">(this clip has none)</span>}
              </label>
            );
          })}
        </div>
      </fieldset>
      <CardFields label="Intro card" hint="Shown over the start of the clip." value={intro} onChange={setIntro} />
      <CardFields label="Outro card" hint="Shown over the end of the clip." value={outro} onChange={setOutro} />
      {error && <ErrorPanel compact error={error} onAction={() => void save()} />}
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="quiet" onClick={() => onDone(null)}>Cancel</Button>
        <Button size="sm" variant="primary" type="submit" busy={busy} disabled={!name.trim() || !chosen.length}>Save template</Button>
      </div>
    </form>
  );
}

function CardFields({ label, hint, value, onChange }: { label: string; hint: string; value: { on: boolean; text: string; duration: number }; onChange: (v: { on: boolean; text: string; duration: number }) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <Toggle label={label} hint={`${hint} In your brand kit's colors and font.`} checked={value.on} onChange={(on) => onChange({ ...value, on })} />
      {value.on && (
        <>
          <Input aria-label={`${label}: words`} value={value.text} maxLength={200} placeholder={label === "Intro card" ? "Watch this" : "Follow for more"} onChange={(e) => onChange({ ...value, text: e.target.value })} />
          <Slider label="How long" value={value.duration} min={0.5} max={6} step={0.5} unit=" s" onChange={(duration) => onChange({ ...value, duration })} />
        </>
      )}
    </div>
  );
}

function RenameDialog({ template, onClose, onRenamed }: { template: TemplateOut | null; onClose: () => void; onRenamed: (t: TemplateOut) => void }) {
  const [name, setName] = useState("");
  useEffect(() => setName(template?.name ?? ""), [template]);
  const save = async () => {
    if (!template || !name.trim()) return;
    try {
      onRenamed(await api.renameTemplate(template.id, name.trim()));
      onClose();
    } catch (e) {
      toast(toFriendly(e).title);
    }
  };
  return (
    <Dialog open={!!template} title="Rename the template" onClose={onClose}
      actions={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!name.trim()} onClick={() => void save()}>Rename</Button></>}>
      <label htmlFor="template-rename" className="mb-1.5 block text-sm font-semibold text-paper">Name</label>
      <Input id="template-rename" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void save()} />
    </Dialog>
  );
}

// --- Apply to all ------------------------------------------------------------------------------------------------

type Source = "clip" | "template" | "brand";
type Preview = { clip_id: number; title: string; job: ExportOut | null };

function ApplyAllDialog({ store, clipId, projectId, templates, initial, onClose, saveFirst, onChanged }: {
  store: EditorStore; clipId: number; projectId: number; templates: TemplateOut[];
  initial: { source: Source; templateId?: number }; onClose: () => void;
  saveFirst: () => Promise<boolean>; onChanged: (ids: number[]) => Promise<void>;
}) {
  const kit = useBrandKit();
  const hasBrand = !!kit && (!!kit.logo || kit.colors.length > 0 || kit.fonts.length > 0);
  const [source, setSource] = useState<Source>(initial.source);
  const [templateId, setTemplateId] = useState<number | undefined>(initial.templateId ?? templates[0]?.id);
  const template = templates.find((t) => t.id === templateId);
  const doc = useEditor(store, (s) => s.doc);
  const offered: TemplatePart[] =
    source === "clip" ? partsIn(doc)
    : source === "template" ? ((template?.parts ?? []) as TemplatePart[])
    : ([...(kit && (kit.colors.length || kit.fonts.length) ? ["captions"] : []), ...(kit?.logo ? ["logo"] : [])] as TemplatePart[]);
  const [parts, setParts] = useState<TemplatePart[]>([]);
  useEffect(() => setParts(source === "clip" ? offered.filter((p) => p === "captions" || p === "look") : offered), [source, templateId]); // eslint-disable-line react-hooks/exhaustive-deps
  const [previews, setPreviews] = useState<Preview[] | null>(null);
  const [count, setCount] = useState(0);
  const [busy, setBusy] = useState<"preview" | "apply" | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  useEffect(() => setPreviews(null), [source, templateId, parts.join(",")]);

  const body = (preview: boolean) => ({
    source, parts, preview,
    clip_id: source === "clip" ? clipId : null,
    document: source === "clip" ? asApi(store.getState().doc) : null,
    template_id: source === "template" ? templateId ?? null : null,
  });

  const preview = async () => {
    setBusy("preview");
    setError(null);
    try {
      const res = await api.applyToAll(projectId, body(true));
      setCount(res.clips);
      const list: Preview[] = res.previews.map((p) => ({ clip_id: p.clip_id, title: p.title, job: null }));
      setPreviews(list);
      res.previews.forEach((p, i) => {
        void watchExport(p.export_id, (job) => setPreviews((xs) => xs && xs.map((x, j) => (j === i ? { ...x, job } : x)))).catch(() => undefined);
      });
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(null);
    }
  };

  const apply = async () => {
    setBusy("apply");
    setError(null);
    try {
      if (!(await saveFirst())) return;
      const res = await api.applyToAll(projectId, body(false));
      await refreshLibrary(projectId);
      await onChanged(res.changed);
      onClose();
      if (!res.changed.length) toast("The clips already looked like that.");
      else {
        // Undo puts every changed clip back the way it was (each kept a restore point, also in its History).
        const undoAll = async () => {
          try {
            for (const id of res.changed) {
              const before = (await api.snapshots(id)).find((p) => p.reason === "before apply");
              if (before) await api.restoreSnapshot(id, before.id);
            }
            await onChanged(res.changed);
            toast("The clips are back the way they were.");
          } catch (e) {
            toast(toFriendly(e).title);
          }
        };
        toast(`Applied to ${res.changed.length} ${res.changed.length === 1 ? "clip" : "clips"}. Each has a restore point in its History.`, { label: "Undo", onClick: () => void undoAll() });
      }
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(null);
    }
  };

  const sources = [
    { value: "clip" as Source, label: "This clip" },
    ...(templates.length ? [{ value: "template" as Source, label: "A template" }] : []),
    ...(hasBrand ? [{ value: "brand" as Source, label: "My brand kit" }] : []),
  ];

  return (
    <Dialog open wide title="Apply to all clips" onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          {previews ? (
            <Button variant="primary" busy={busy === "apply"} disabled={!parts.length || busy !== null} onClick={() => void apply()}>
              Apply to {count} {count === 1 ? "clip" : "clips"}
            </Button>
          ) : (
            <Button variant="primary" busy={busy === "preview"} disabled={!parts.length || busy !== null} onClick={() => void preview()}>
              Show three clips first
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-4 text-paper">
        {sources.length > 1 && <Segmented label="Copy from" value={source} options={sources} onChange={setSource} />}
        {source === "template" && (
          <div>
            <label htmlFor="apply-template" className="mb-1.5 block text-sm font-semibold">Template</label>
            <Select id="apply-template" value={templateId ?? ""} onChange={(e) => setTemplateId(Number(e.target.value))}>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
          </div>
        )}
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">What to copy</legend>
          {offered.length ? (
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {offered.map((p) => (
                <label key={p} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="h-4 w-4 accent-[var(--amber)]" checked={parts.includes(p)}
                    onChange={(e) => setParts(e.target.checked ? [...parts, p] : parts.filter((x) => x !== p))} />
                  {source === "brand" && p === "captions" ? "Captions in my font and color" : PART_LABELS[p]}
                </label>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted">There's nothing to copy from here yet.</p>
          )}
        </fieldset>
        {error && <ErrorPanel compact error={error} onAction={() => void (previews ? apply() : preview())} />}
        {previews && (
          <div>
            <p className="mb-2 text-sm text-muted">
              How {count > 3 ? "three of the clips" : "the clips"} will look. Nothing has changed yet{count > 3 ? `; all ${count} change when you apply` : ""}.
            </p>
            <div className="grid grid-cols-3 gap-3">
              {previews.map((p) => (
                <figure key={p.clip_id} className="flex min-w-0 flex-col gap-1.5">
                  <div className="relative flex items-center justify-center overflow-hidden rounded-md border border-line bg-black" style={{ aspectRatio: `${doc.canvas.width} / ${doc.canvas.height}` }}>
                    {p.job?.status === "done" && p.job.file_url ? (
                      <img src={p.job.file_url} alt={`${p.title}, with the change`} className="h-full w-full object-contain" />
                    ) : p.job?.status === "failed" ? (
                      <span className="p-2 text-center text-xs text-muted">{p.job.error?.title ?? "This picture didn't work."}</span>
                    ) : (
                      <div className="w-4/5"><ProgressBar size="sm" value={p.job && isActive(p.job) ? p.job.progress : 0} label="Drawing" /></div>
                    )}
                  </div>
                  <figcaption className="flex items-center gap-1 truncate text-xs text-muted">
                    {p.job?.status === "done" && <Check aria-hidden size={12} className="shrink-0 text-ok" />}
                    <span className="truncate">{p.title}</span>
                  </figcaption>
                </figure>
              ))}
            </div>
          </div>
        )}
      </div>
    </Dialog>
  );
}
