// The Plan (brief section 9): a week or month of planned posts, a Ready tray of clips to drag onto it, each
// platform's rules, and Export all planned. Times are in this computer's time zone; nothing is posted without
// the user's OK (Ask first, brief 10.1).
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import {
  AlertTriangle, CalendarCheck, CalendarPlus, Check, ChevronLeft, ChevronRight, CircleAlert, Clock, ExternalLink, Hand, Loader2, Lock,
  MoreHorizontal, PackageOpen, Settings2, SkipForward, ThumbsUp,
} from "lucide-react";
import {
  api, toFriendly, type ExportPlannedOut, type FriendlyError, type PlanCard, type PlanDay, type PlanOut, type PlanRules, type PlanRulesOut,
  type PlanSuggestion, type PlatformId, type ReadyClip,
} from "../api/client";
import { Link, navigate } from "../router";
import { onPhone } from "../phone/mode";
import { AnchorButton, Button, Dialog, EmptyState, ErrorPanel, Field, IconButton, Input, LinkButton, Menu, Segmented, Select, Skeleton, Spinner, Switch, Thumb, toast, type MenuItem } from "../ui";
import { PLAN_PLATFORMS, PLATFORM, PlanTimeDialog, PlatformDot, localClock, refusal } from "../components/PlanParts";

const DRAG_TYPE = "application/x-clipmaker-plan";
type Dragged = { clip: number; platform: PlatformId; title: string } | { post: number; title: string };
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

const STATUS: Record<PlanCard["status"], { icon: typeof Check; tone: string }> = {
  planned: { icon: Clock, tone: "text-muted" },
  needs_ok: { icon: AlertTriangle, tone: "text-amber-text" },
  approved: { icon: ThumbsUp, tone: "text-ok" },
  posting: { icon: Loader2, tone: "text-muted animate-spin motion-reduce:animate-none" },
  with_platform: { icon: CalendarCheck, tone: "text-ok" },
  posted: { icon: Check, tone: "text-ok" },
  posted_manual: { icon: Check, tone: "text-ok" },
  uploaded_private: { icon: Lock, tone: "text-muted" },
  your_turn: { icon: Hand, tone: "text-amber-text" },
  failed: { icon: CircleAlert, tone: "text-danger" },
  skipped: { icon: SkipForward, tone: "text-muted" },
};

function gapWords(minutes: number): string {
  if (minutes >= 1440) return "1 day";
  if (minutes < 60) return `${minutes} minutes`;
  const h = minutes / 60;
  return `${h} hour${h === 1 ? "" : "s"}`;
}

function clockWords(hhmm: string, h12: boolean): string {
  if (!h12) return hhmm;
  const [h, m] = hhmm.split(":").map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`;
}

function readDrag(e: DragEvent): Dragged | null {
  try {
    return JSON.parse(e.dataTransfer.getData(DRAG_TYPE)) as Dragged;
  } catch {
    return null;
  }
}

function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

function addMonths(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth() + n);
  return d.toISOString().slice(0, 10);
}

export default function PlanScreen() {
  const phone = onPhone();
  const [view, setView] = useState<"week" | "month">(() => (localStorage.getItem("clipmaker.planView") === "month" ? "month" : "week"));
  const [anchor, setAnchor] = useState<string | undefined>(undefined);
  const [plan, setPlan] = useState<PlanOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [tray, setTray] = useState<PlatformId>(() => (localStorage.getItem("clipmaker.planTray") as PlatformId) || "youtube");
  const [ready, setReady] = useState<ReadyClip[] | null>(null);
  const [next, setNext] = useState<{ id: number; why: string; trying: boolean } | null>(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [planning, setPlanning] = useState<ReadyClip | null>(null);
  const [moving, setMoving] = useState<PlanCard | null>(null);
  const [dragging, setDragging] = useState(false);
  const zoneChecked = useRef(false);

  const load = useCallback(async () => {
    try {
      const p = await api.plan(view, anchor);
      setPlan(p);
      setError(null);
      // The plan shows times in this computer's time zone: tell ClipMaker which one it is (once a visit).
      if (!phone && !zoneChecked.current) {
        zoneChecked.current = true;
        const here = localClock();
        if (p.zone !== here.zone || p.zone_source !== "set" || p.clock_12h !== here.h12) {
          await api.setPlanZone(here.zone, here.h12).catch(() => undefined);
          setPlan(await api.plan(view, anchor));
        }
      }
    } catch (e) {
      setError(toFriendly(e));
    }
  }, [view, anchor, phone]);
  const loadReady = useCallback(() => {
    if (phone) return;
    api.planReady(tray).then(
      (r) => {
        setReady(r.clips);
        setNext(r.next_id != null ? { id: r.next_id, why: r.next_why, trying: r.next_kind === "trying" } : null);
      },
      () => setReady([]),
    );
  }, [tray, phone]);
  useEffect(() => void load(), [load]);
  useEffect(loadReady, [loadReady]);
  useEffect(() => localStorage.setItem("clipmaker.planView", view), [view]);
  useEffect(() => localStorage.setItem("clipmaker.planTray", tray), [tray]);
  // Statuses change on their own (asked, sent, posted): look again every 20 seconds, and on coming back.
  useEffect(() => {
    const t = window.setInterval(() => document.visibilityState === "visible" && void load(), 20_000);
    const back = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", back);
    return () => {
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", back);
    };
  }, [load]);

  const changed = () => {
    void load();
    loadReady();
    window.dispatchEvent(new Event("clipmaker:plan-changed"));
  };
  const drop = async (d: Dragged, day: string, time?: string) => {
    try {
      const r = "post" in d ? await api.movePlanned(d.post, day, time) : await api.addToPlan(d.clip, d.platform, day, time);
      toast(r.note || `“${d.title}” is planned for ${r.post.planned_words}.`);
      changed();
    } catch (e) {
      toast(refusal(e));
    }
  };
  const act = async (what: string, call: () => Promise<{ note?: string }>) => {
    try {
      const r = await call();
      toast(r.note || what);
      changed();
    } catch (e) {
      toast(refusal(e));
    }
  };

  const range = (n: number) => {
    if (!plan) return;
    setAnchor(view === "month" ? addMonths(plan.month_start ?? plan.start, n) : addDays(plan.start, 7 * n));
  };
  const onDrag = {
    start: () => setDragging(true),
    end: () => {
      setDragging(false);
      document.querySelectorAll<HTMLElement>("[data-over]").forEach((el) => delete el.dataset.over);
    },
  };

  if (error && !plan)
    return (
      <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
        <h1 className="font-display mb-6 text-2xl font-semibold sm:text-3xl">Plan</h1>
        <ErrorPanel error={error} onAction={() => void load()} />
      </div>
    );

  const suggestions = phone || !plan ? [] : plan.suggestions.filter((s) => s.platform === tray);
  const rules = plan?.platforms.find((p) => p.platform === tray);
  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="mr-auto">
          <h1 className="font-display text-2xl font-semibold sm:text-3xl">Plan</h1>
          {plan && (
            <p className="mt-1 text-sm text-muted">
              Times are in {plan.zone.replace(/_/g, " ")}
              {plan.zone_source === "set" ? ", this computer's time zone" : ""}. Nothing goes out without your OK.
            </p>
          )}
        </div>
        {!phone && (
          <div className="flex flex-wrap gap-2">
            <Button icon={Settings2} onClick={() => setRulesOpen(true)}>Rules</Button>
            <Button icon={PackageOpen} disabled={!plan} onClick={() => setExportOpen(true)}>Export all planned</Button>
          </div>
        )}
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-3">
        <Segmented label="Show" hideLabel value={view} onChange={(v) => setView(v)} options={[{ value: "week", label: "Week" }, { value: "month", label: "Month" }]} />
        <div className="flex items-center gap-1">
          <IconButton label={view === "month" ? "Previous month" : "Previous week"} icon={ChevronLeft} onClick={() => range(-1)} disabled={!plan} />
          <Button size="sm" variant="quiet" onClick={() => setAnchor(undefined)}>Today</Button>
          <IconButton label={view === "month" ? "Next month" : "Next week"} icon={ChevronRight} onClick={() => range(1)} disabled={!plan} />
        </div>
        <h2 className="text-lg font-semibold" aria-live="polite">{plan?.title ?? ""}</h2>
      </div>

      <div className="mt-5 space-y-5">
        {!phone && (
          <ReadyTray
            tray={tray}
            onTray={setTray}
            clips={ready}
            next={next}
            why={suggestionWhy(plan?.suggestions.filter((x) => x.platform === tray) ?? [])}
            rules={rules ? `${rules.posts_per_day} a day, at least ${gapWords(rules.gap_minutes)} apart${rules.quiet_start ? `, quiet ${clockWords(rules.quiet_start, plan!.clock_12h)} to ${clockWords(rules.quiet_end!, plan!.clock_12h)}` : ""}` : ""}
            onPlan={setPlanning}
            onDrag={onDrag}
          />
        )}
        <div className="min-w-0">
          {!plan ? (
            <Skeleton className="h-96 w-full" />
          ) : (
            <>
              {!plan.anything_planned && plan.cards.length === 0 && (
                <div className="mb-4">
                  <EmptyState title="Nothing planned.">
                    {phone ? "Plan clips in ClipMaker on your computer; you can approve them here." : "Drag a clip from Ready onto a day, or use its Plan button."}
                  </EmptyState>
                </div>
              )}
              {view === "week" ? (
                <WeekView plan={plan} suggestions={suggestions} tray={tray} daysOff={rules?.days_off ?? []} phone={phone} dragging={dragging}
                  onDrop={drop} onDrag={onDrag} onMove={setMoving} act={act} />
              ) : (
                <MonthView plan={plan} phone={phone} dragging={dragging} onDrop={drop} onDrag={onDrag}
                  onOpenWeek={(day) => { setView("week"); setAnchor(day); }} />
              )}
            </>
          )}
        </div>
      </div>

      {planning && (
        <PlanTimeDialog open onClose={() => setPlanning(null)} platform={tray} what={planning.title} clipId={planning.id}
          onDone={(r) => {
            setPlanning(null);
            toast(`“${planning.title}” is planned for ${r.post.planned_words}.`);
            changed();
          }} />
      )}
      {moving && (
        <PlanTimeDialog open onClose={() => setMoving(null)} platform={moving.post.platform} what={moving.title} postId={moving.post.id}
          day={moving.day} time={moving.time}
          onDone={(r) => {
            setMoving(null);
            toast(`Moved to ${r.post.planned_words}.`);
            changed();
          }} />
      )}
      {rulesOpen && <RulesDialog onClose={() => setRulesOpen(false)} onSaved={changed} initial={tray} />}
      {exportOpen && plan && <ExportPlannedDialog plan={plan} onClose={() => setExportOpen(false)} />}
    </div>
  );
}

// --- the Ready tray ----------------------------------------------------------------------------------------------

/** What the dashed times are, for the tray's note: the reason for the best learned time (or the common times), and
 * what "trying new" means when some are. */
function suggestionWhy(list: PlanSuggestion[]): string | undefined {
  if (!list.length) return undefined;
  const best = list.find((x) => x.kind === "best") ?? list.find((x) => x.kind === "common") ?? list[0];
  const trying = list.some((x) => x.kind === "trying");
  const lead = best.kind === "trying" ? "" : best.why;
  return [lead, trying ? "Times marked “trying new” test something other than your best so far, so ClipMaker keeps learning." : ""]
    .filter(Boolean)
    .join(" ");
}

function ReadyTray({ tray, onTray, clips, next, why, rules, onPlan, onDrag }: {
  tray: PlatformId; onTray: (p: PlatformId) => void; clips: ReadyClip[] | null; why?: string; rules: string;
  next: { id: number; why: string; trying: boolean } | null;
  onPlan: (c: ReadyClip) => void; onDrag: { start: () => void; end: () => void };
}) {
  return (
    <section aria-labelledby="ready-title" className="rounded-lg bg-panel p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h2 id="ready-title" className="text-lg font-semibold">Ready</h2>
        <div className="w-44">
          <Field label="Clips for" hideLabel>
            {(p) => (
              <Select {...p} value={tray} onChange={(e) => onTray(e.target.value as PlatformId)}>
                {PLAN_PLATFORMS.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </Select>
            )}
          </Field>
        </div>
        {rules && <p className="text-sm text-muted">Rules: {rules}.</p>}
      </div>
      {clips === null ? (
        <div className="mt-3"><Spinner label="Loading the clips" /></div>
      ) : clips.length === 0 ? (
        <p className="mt-3 text-sm text-muted">No finished clips left to plan for {PLATFORM[tray].name}. <Link className="underline underline-offset-2" href="/">Make some clips</Link>.</p>
      ) : (
        <>
          <p className="mt-2 text-sm text-muted">Drag a clip onto a day or a suggested time, or use its Plan button.</p>
          <ul aria-label={`Clips ready for ${PLATFORM[tray].name}`} className="mt-3 flex gap-2 overflow-x-auto pb-2">
            {clips.map((c) => (
              <li
                key={c.id}
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData(DRAG_TYPE, JSON.stringify({ clip: c.id, platform: tray, title: c.title } satisfies Dragged));
                  e.dataTransfer.setData("text/plain", c.title);
                  e.dataTransfer.effectAllowed = "copy";
                  onDrag.start();
                }}
                onDragEnd={onDrag.end}
                className={`flex w-64 shrink-0 cursor-grab items-center gap-2.5 rounded-md border-l-4 bg-raised p-2 active:cursor-grabbing ${PLATFORM[tray].stripe}`}
              >
                <Thumb src={c.poster_url} alt="" className="h-14 w-8 shrink-0 rounded-sm object-cover" />
                <div className="min-w-0 flex-1">
                  {next?.id === c.id && (
                    <p className="text-xs font-semibold text-amber-text">{next.trying ? "Suggested next (trying new)" : "Suggested next"}</p>
                  )}
                  <p className="line-clamp-2 text-sm font-semibold">{c.title}</p>
                  <p className="truncate text-xs text-muted">{c.project_title}</p>
                  {c.rights !== "mine" && c.rights !== "licensed" && (
                    <p className="text-xs text-amber-text">Say who owns the video before approving.</p>
                  )}
                </div>
                <Button size="sm" variant="quiet" aria-label={`Plan “${c.title}”`} onClick={() => onPlan(c)}>Plan…</Button>
              </li>
            ))}
          </ul>
          {next && clips.some((c) => c.id === next.id) && (
            <p className="mt-1 text-xs text-muted">
              <span className="font-semibold text-paper">Suggested next:</span> {next.why}
            </p>
          )}
          {why && <p className="mt-1 text-xs text-muted">Dashed times are suggestions. {why}</p>}
        </>
      )}
    </section>
  );
}

// --- the week ------------------------------------------------------------------------------------------------------

function dropZone(enabled: boolean, onDrop: (d: Dragged) => void) {
  if (!enabled) return {};
  return {
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(DRAG_TYPE)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = e.dataTransfer.effectAllowed === "move" ? "move" : "copy";
      (e.currentTarget as HTMLElement).dataset.over = "true";
    },
    onDragLeave: (e: DragEvent) => {
      if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node | null)) delete (e.currentTarget as HTMLElement).dataset.over;
    },
    onDrop: (e: DragEvent) => {
      delete (e.currentTarget as HTMLElement).dataset.over;
      const d = readDrag(e);
      if (!d) return;
      e.preventDefault();
      e.stopPropagation();
      onDrop(d);
    },
  };
}

type Act = (what: string, call: () => Promise<{ note?: string }>) => Promise<void>;

function WeekView({ plan, suggestions, tray, daysOff, phone, dragging, onDrop, onDrag, onMove, act }: {
  plan: PlanOut; suggestions: PlanSuggestion[]; tray: PlatformId; daysOff: number[]; phone: boolean; dragging: boolean;
  onDrop: (d: Dragged, day: string, time?: string) => void; onDrag: { start: () => void; end: () => void }; onMove: (c: PlanCard) => void; act: Act;
}) {
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-7 md:gap-2">
      {plan.days.map((d) => {
        const cards = plan.cards.filter((c) => c.day === d.date);
        const slots = d.past ? [] : suggestions.filter((s) => s.day === d.date);
        const items: ({ kind: "card"; time: string; card: PlanCard } | { kind: "slot"; time: string; slot: PlanSuggestion })[] = [
          ...cards.map((card) => ({ kind: "card" as const, time: card.time, card })),
          ...slots.map((slot) => ({ kind: "slot" as const, time: slot.time, slot })),
        ].sort((a, b) => a.time.localeCompare(b.time));
        const off = daysOff.includes(d.weekday);
        return (
          <section
            key={d.date}
            aria-label={`${DAY_NAMES[d.weekday]} ${d.label.slice(4)}${d.today ? " (today)" : ""}`}
            data-day={d.date}
            {...dropZone(!phone && !d.past, (x) => onDrop(x, d.date))}
            className={`rounded-lg border p-2 transition-colors data-[over=true]:border-amber data-[over=true]:bg-amber/10 md:min-h-[22rem] ${d.past && items.length === 0 ? "" : "min-h-24"} ${
              d.today ? "border-amber/60 bg-panel" : d.past ? "border-line bg-transparent" : "border-line bg-panel"
            } ${dragging && !d.past ? "border-dashed" : ""}`}
          >
            <h3 className="mb-2 flex items-baseline gap-1.5 text-sm font-semibold">
              <span>{WEEKDAYS[d.weekday]}</span>
              <span className={d.today ? "text-amber-text" : "text-muted"}>{d.label.slice(4)}</span>
              {d.today && <span className="sr-only">(today)</span>}
            </h3>
            {off && !phone && <p className="mb-2 text-xs text-muted">Day off for {PLATFORM[tray].name}</p>}
            <ol className="space-y-2">
              {items.map((it) =>
                it.kind === "card" ? (
                  <li key={`c${it.card.post.id}`}>
                    <Card card={it.card} phone={phone} onDrag={onDrag} onMove={onMove} act={act} />
                  </li>
                ) : (
                  <li key={`s${it.slot.platform}${it.slot.time}`}>
                    <div
                      {...dropZone(true, (x) => onDrop(x, d.date, it.slot.time))}
                      title={it.slot.why}
                      data-slot={`${d.date} ${it.slot.time}`}
                      className="rounded-md border border-dashed border-control-edge px-2 py-1.5 text-xs text-muted transition-colors data-[over=true]:border-amber data-[over=true]:bg-amber/10"
                    >
                      <span className="font-semibold text-paper">{it.slot.time_words}</span> ·{" "}
                      {it.slot.kind === "best" ? "your best time" : it.slot.kind === "trying" ? "trying new" : "suggested"}
                    </div>
                  </li>
                ),
              )}
            </ol>
          </section>
        );
      })}
    </div>
  );
}

function Card({ card, phone, onDrag, onMove, act, compact = false }: {
  card: PlanCard; phone: boolean; onDrag: { start: () => void; end: () => void }; onMove?: (c: PlanCard) => void; act?: Act;
  compact?: boolean;
}) {
  const p = card.post;
  const s = STATUS[card.status];
  const meta = PLATFORM[p.platform];
  const href = phone ? (p.state === "planned" ? `/approve/${p.id}` : null) : p.clip_id ? `/clip/${p.clip_id}/post/${p.platform}` : null;
  const items: MenuItem[] = [];
  if (act && card.can_approve) items.push({ label: "Approve", icon: ThumbsUp, onSelect: () => void act("Approved.", () => api.approvePost(p.id)) });
  if (!phone && onMove && card.can_move) items.push({ label: "Move…", icon: CalendarPlus, onSelect: () => onMove(card) });
  if (href) items.push({ label: phone ? "Open" : "Open the Post panel", onSelect: () => navigate(href) });
  if (act && card.can_skip) items.push({ label: "Skip", icon: SkipForward, onSelect: () => void act("Skipped. It won't go out.", () => api.skipPost(p.id)) });
  if (!phone && act && card.can_unplan) items.push({ label: "Remove from the plan", danger: true, onSelect: () => void act("Removed from the plan.", () => api.unplan(p.id)) });
  return (
    <div
      draggable={!phone && card.can_move}
      onDragStart={(e) => {
        e.dataTransfer.setData(DRAG_TYPE, JSON.stringify({ post: p.id, title: card.title } satisfies Dragged));
        e.dataTransfer.setData("text/plain", card.title);
        e.dataTransfer.effectAllowed = "move";
        onDrag.start();
      }}
      onDragEnd={onDrag.end}
      data-post={p.id}
      className={`relative rounded-md border-l-4 bg-raised ${meta.stripe} ${compact ? "px-1.5 py-1" : "p-2"} ${card.can_move && !phone ? "cursor-grab active:cursor-grabbing" : ""} ${
        card.status === "skipped" ? "opacity-60" : ""
      }`}
    >
      {href ? (
        <Link href={href} className={`block rounded-sm ${compact ? "" : "pr-7"}`}>
          <CardBody card={card} compact={compact} />
        </Link>
      ) : (
        <div className={compact ? "" : "pr-7"}>
          <CardBody card={card} compact={compact} />
        </div>
      )}
      {!compact && items.length > 0 && (
        <div className="absolute right-0.5 top-0.5">
          <Menu align="end" items={items} trigger={(t) => <IconButton {...t} size="sm" label={`More for “${card.title}”`} icon={MoreHorizontal} />} />
        </div>
      )}
      {!compact && (
        <>
          <p className={`mt-1 flex items-start gap-1 text-xs ${card.status === "failed" ? "text-danger" : "text-muted"}`}>
            <s.icon aria-hidden size={14} className={`mt-px shrink-0 ${s.tone}`} />
            <span>{card.status_words}</span>
          </p>
          {card.status === "failed" && p.message && <p className="mt-1 line-clamp-3 text-xs text-muted">{p.message}</p>}
          {p.plan_note && card.status !== "failed" && <p className="mt-1 line-clamp-3 text-xs text-muted">{p.plan_note}</p>}
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {act && card.can_approve && card.status === "needs_ok" && (
              <Button size="sm" variant="primary" icon={ThumbsUp} aria-label={`Approve “${card.title}”`} onClick={() => void act("Approved.", () => api.approvePost(p.id))}>
                Approve
              </Button>
            )}
            {card.can_retry && !phone && p.clip_id && (
              <LinkButton size="sm" variant="secondary" href={`/clip/${p.clip_id}/post/${p.platform}`} aria-label={`Retry “${card.title}” in the Post panel`}>
                Retry…
              </LinkButton>
            )}
            {p.remote_url && (
              <a href={p.remote_url} target="_blank" rel="noopener noreferrer" aria-label={`Open “${card.title}” on ${meta.name}`}
                className="inline-flex items-center gap-1 rounded-sm text-xs font-semibold text-paper underline underline-offset-2 hover:text-amber-text">
                <ExternalLink className="size-3.5" aria-hidden="true" /> Open
              </a>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function CardBody({ card, compact }: { card: PlanCard; compact: boolean }) {
  const meta = PLATFORM[card.post.platform];
  if (compact)
    return (
      <span className="flex items-center gap-1 text-xs">
        <PlatformDot id={card.post.platform} />
        <span className="max-sm:sr-only shrink-0 font-semibold">{card.time_words}</span>
        <span className="max-sm:sr-only truncate text-muted">{card.title}</span>
      </span>
    );
  return (
    <>
      <span className="flex min-w-0 items-center gap-1.5 text-xs text-muted">
        <PlatformDot id={card.post.platform} />
        <span className="shrink-0 font-semibold text-paper">{card.time_words}</span>
        <span className="truncate">{meta.name}</span>
      </span>
      <span className="mt-0.5 line-clamp-3 text-sm font-semibold">{card.title}</span>
    </>
  );
}

// --- the month -----------------------------------------------------------------------------------------------------

function MonthView({ plan, phone, dragging, onDrop, onDrag, onOpenWeek }: {
  plan: PlanOut; phone: boolean; dragging: boolean; onDrop: (d: Dragged, day: string) => void; onDrag: { start: () => void; end: () => void };
  onOpenWeek: (day: string) => void;
}) {
  return (
    <div>
      <div aria-hidden className="grid grid-cols-7 gap-1 pb-1 text-center text-xs font-semibold text-muted">
        {WEEKDAYS.map((w) => <span key={w}>{w}</span>)}
      </div>
      <div className="grid grid-cols-7 gap-1">
        {plan.days.map((d: PlanDay) => {
          const cards = plan.cards.filter((c) => c.day === d.date);
          const shown = cards.slice(0, 3);
          return (
            <section
              key={d.date}
              aria-label={`${DAY_NAMES[d.weekday]} ${d.label.slice(4)}${d.today ? " (today)" : ""}: ${cards.length} post${cards.length === 1 ? "" : "s"}`}
              data-day={d.date}
              {...dropZone(!phone && !d.past, (x) => onDrop(x, d.date))}
              className={`min-h-20 rounded-md border p-1 transition-colors data-[over=true]:border-amber data-[over=true]:bg-amber/10 sm:min-h-28 ${
                d.today ? "border-amber/60" : "border-line"
              } ${d.in_month ? "bg-panel" : "bg-transparent"} ${dragging && !d.past ? "border-dashed" : ""}`}
            >
              <button type="button" onClick={() => onOpenWeek(d.date)} className={`rounded-sm px-1 text-xs font-semibold ${d.today ? "text-amber-text" : "text-muted"} hover:text-paper`}
                aria-label={`Show the week of ${d.label}`}>
                {Number(d.date.slice(8))}
              </button>
              <ul className="mt-0.5 space-y-0.5">
                {shown.map((c) => (
                  <li key={c.post.id}>
                    <Card card={c} phone={phone} onDrag={onDrag} compact />
                  </li>
                ))}
              </ul>
              {cards.length > shown.length && (
                <button type="button" className="mt-0.5 px-1 text-xs text-muted underline underline-offset-2 hover:text-paper" onClick={() => onOpenWeek(d.date)}>
                  {cards.length - shown.length} more
                </button>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}

// --- rules ---------------------------------------------------------------------------------------------------------

function RulesDialog({ onClose, onSaved, initial }: { onClose: () => void; onSaved: () => void; initial: PlatformId }) {
  const [data, setData] = useState<PlanRulesOut | null>(null);
  const [pid, setPid] = useState<PlatformId>(initial);
  const [draft, setDraft] = useState<PlanRules | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.planRules().then(setData, (e) => setError(refusal(e)));
  }, []);
  useEffect(() => {
    if (data) setDraft(data.platforms.find((p) => p.platform === pid) ?? null);
    setError(null);
  }, [data, pid]);
  const h12 = data?.clock_12h ?? true;
  const quietOn = !!draft?.quiet_start;
  const save = async () => {
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      const out = await api.savePlanRules(pid, {
        posts_per_day: draft.posts_per_day, gap_minutes: draft.gap_minutes, quiet_start: draft.quiet_start ?? null, quiet_end: draft.quiet_end ?? null,
        days_off: draft.days_off,
      });
      setData(out);
      toast(`Saved the rules for ${PLATFORM[pid].name}.`);
      onSaved();
    } catch (e) {
      setError(refusal(e));
    } finally {
      setBusy(false);
    }
  };
  const clock = async (v: "12" | "24") => {
    if (!data) return;
    try {
      setData(await api.setPlanZone(localClock().zone, v === "12"));
      onSaved();
    } catch (e) {
      setError(refusal(e));
    }
  };
  return (
    <Dialog open wide title="Rules for the plan" onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Close</Button>
          <Button variant="primary" busy={busy} disabled={!draft} onClick={() => void save()}>Save for {PLATFORM[pid].name}</Button>
        </>
      }>
      {!data || !draft ? (
        error ? <p role="alert" className="text-danger">{error}</p> : <Spinner label="Loading the rules" />
      ) : (
        <div className="space-y-5 text-paper">
          <Segmented label="Platform" value={pid} onChange={setPid} options={PLAN_PLATFORMS.map((p) => ({ value: p.id, label: p.name }))} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Posts a day" hint={draft.platform_limit ? `${PLATFORM[pid].name} allows ${draft.platform_limit}; ClipMaker stays below that.` : `At most ${draft.max_per_day}.`}>
              {(p) => (
                <Select {...p} value={draft.posts_per_day} onChange={(e) => setDraft({ ...draft, posts_per_day: Number(e.target.value) })}>
                  {Array.from({ length: draft.max_per_day }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                </Select>
              )}
            </Field>
            <Field label="At least this long between posts">
              {(p) => (
                <Select {...p} value={draft.gap_minutes} onChange={(e) => setDraft({ ...draft, gap_minutes: Number(e.target.value) })}>
                  {draft.gaps.map((g) => <option key={g} value={g}>{gapWords(g)}</option>)}
                </Select>
              )}
            </Field>
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold">Quiet hours</legend>
            <div className="flex flex-wrap items-center gap-3">
              <Switch label="Quiet hours" checked={quietOn} onChange={(on) => setDraft({ ...draft, quiet_start: on ? "23:00" : null, quiet_end: on ? "08:00" : null })} />
              <span className="text-sm text-muted">{quietOn ? "Nothing goes out between" : "Posts can go out at any hour."}</span>
              {quietOn && (
                <>
                  <div className="w-36"><Input aria-label="Quiet from" type="time" value={draft.quiet_start ?? ""} onChange={(e) => setDraft({ ...draft, quiet_start: e.target.value })} /></div>
                  <span className="text-sm text-muted">and</span>
                  <div className="w-36"><Input aria-label="Quiet until" type="time" value={draft.quiet_end ?? ""} onChange={(e) => setDraft({ ...draft, quiet_end: e.target.value })} /></div>
                </>
              )}
            </div>
          </fieldset>
          <fieldset>
            <legend className="text-sm font-semibold">Days off</legend>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {WEEKDAYS.map((w, i) => {
                const on = draft.days_off.includes(i);
                return (
                  <button key={w} type="button" aria-pressed={on} aria-label={`${DAY_NAMES[i]} off`}
                    disabled={!on && draft.days_off.length >= 6}
                    onClick={() => setDraft({ ...draft, days_off: on ? draft.days_off.filter((x) => x !== i) : [...draft.days_off, i].sort() })}
                    className={`h-9 min-w-12 rounded-md border px-2 text-sm font-semibold disabled:opacity-45 ${on ? "border-amber bg-amber/15 text-paper" : "border-line text-muted hover:text-paper"}`}>
                    {w}
                  </button>
                );
              })}
            </div>
          </fieldset>
          <div className="space-y-1 text-sm">
            <p className="font-semibold">Suggested times</p>
            <p className="text-muted">{draft.times.map((t) => clockWords(t, h12)).join(" and ")}. {draft.times_why}</p>
          </div>
          <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4 text-sm">
            <span className="text-muted">Times are in {data.zone.replace(/_/g, " ")}.</span>
            <Segmented size="sm" label="Clock" value={h12 ? "12" : "24"} onChange={(v) => void clock(v)} options={[{ value: "12", label: "12-hour" }, { value: "24", label: "24-hour" }]} />
          </div>
          {error && <p role="alert" className="text-sm font-semibold text-danger">{error}</p>}
        </div>
      )}
    </Dialog>
  );
}

// --- Export all planned ----------------------------------------------------------------------------------------------

function ExportPlannedDialog({ plan, onClose }: { plan: PlanOut; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<ExportPlannedOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const titles = useMemo(() => Object.fromEntries(plan.cards.map((c) => [c.post.id, `${PLATFORM[c.post.platform].name}, ${c.day.slice(5)} ${c.time_words}: ${c.title}`])), [plan]);
  const planned = plan.cards.filter((c) => c.post.state === "planned").length;
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setOut(await api.exportPlanned(plan.start, plan.days.length));
    } catch (e) {
      setError(refusal(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open wide title={`Export all planned: ${plan.title}`} onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Close</Button>
          {!out && <Button variant="primary" icon={PackageOpen} busy={busy} disabled={planned === 0} onClick={() => void run()}>Export {planned} pack{planned === 1 ? "" : "s"}</Button>}
        </>
      }>
      {!out ? (
        <p>
          {planned === 0
            ? "Nothing is planned in these days."
            : "A pack for each planned post: the video, cover, caption and captions file in one folder, to upload yourself if you'd rather."}
        </p>
      ) : (
        <div className="space-y-3">
          {out.made.length > 0 && (
            <ul className="space-y-2">
              {out.made.map((m) => (
                <li key={m.post_id} className="flex flex-wrap items-center gap-2 text-sm">
                  <Check aria-hidden size={16} className="text-ok" />
                  <span className="min-w-0 flex-1 text-paper">{titles[m.post_id] ?? `Post ${m.post_id}`}</span>
                  <AnchorButton size="sm" href={m.zip_url} download>Download .zip</AnchorButton>
                </li>
              ))}
            </ul>
          )}
          {out.waiting.length > 0 && (
            <ul className="space-y-1 text-sm">
              {out.waiting.map((w) => (
                <li key={w.post_id}><span className="text-paper">{titles[w.post_id] ?? `Post ${w.post_id}`}:</span> {w.why}</li>
              ))}
            </ul>
          )}
          {out.made.length > 0 && <p className="text-sm">The folders are in ClipMaker's data folder, next to each video's clips.</p>}
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm font-semibold text-danger">{error}</p>}
    </Dialog>
  );
}
