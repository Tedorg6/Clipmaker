// Who is speaking (brief section 6.1): the voices ClipMaker told apart, their names, and the clip filter.
import { useState } from "react";
import { Pencil, Users } from "lucide-react";
import { api, toFriendly, type ClipOut, type ClipSpeaker, type ProjectDetail, type Speaker } from "../api/client";
import { Button, Dialog, Field, IconButton, Input, toast } from "../ui";

/** A clip counts as "where X speaks" when X says at least this share of its words. */
export const SPEAKS_IN = 0.25;

export function speakerLabel(sp: Pick<Speaker, "id" | "name">): string {
  return sp.name || `Speaker ${sp.id + 1}`;
}

export function speaksIn(clip: ClipOut, speakerId: number): boolean {
  return (clip.speakers ?? []).some((s) => s.id === speakerId && s.share >= SPEAKS_IN);
}

/** A round swatch in the voice's colour. */
export function Swatch({ color, size = 10 }: { color: string; size?: number }) {
  return <span aria-hidden className="inline-block shrink-0 rounded-full" style={{ background: color, width: size, height: size }} />;
}

/** Who talks in a clip: the voices with at least a small share, most first. */
export function SpeakerDots({ shares, speakers }: { shares: ClipSpeaker[]; speakers: Speaker[] }) {
  const byId = new Map(speakers.map((s) => [s.id, s]));
  const shown = shares.filter((s) => s.share >= 0.1 && byId.has(s.id));
  if (shown.length === 0 || speakers.length < 2) return null;
  const text = shown.map((s) => `${speakerLabel(byId.get(s.id)!)} ${Math.round(s.share * 100)}%`).join(", ");
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5" title={`Who talks: ${text}`}>
      <span className="sr-only">Who talks: {text}</span>
      {shown.map((s) => (
        <span key={s.id} aria-hidden className="inline-flex min-w-0 items-center gap-1">
          <Swatch color={byId.get(s.id)!.color} size={8} />
          <span className="truncate">{speakerLabel(byId.get(s.id)!)}</span>
        </span>
      ))}
    </span>
  );
}

/** The voices in the video: filter the clips by one, rename them, or find them in an older project. */
export function SpeakerBar({
  project,
  filter,
  onFilter,
  working,
  onRenamed,
}: {
  project: ProjectDetail;
  filter: number | null;
  onFilter: (id: number | null) => void;
  /** A voice got a new name: read the project again. */
  onRenamed?: () => void;
  working: boolean;
}) {
  const [renaming, setRenaming] = useState<Speaker | null>(null);
  const [finding, setFinding] = useState(false);
  const speakers = project.speakers ?? [];
  const done = project.clips.filter((c) => c.status === "done");

  if (!project.speakers_checked) {
    if (!project.has_transcript || project.no_speech || !project.has_source || working) return null;
    const find = async () => {
      setFinding(true);
      try {
        await api.findSpeakers(project.id);
      } catch (e) {
        toast(toFriendly(e).title);
      } finally {
        setFinding(false);
      }
    };
    return (
      <div className="mt-6 flex flex-wrap items-center gap-3 rounded-lg bg-panel px-4 py-3">
        <Users aria-hidden size={18} className="text-muted" />
        <p className="text-base">ClipMaker can tell the voices in this video apart, to frame whoever is talking and find clips by who speaks.</p>
        <Button size="sm" onClick={find} busy={finding}>
          Find who is speaking
        </Button>
      </div>
    );
  }
  if (speakers.length < 2) return null;

  return (
    <div className="mt-6 flex flex-wrap items-center gap-2" role="group" aria-label="Only clips where this person speaks">
      <span className="mr-1 text-sm font-semibold text-muted">Who's talking</span>
      <button
        type="button"
        aria-pressed={filter === null}
        onClick={() => onFilter(null)}
        className={`rounded-full px-3 py-1.5 text-sm font-semibold pointer-coarse:py-2.5 ${filter === null ? "bg-paper text-bay" : "bg-panel text-paper hover:bg-raised"}`}
      >
        Everyone
      </button>
      {speakers.map((sp) => {
        const on = filter === sp.id;
        const count = done.filter((c) => speaksIn(c, sp.id)).length;
        return (
          <span key={sp.id} className={`inline-flex items-center rounded-full ${on ? "bg-paper text-bay" : "bg-panel text-paper"}`}>
            <button
              type="button"
              aria-pressed={on}
              onClick={() => onFilter(on ? null : sp.id)}
              className={`inline-flex items-center gap-2 rounded-l-full py-1.5 pl-3 pr-2 text-sm font-semibold pointer-coarse:py-2.5 ${on ? "" : "hover:bg-raised"}`}
              title={`Only clips where ${speakerLabel(sp)} speaks`}
            >
              <Swatch color={sp.color} />
              {speakerLabel(sp)}
              <span className={`tabular font-normal ${on ? "text-bay/70" : "text-muted"}`}>{count}</span>
            </button>
            <IconButton
              label={`Rename ${speakerLabel(sp)}`}
              icon={Pencil}
              size="sm"
              variant="quiet"
              className={`rounded-l-none rounded-r-full ${on ? "text-bay hover:bg-black/10" : ""}`}
              onClick={() => setRenaming(sp)}
            />
          </span>
        );
      })}
      {renaming && <RenameDialog projectId={project.id} speaker={renaming} onClose={() => setRenaming(null)} onSaved={() => onRenamed?.()} />}
    </div>
  );
}

export function RenameDialog({ projectId, speaker, onClose, onSaved }: { projectId: number; speaker: Speaker; onClose: () => void; onSaved?: (all: Speaker[]) => void }) {
  const [name, setName] = useState(speaker.name);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      onSaved?.(await api.renameSpeaker(projectId, speaker.id, name.trim()));
      onClose();
    } catch (e) {
      toast(toFriendly(e).title);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open
      title={`Name ${speakerLabel(speaker)}`}
      onClose={onClose}
      actions={
        <>
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} onClick={save}>
            Save
          </Button>
        </>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <Field label="Name" hint="Shown in this project only, and in captions if you turn speaker names on. Leave it empty for the number.">
          {(p) => <Input {...p} value={name} maxLength={40} autoFocus onChange={(e) => setName(e.target.value)} placeholder={`Speaker ${speaker.id + 1}`} />}
        </Field>
      </form>
    </Dialog>
  );
}
