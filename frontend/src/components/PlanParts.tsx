// Pieces the Plan screen, the Post panel and the approval page share: platform colors and names, the time zone
// this computer uses, and the dialog that puts a clip on the plan or moves a planned post.
import { useEffect, useRef, useState } from "react";
import { CalendarPlus } from "lucide-react";
import { api, toFriendly, type PlanResult, type PlatformId } from "../api/client";
import { Button, Dialog, Field, Input, toast } from "../ui";

export const PLAN_PLATFORMS: { id: PlatformId; name: string; dot: string; stripe: string }[] = [
  { id: "youtube", name: "YouTube", dot: "bg-platform-youtube", stripe: "border-l-platform-youtube" },
  { id: "instagram", name: "Instagram", dot: "bg-platform-instagram", stripe: "border-l-platform-instagram" },
  { id: "facebook", name: "Facebook", dot: "bg-platform-facebook", stripe: "border-l-platform-facebook" },
  { id: "tiktok", name: "TikTok", dot: "bg-platform-tiktok", stripe: "border-l-platform-tiktok" },
];
export const PLATFORM = Object.fromEntries(PLAN_PLATFORMS.map((p) => [p.id, p])) as Record<PlatformId, (typeof PLAN_PLATFORMS)[number]>;

export function PlatformDot({ id }: { id: PlatformId }) {
  return <span aria-hidden className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${PLATFORM[id].dot}`} />;
}

/** This computer's time zone and clock, as the browser knows them (the plan shows times in it). */
export function localClock(): { zone: string; h12: boolean } {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const cycle = new Intl.DateTimeFormat(undefined, { hour: "numeric" }).resolvedOptions().hourCycle;
  return { zone, h12: cycle === "h11" || cycle === "h12" };
}

/** The message of a refusal (a rule broken, not ready yet), for a toast. */
export function refusal(e: unknown): string {
  const f = toFriendly(e);
  return f.message || f.title;
}

/**
 * Pick a day and time: for "Add to plan" (a clip) or "Move" (a planned post). It starts at the next free slot, or
 * the post's own time. The server checks the rules and says what doesn't fit.
 */
export function PlanTimeDialog({
  open,
  onClose,
  onDone,
  platform,
  what,
  clipId,
  postId,
  day: startDay,
  time: startTime,
}: {
  open: boolean;
  onClose: () => void;
  onDone: (r: PlanResult) => void;
  platform: PlatformId;
  what: string;
  clipId?: number;
  postId?: number;
  day?: string;
  time?: string;
}) {
  const [day, setDay] = useState(startDay ?? "");
  const [time, setTime] = useState(startTime ?? "");
  const [hint, setHint] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Set once the user types a day or time: the next free time, which arrives a moment later, doesn't replace it.
  const typed = useRef(false);
  useEffect(() => {
    if (!open) return;
    typed.current = false;
    setError(null);
    if (startDay) {
      setDay(startDay);
      setTime(startTime ?? "");
      setHint("");
      return;
    }
    let live = true;
    api.planNext(platform).then(
      (n) => {
        if (!live) return;
        if (!typed.current) {
          setDay(n.day);
          setTime(n.time);
        }
        setHint(`The next free time for ${PLATFORM[platform].name} is ${n.words}.`);
      },
      (e) => live && setHint(refusal(e)),
    );
    return () => {
      live = false;
    };
  }, [open, platform, startDay, startTime]);

  const save = async () => {
    if (!day) {
      setError("Pick a day.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const r = postId !== undefined ? await api.movePlanned(postId, day, time || undefined) : await api.addToPlan(clipId!, platform, day, time || undefined);
      onDone(r);
      if (r.note) toast(r.note);
    } catch (e) {
      setError(refusal(e));
    } finally {
      setBusy(false);
    }
  };
  const moving = postId !== undefined;
  return (
    <Dialog
      open={open}
      title={moving ? `Move “${what}”` : `Plan “${what}” for ${PLATFORM[platform].name}`}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" icon={CalendarPlus} busy={busy} onClick={() => void save()}>
            {moving ? "Move" : "Add to plan"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {hint && <p className="text-sm">{hint}</p>}
        <div className="grid grid-cols-2 gap-3">
          <Field label="Day">{(p) => <Input {...p} type="date" value={day} onChange={(e) => { typed.current = true; setDay(e.target.value); }} required />}</Field>
          <Field label="Time" hint="Empty: the first free time that day.">
            {(p) => <Input {...p} type="time" step={300} value={time} onChange={(e) => { typed.current = true; setTime(e.target.value); }} />}
          </Field>
        </div>
        {error && (
          <p role="alert" className="text-sm font-semibold text-danger">
            {error}
          </p>
        )}
        <p className="text-sm">
          {platform === "tiktok"
            ? "Nothing is sent: at its time ClipMaker reminds you to post it on TikTok yourself."
            : "Nothing is sent yet. About 30 minutes before, ClipMaker asks you to approve it, and it waits until you do."}
        </p>
      </div>
    </Dialog>
  );
}
