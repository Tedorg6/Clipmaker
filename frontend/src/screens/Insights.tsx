// Insights (brief section 11): how the posts are doing, compared fairly (views at an age against your own median at
// that age), what seems to work with how sure it is, and the best times per platform. Every number comes from the
// platforms' own analytics; where there isn't enough yet, the screen says so instead of guessing.
import { useCallback, useEffect, useRef, useState } from "react";
import { ExternalLink, Link2, RefreshCw } from "lucide-react";
import {
  api,
  toFriendly,
  type BestTimes,
  type FriendlyError,
  type InsightPost,
  type InsightsFindings,
  type InsightsSummary,
  type PlatformId,
} from "../api/client";
import { Link } from "../router";
import { onPhone } from "../phone/mode";
import { LearningPanel } from "../components/LearningPanel";
import { AnchorButton, Button, Dialog, EmptyState, ErrorPanel, Field, Input, LinkButton, Notice, Segmented, Skeleton, Thumb, toast } from "../ui";
import { PlatformDot, localClock } from "../components/PlanParts";
import { BestTimesGrid, BestTimesLegend, FindingChart, count, signed } from "../components/InsightsCharts";

type Data = { summary: InsightsSummary; posts: InsightPost[]; findings: InsightsFindings; times: BestTimes };

export default function InsightsScreen() {
  const phone = onPhone();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [period, setPeriod] = useState<"week" | "month">("week");
  const [checking, setChecking] = useState(false);
  const [linking, setLinking] = useState<InsightPost | null>(null);
  const [version, setVersion] = useState(0);

  const zoneChecked = useRef(false);

  const load = useCallback(async () => {
    try {
      // Times of day are shown in this computer's time zone, as on the plan: tell ClipMaker which one it is (once).
      if (!phone && !zoneChecked.current) {
        zoneChecked.current = true;
        const s = await api.insightsSummary();
        const here = localClock();
        if (s.zone !== here.zone || s.zone_source !== "set" || s.clock_12h !== here.h12) await api.setPlanZone(here.zone, here.h12).catch(() => undefined);
      }
      const [summary, posts, findings, times] = await Promise.all([api.insightsSummary(), api.insightsPosts(), api.insightsFindings(), api.bestTimes()]);
      setVersion((v) => v + 1);
      setData({ summary, posts, findings, times });
      setError(null);
    } catch (e) {
      setError(toFriendly(e));
    }
  }, [phone]);
  useEffect(() => {
    void load();
    // New numbers arrive by themselves (about 1 hour, 1 day, 2 days and a week after each post).
    const t = window.setInterval(() => void load(), 60_000);
    return () => window.clearInterval(t);
  }, [load]);

  const checkNow = async () => {
    setChecking(true);
    try {
      const r = await api.refreshInsights();
      toast(r.message);
      await load();
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setChecking(false);
    }
  };

  const heading = <h1 className="font-display text-2xl font-semibold sm:text-3xl">Insights</h1>;

  if (error && !data)
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <div className="mb-6">{heading}</div>
        <ErrorPanel error={error} onAction={() => void load()} />
      </div>
    );
  if (!data)
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6" aria-busy="true">
        <div className="mb-6">{heading}</div>
        <p className="sr-only">Loading Insights…</p>
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </div>
    );

  const { summary, posts, findings, times } = data;
  const top = period === "week" ? summary.top_week : summary.top_month;

  if (!summary.anything_posted)
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <div className="mb-6">{heading}</div>
        <EmptyState
          title="Stats appear about an hour after your first post."
          action={!phone ? <LinkButton href="/plan">Plan a post</LinkButton> : undefined}
        >
          ClipMaker then reads each post's numbers from the platform's own statistics, after about 1 hour, 1 day, 2 days
          and a week, then weekly for a month, and compares each post with your usual at the same age.
        </EmptyState>
      </div>
    );

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-6 flex flex-wrap items-end gap-x-4 gap-y-2">
        <div className="mr-auto">
          {heading}
          <p className="mt-1 text-sm text-muted">
            {summary.with_stats} of {summary.tracked} post{summary.tracked === 1 ? "" : "s"} with numbers
            {summary.next_read_words ? ` · ${summary.next_read_words}` : ""}
          </p>
        </div>
        {!phone && (
          <Button variant="secondary" icon={RefreshCw} busy={checking} disabled={summary.refresh_in > 0} onClick={() => void checkNow()}>
            {summary.refresh_in > 0 ? `Check again in ${Math.max(1, Math.round(summary.refresh_in / 60))} min` : "Check now"}
          </Button>
        )}
      </div>

      {summary.problems.length > 0 && (
        <div className="mb-6 flex flex-col gap-2">
          {summary.problems.map((p) => (
            <Notice key={p.platform}>
              <span className="font-semibold">{p.name}: </span>
              {p.words}{" "}
              {!phone && (
                <Link href="/accounts" className="underline underline-offset-2">
                  Open Accounts
                </Link>
              )}
            </Notice>
          ))}
        </div>
      )}
      {summary.message && (
        <div className="mb-6">
          <Notice>{summary.message}</Notice>
        </div>
      )}

      <section aria-labelledby="top-title" className="mb-10">
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <h2 id="top-title" className="font-display mr-auto text-lg font-semibold">
            Top posts
          </h2>
          <Segmented
            label="Top posts from"
            hideLabel
            size="sm"
            value={period}
            onChange={setPeriod}
            options={[
              { value: "week", label: "This week" },
              { value: "month", label: "This month" },
            ]}
          />
        </div>
        {top.length === 0 ? (
          <p className="rounded-lg border border-dashed border-line px-5 py-6 text-base text-muted">
            {period === "week" ? "No post from the last 7 days has numbers yet." : "No post from the last 30 days has numbers yet."}
          </p>
        ) : (
          <ol className="grid gap-3 lg:grid-cols-2">
            {top.map((p, i) => (
              <PostCard key={p.post_id} post={p} rank={i + 1} onLink={phone ? undefined : setLinking} />
            ))}
          </ol>
        )}
      </section>

      <LearningPanel version={version} phone={phone} />

      <section aria-labelledby="working-title" className="mb-10">
        <h2 id="working-title" className="font-display mb-1 text-lg font-semibold">
          What's working
        </h2>
        <p className="mb-4 max-w-prose text-sm text-muted">{findings.message}</p>
        {findings.findings.length > 0 && (
          <div className="grid gap-4 lg:grid-cols-2">
            {findings.findings.map((f) => (
              <div key={f.id} className="rounded-lg bg-panel p-5">
                <h3 className="font-semibold text-paper">{f.title}</h3>
                <p className="mt-0.5 mb-3 text-sm text-muted">{f.summary}</p>
                <FindingChart finding={f} />
              </div>
            ))}
          </div>
        )}
      </section>

      <section aria-labelledby="times-title" className="mb-10">
        <h2 id="times-title" className="font-display mb-1 text-lg font-semibold">
          Best times
        </h2>
        <p className="mb-4 max-w-prose text-sm text-muted">
          {times.message ||
            `Each square is a day and 4 hours of it (${times.zone.replace(/_/g, " ")} time), coloured by how the posts that went out then did against your usual.`}
        </p>
        {times.platforms.length > 0 && (
          <>
            <div className="mb-4">
              <BestTimesLegend />
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              {times.platforms.map((t) => (
                <div key={t.platform} className="rounded-lg bg-panel p-5">
                  <BestTimesGrid data={t} days={times.days} blocks={times.blocks} />
                </div>
              ))}
            </div>
          </>
        )}
      </section>

      <section aria-labelledby="all-title">
        <h2 id="all-title" className="font-display mb-3 text-lg font-semibold">
          Every post
        </h2>
        <AllPosts posts={posts} onLink={phone ? undefined : setLinking} />
      </section>

      {linking && (
        <LinkDialog
          post={linking}
          onClose={() => setLinking(null)}
          onSaved={() => {
            setLinking(null);
            void load();
          }}
        />
      )}
    </div>
  );
}

function Metric({ label, value, change }: { label: string; value: string; change?: number | null }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="text-base font-semibold text-paper">
        {value}
        {change != null && change !== 0 && <span className="ml-1 text-xs font-normal text-muted">{signed(change)}</span>}
      </dd>
    </div>
  );
}

function metrics(p: InsightPost): { label: string; value: string; change?: number | null }[] {
  const out: { label: string; value: string; change?: number | null }[] = [];
  const c = p.change;
  if (p.views != null) out.push({ label: "Views", value: count(p.views), change: c?.views });
  if (p.engaged_views != null) out.push({ label: "Engaged views", value: count(p.engaged_views) });
  if (p.reach != null) out.push({ label: "Reached", value: count(p.reach) });
  if (p.avg_view_pct != null) out.push({ label: "Watched, on average", value: `${Math.round(p.avg_view_pct)}%` });
  else if (p.avg_watch_s != null) out.push({ label: "Watched, on average", value: `${p.avg_watch_s.toFixed(1)} s` });
  if (p.skip_rate != null) out.push({ label: "Swiped past (estimate)", value: `${Math.round(p.skip_rate)}%` });
  if (p.likes != null) out.push({ label: "Likes", value: count(p.likes), change: c?.likes });
  if (p.comments != null) out.push({ label: "Comments", value: count(p.comments), change: c?.comments });
  if (p.shares != null) out.push({ label: "Shares", value: count(p.shares), change: c?.shares });
  if (p.saves != null) out.push({ label: "Saves", value: count(p.saves) });
  return out;
}

function PostCard({ post: p, rank, onLink }: { post: InsightPost; rank: number; onLink?: (p: InsightPost) => void }) {
  const clipHref = p.clip_id && !onPhone() ? `/clip/${p.clip_id}/post/${p.platform}` : null;
  return (
    <li className="flex gap-4 rounded-lg bg-panel p-4">
      <div className="relative shrink-0">
        <Thumb src={p.poster_url} alt="" className="h-28 w-[63px] rounded-md" />
        <span className="absolute -top-2 -left-2 flex h-6 min-w-6 items-center justify-center rounded-full bg-raised px-1.5 text-xs font-semibold text-paper">
          <span className="sr-only">Number </span>
          {rank}
        </span>
      </div>
      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 font-semibold text-paper">{p.title}</p>
        <p className="mt-0.5 text-sm text-muted">
          <span className="mr-1.5 inline-flex items-center gap-1.5 whitespace-nowrap">
            <PlatformDot id={p.platform as PlatformId} />
            {p.platform_name}
          </span>
          · {p.posted_words}
          {!p.public && " · not public"}
        </p>
        <p className="mt-1.5 text-sm text-paper">{p.score_words || (p.views != null ? "Not compared yet: too few posts at this age." : "")}</p>
        {p.problem && <p className="mt-1.5 text-sm text-danger">{p.problem}</p>}
        <dl className="mt-2 grid grid-cols-[repeat(auto-fill,minmax(6.5rem,1fr))] gap-x-4 gap-y-2">
          {metrics(p).map((m) => (
            <Metric key={m.label} {...m} />
          ))}
        </dl>
        {p.change?.since_words && <p className="mt-1 text-xs text-muted">Changes {p.change.since_words}.</p>}
        <div className="mt-3 flex flex-wrap gap-2">
          {p.remote_url && (
            <AnchorButton size="sm" variant="quiet" href={p.remote_url} target="_blank" rel="noopener noreferrer" icon={ExternalLink}>
              Open on {p.platform_name}
            </AnchorButton>
          )}
          {clipHref && (
            <LinkButton size="sm" variant="quiet" href={clipHref}>
              Post panel
            </LinkButton>
          )}
          {onLink && p.platform === "tiktok" && (
            <Button size="sm" variant="quiet" icon={Link2} onClick={() => onLink(p)}>
              {p.remote_url ? "Change the link" : "Add the link"}
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

/** Every tracked post: the table view of the numbers and scores above. */
function AllPosts({ posts, onLink }: { posts: InsightPost[]; onLink?: (p: InsightPost) => void }) {
  if (posts.length === 0) return <p className="text-base text-muted">No posts yet.</p>;
  return (
    <div className="overflow-x-auto rounded-lg bg-panel">
      <table className="w-full min-w-[44rem] text-sm">
        <caption className="sr-only">Every post with its latest numbers</caption>
        <thead>
          <tr className="text-left text-xs text-muted">
            <th scope="col" className="px-4 py-2.5 font-medium">
              Post
            </th>
            <th scope="col" className="px-2 py-2.5 font-medium">
              Posted
            </th>
            <th scope="col" className="px-2 py-2.5 text-right font-medium">
              Views
            </th>
            <th scope="col" className="px-2 py-2.5 font-medium">
              Against your usual
            </th>
            <th scope="col" className="px-2 py-2.5 text-right font-medium">
              Likes
            </th>
            <th scope="col" className="px-2 py-2.5 text-right font-medium">
              Comments
            </th>
            <th scope="col" className="px-2 py-2.5 text-right font-medium">
              Shares
            </th>
            <th scope="col" className="px-4 py-2.5 font-medium">
              Read
            </th>
          </tr>
        </thead>
        <tbody>
          {posts.map((p) => (
            <tr key={p.post_id} className="border-t border-line/60 align-top">
              <th scope="row" className="max-w-64 px-4 py-2.5 text-left font-normal">
                <span className="line-clamp-2 text-paper">{p.title}</span>
                <span className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
                  <PlatformDot id={p.platform as PlatformId} />
                  {p.platform_name}
                </span>
              </th>
              <td className="px-2 py-2.5 whitespace-nowrap text-muted">{p.posted_words}</td>
              <td className="px-2 py-2.5 text-right tabular-nums">{p.views != null ? count(p.views) : "—"}</td>
              <td className="px-2 py-2.5">{p.score_words || <span className="text-muted">{p.public ? "Not yet" : "Not public"}</span>}</td>
              <td className="px-2 py-2.5 text-right tabular-nums">{p.likes != null ? count(p.likes) : "—"}</td>
              <td className="px-2 py-2.5 text-right tabular-nums">{p.comments != null ? count(p.comments) : "—"}</td>
              <td className="px-2 py-2.5 text-right tabular-nums">{p.shares != null ? count(p.shares) : "—"}</td>
              <td className="px-4 py-2.5 text-xs text-muted">
                {p.problem ? (
                  <span className="text-danger">
                    {p.problem}
                    {onLink && p.platform === "tiktok" && (
                      <>
                        {" "}
                        <button type="button" className="underline underline-offset-2" onClick={() => onLink(p)}>
                          Add the link
                        </button>
                      </>
                    )}
                  </span>
                ) : (
                  <>
                    {p.read_words || "Not read yet"}
                    {p.next_read_words && <span className="block">{p.next_read_words}</span>}
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LinkDialog({ post, onClose, onSaved }: { post: InsightPost; onClose: () => void; onSaved: () => void }) {
  const [url, setUrl] = useState(post.remote_url ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true);
    try {
      await api.setPostLink(post.post_id, url.trim());
      toast("Saved. ClipMaker reads its numbers in a moment.");
      onSaved();
    } catch (e) {
      setError(toFriendly(e).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title="The link to this TikTok post"
      actions={
        <>
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => void save()} busy={busy} disabled={!url.trim().startsWith("https://")}>
            Save the link
          </Button>
        </>
      }
    >
      <p className="mb-4 text-base text-muted">
        In TikTok, open the post, choose Share, then Copy link, and paste it here. ClipMaker reads its numbers through your
        connected TikTok account (public videos only).
      </p>
      <Field label="Link" error={error ?? undefined}>
        {(p) => <Input {...p} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.tiktok.com/@you/video/…" inputMode="url" />}
      </Field>
    </Dialog>
  );
}
