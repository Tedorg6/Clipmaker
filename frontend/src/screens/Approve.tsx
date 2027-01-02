// Ask first (brief 10.1): what a notification about a planned post opens. Approve, Edit (the Post panel) or
// Skip. Without an answer the post waits; it never goes out on its own. Works from a paired phone too.
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ArrowLeft, Check, CircleAlert, Pencil, SkipForward, ThumbsUp } from "lucide-react";
import { api, ApiError, toFriendly, type ApprovalOut, type FriendlyError } from "../api/client";
import { onPhone } from "../phone/mode";
import { Button, EmptyState, ErrorPanel, LinkButton, Notice, Spinner, Thumb, toast } from "../ui";
import { PlatformDot, refusal } from "../components/PlanParts";

export default function ApproveScreen({ postId }: { postId: number }) {
  const [data, setData] = useState<ApprovalOut | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [gone, setGone] = useState(false);
  const [busy, setBusy] = useState<"approve" | "skip" | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const phone = onPhone();

  const load = useCallback(() => {
    api.approval(postId).then(
      (d) => {
        setData(d);
        setError(null);
      },
      (e) => (e instanceof ApiError && e.status === 404 ? setGone(true) : setError(toFriendly(e))),
    );
  }, [postId]);
  useEffect(load, [load]);
  // While the file is being made and checked, look again.
  const waitingForFile = !!data?.panel?.waiting;
  useEffect(() => {
    if (!waitingForFile) return;
    const t = window.setInterval(load, 1500);
    return () => window.clearInterval(t);
  }, [waitingForFile, load]);

  const answer = async (what: "approve" | "skip") => {
    setBusy(what);
    try {
      const r = what === "approve" ? await api.approvePost(postId) : await api.skipPost(postId);
      setSaid(r.note || (what === "approve" ? "Approved." : "Skipped. It won't go out."));
      window.dispatchEvent(new Event("clipmaker:plan-changed"));
      load();
    } catch (e) {
      toast(refusal(e));
      load();
    } finally {
      setBusy(null);
    }
  };

  const wrap = (body: ReactNode) => (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
      <LinkButton href="/plan" variant="quiet" size="sm" icon={ArrowLeft}>The plan</LinkButton>
      {body}
    </div>
  );
  if (gone)
    return wrap(
      <div className="mt-6">
        <EmptyState page title="This post isn't on the plan anymore." action={<LinkButton href="/plan">Go to the plan</LinkButton>}>
          It may have been removed, or its clip deleted.
        </EmptyState>
      </div>,
    );
  if (error) return wrap(<div className="mt-6"><ErrorPanel error={error} onAction={load} /></div>);
  if (!data) return wrap(<div className="mt-10"><Spinner label="Loading" /></div>);

  const p = data.post;
  const panel = data.panel;
  const problems = panel?.checks.filter((c) => c.state === "fail") ?? [];
  const waiting = p.state === "planned" && p.platform !== "tiktok";
  return wrap(
    <>
      <h1 className="font-display mt-3 text-2xl font-semibold sm:text-3xl">
        {waiting ? `Post to ${data.platform_name}?` : `“${data.clip_title}” on ${data.platform_name}`}
      </h1>
      <p className="mt-1 flex items-center gap-2 text-muted">
        <PlatformDot id={p.platform} />
        {p.planned_words ? `Planned for ${p.planned_words}` : ""}
      </p>

      <div className="mt-6 grid gap-6 sm:grid-cols-[10rem_minmax(0,1fr)]">
        <div>
          {panel?.file.url ? (
            <video src={panel.file.url} poster={panel.file.poster_url ?? undefined} controls playsInline preload="metadata" className="aspect-[9/16] w-40 rounded-md bg-black object-contain" aria-label={`The video for ${data.platform_name}`} />
          ) : (
            <Thumb src={panel?.file.poster_url} alt="" className="aspect-[9/16] w-40 rounded-md" />
          )}
        </div>
        <div className="min-w-0 space-y-4">
          <div>
            <p className="font-semibold">“{data.clip_title}”</p>
            {data.title && <p className="mt-1 text-sm"><span className="text-muted">Title: </span>{data.title}</p>}
            {data.caption && <p className="mt-1 line-clamp-6 whitespace-pre-line text-sm text-muted">{data.caption}</p>}
          </div>
          {p.at_its_time && <p className="text-sm">{p.at_its_time}</p>}
          {p.plan_note && <Notice>{p.plan_note}</Notice>}
          {said && <Notice tone="ok">{said}</Notice>}

          {waiting && !p.approved && (
            <>
              {problems.length > 0 && (
                <div role="alert" className="rounded-lg border border-danger/50 bg-panel p-4 text-sm">
                  <p className="flex items-center gap-2 font-semibold text-paper">
                    <CircleAlert aria-hidden size={16} className="text-danger" /> Sort these out first:
                  </p>
                  <ul className="mt-2 space-y-1">
                    {problems.map((c) => <li key={c.id}><span className="font-semibold text-paper">{c.label}.</span> <span className="text-muted">{c.detail}</span></li>)}
                  </ul>
                </div>
              )}
              {panel?.waiting && <p className="text-sm text-muted" aria-live="polite">Still making the file and checking it…</p>}
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" icon={ThumbsUp} busy={busy === "approve"} disabled={busy !== null || problems.length > 0} onClick={() => void answer("approve")}>
                  Approve
                </Button>
                {!phone && p.clip_id && (
                  <LinkButton variant="secondary" icon={Pencil} href={`/clip/${p.clip_id}/post/${p.platform}`}>Edit</LinkButton>
                )}
                <Button icon={SkipForward} busy={busy === "skip"} disabled={busy !== null} onClick={() => void answer("skip")}>Skip</Button>
              </div>
              <p className="text-sm text-muted">If you don't answer, it waits. It won't go out without your OK.</p>
            </>
          )}
          {waiting && p.approved && (
            <p className="flex items-center gap-2 text-sm font-semibold text-paper">
              <Check aria-hidden size={16} className="text-ok" /> Approved.
              <Button size="sm" variant="quiet" icon={SkipForward} busy={busy === "skip"} onClick={() => void answer("skip")}>Skip it after all</Button>
            </p>
          )}
          {!waiting && p.message && <p className="text-sm text-muted">{p.message}</p>}
        </div>
      </div>
    </>,
  );
}
