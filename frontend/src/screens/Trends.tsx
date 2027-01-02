// Trends (brief section 13): what is rising in the user's niche on YouTube this week, with the evidence (links and
// dates), matches in their own library with "Make clips from this", formats that are working, ideas to film next,
// and the optional weekly Trend briefing. Every number comes from the server, which reads only public titles,
// descriptions, durations and statistics; nothing here is estimated in the browser. Refresh shows its cost first.
import { useCallback, useEffect, useState } from "react";
import { ExternalLink, RefreshCw, Scissors, Sparkles } from "lucide-react";
import {
  api,
  toFriendly,
  type FriendlyError,
  type RefreshCost,
  type Trend,
  type TrendMatch,
  type Trends,
} from "../api/client";
import { Link, navigate } from "../router";
import { onPhone } from "../phone/mode";
import {
  Button,
  Dialog,
  EmptyState,
  ErrorPanel,
  LinkButton,
  Notice,
  Skeleton,
  toast,
} from "../ui";
import { FIT_LABEL, clockAt, fetchedWords } from "../components/trendsText";

export default function TrendsScreen() {
  const phone = onPhone();
  const [data, setData] = useState<Trends | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [cost, setCost] = useState<RefreshCost | null>(null);
  const [asking, setAsking] = useState<"refresh" | "briefing" | null>(null);
  const [starting, setStarting] = useState(false);
  const [making, setMaking] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.trends());
      setError(null);
    } catch (e) {
      setError(toFriendly(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  // While a refresh or a briefing runs, look again every two seconds; otherwise every minute (the daily refresh
  // happens by itself).
  const busy = !!data && (data.refreshing || data.briefing_running);
  useEffect(() => {
    const t = window.setInterval(() => void load(), busy ? 2000 : 60_000);
    return () => window.clearInterval(t);
  }, [load, busy]);

  const askRefresh = async () => {
    setAsking("refresh");
    setCost(null);
    try {
      setCost(await api.trendsRefreshCost());
    } catch (e) {
      setAsking(null);
      toast(toFriendly(e).message);
    }
  };
  const start = async (what: "refresh" | "briefing") => {
    setStarting(true);
    try {
      await (what === "refresh" ? api.refreshTrends() : api.trendBriefing());
      setAsking(null);
      await load();
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setStarting(false);
    }
  };
  const makeClip = async (t: Trend, m: TrendMatch) => {
    const key = `${m.project_id}:${m.start}`;
    setMaking(key);
    try {
      await api.makeMoment(m.project_id, m.start, t.term);
      toast(`Making a clip about “${t.term}” from “${m.project_title}”.`);
      navigate(`/project/${m.project_id}`);
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setMaking(null);
    }
  };

  const heading = (
    <h1 className="font-display text-2xl font-semibold sm:text-3xl">Trends</h1>
  );
  const page = (body: React.ReactNode) => (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">{body}</div>
  );

  if (error && !data)
    return page(
      <>
        <div className="mb-6">{heading}</div>
        <ErrorPanel error={error} onAction={() => void load()} />
      </>,
    );
  if (!data)
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6" aria-busy="true">
        <div className="mb-6">{heading}</div>
        <p className="sr-only">Loading Trends…</p>
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </div>
    );

  if (!data.profile_set)
    return page(
      <>
        <div className="mb-6">{heading}</div>
        <EmptyState
          title="Tell ClipMaker what your videos are about to see trends."
          action={
            !phone ? (
              <LinkButton href="/settings#niche">Set up your niche</LinkButton>
            ) : undefined
          }
        >
          Add a few keywords and the YouTube channels you'd like to keep an eye
          on. ClipMaker then looks at the titles and numbers of this week's
          videos in your niche (never the videos themselves) and shows what's
          rising, with the evidence.
          {phone && " Set it up in Settings on your computer."}
        </EmptyState>
      </>,
    );

  const matches = data.trends.flatMap((t) => t.matches.map((m) => ({ t, m })));
  const fetched = data.fetched_at
    ? `Fetched ${fetchedWords(data.fetched_at)}`
    : "Not fetched yet";

  return page(
    <>
      <div className="mb-6 flex flex-wrap items-end gap-x-4 gap-y-2">
        <div className="mr-auto">
          {heading}
          <p className="mt-1 text-sm text-muted">
            {data.refreshing ? "Looking at this week's videos…" : fetched}
            {data.keywords.length > 0 && ` · ${data.keywords.join(", ")}`}
          </p>
        </div>
        {!phone && (
          <>
            <LinkButton href="/settings#niche" variant="quiet">
              Edit your niche
            </LinkButton>
            <Button
              variant="secondary"
              icon={RefreshCw}
              busy={data.refreshing}
              disabled={!data.youtube_connected}
              onClick={() => void askRefresh()}
            >
              Refresh
            </Button>
          </>
        )}
      </div>

      {!data.youtube_connected && (
        <div className="mb-6">
          <Notice>
            Connect YouTube to see what's rising there: ClipMaker searches with
            your own account.{" "}
            {!phone && (
              <Link href="/accounts" className="underline underline-offset-2">
                Open Accounts
              </Link>
            )}
          </Notice>
        </div>
      )}
      {data.problem && (
        <div className="mb-6">
          <Notice>{data.problem}</Notice>
        </div>
      )}

      <section aria-labelledby="week-title" className="mb-10">
        <h2 id="week-title" className="font-display mb-1 text-lg font-semibold">
          This week in your niche
        </h2>
        <p className="mb-4 max-w-prose text-sm text-muted">
          Topics that several channels are doing well with in the last 7 days,
          well above their usual views. Based on YouTube's public numbers.
        </p>
        {data.trends.length === 0 ? (
          <p className="rounded-lg border border-dashed border-line px-5 py-6 text-base text-muted">
            {data.fetched_at
              ? "Nothing is clearly rising in your niche right now: no topic has several channels well above their usual this week. Try broader keywords, or add channels to watch."
              : data.youtube_connected
                ? "ClipMaker hasn't looked yet. Refresh to see what's rising; it also looks by itself once a day."
                : "Connect YouTube to see what's rising."}
          </p>
        ) : (
          <ol className="grid gap-4 lg:grid-cols-2">
            {data.trends.map((t) => (
              <TrendCard
                key={t.id}
                trend={t}
                fetchedAt={data.fetched_at ?? null}
              />
            ))}
          </ol>
        )}
      </section>

      <section aria-labelledby="matches-title" className="mb-10">
        <h2
          id="matches-title"
          className="font-display mb-1 text-lg font-semibold"
        >
          Matches in your library
        </h2>
        <p className="mb-4 max-w-prose text-sm text-muted">
          Moments in your own videos where you talk about a rising topic.
        </p>
        {matches.length === 0 ? (
          <p className="rounded-lg border border-dashed border-line px-5 py-6 text-base text-muted">
            {data.trends.length
              ? "None of your videos mention these topics yet."
              : "Matches appear here once something is rising."}
          </p>
        ) : (
          <ul className="grid gap-3 lg:grid-cols-2">
            {matches.map(({ t, m }) => (
              <li
                key={`${t.id}-${m.project_id}`}
                className="flex flex-col gap-2 rounded-lg bg-panel p-4"
              >
                <p className="text-xs font-semibold text-amber-text">
                  {t.topic}
                </p>
                <p className="text-base text-paper">“{m.quote}”</p>
                <p className="text-sm text-muted">
                  <Link
                    href={`/project/${m.project_id}`}
                    className="underline underline-offset-2"
                  >
                    {m.project_title}
                  </Link>{" "}
                  at <span className="tabular">{clockAt(m.start)}</span>
                </p>
                <div className="mt-1">
                  {m.clip_id ? (
                    <LinkButton size="sm" href={`/project/${m.project_id}`}>
                      There's a clip of this already
                    </LinkButton>
                  ) : (
                    <Button
                      size="sm"
                      variant="primary"
                      icon={Scissors}
                      busy={making === `${m.project_id}:${m.start}`}
                      onClick={() => void makeClip(t, m)}
                    >
                      Make clips from this
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="mb-10 grid gap-10 lg:grid-cols-2">
        <section aria-labelledby="formats-title">
          <h2
            id="formats-title"
            className="font-display mb-1 text-lg font-semibold"
          >
            Formats that are working
          </h2>
          <p className="mb-4 text-sm text-muted">
            From the titles, lengths and upload dates of this week's videos.{" "}
            {data.fetched_at ? fetched + "." : ""}
          </p>
          {data.formats.length === 0 ? (
            <p className="rounded-lg border border-dashed border-line px-5 py-6 text-base text-muted">
              Not enough videos yet to see a pattern.
            </p>
          ) : (
            <dl className="flex flex-col gap-3">
              {data.formats.map((f) => (
                <div key={f.title} className="rounded-lg bg-panel p-4">
                  <dt className="font-semibold text-paper">{f.title}</dt>
                  <dd className="mt-0.5 text-sm text-muted">{f.words}</dd>
                </div>
              ))}
            </dl>
          )}
        </section>

        <section aria-labelledby="ideas-title">
          <h2
            id="ideas-title"
            className="font-display mb-1 text-lg font-semibold"
          >
            Ideas to film next
          </h2>
          <p className="mb-4 text-sm text-muted">
            From what's rising and what has worked on your own posts. Ideas, not
            promises.
          </p>
          {data.ideas.length === 0 ? (
            <p className="rounded-lg border border-dashed border-line px-5 py-6 text-base text-muted">
              Ideas appear once something is rising or your posts show what
              works.
            </p>
          ) : (
            <ol className="flex flex-col gap-3">
              {data.ideas.map((idea, i) => (
                <li key={idea.title} className="rounded-lg bg-panel p-4">
                  <p className="font-semibold text-paper">
                    <span className="tabular text-muted">{i + 1}. </span>
                    {idea.title}
                  </p>
                  <p className="mt-1 text-sm">
                    <span className="text-muted">Hook: </span>
                    {idea.hook}
                  </p>
                  <p className="text-sm">
                    <span className="text-muted">Length: </span>
                    {idea.length}
                  </p>
                  <ul className="mt-1.5 list-disc pl-5 text-sm text-muted">
                    {idea.why.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>

      <section aria-labelledby="briefing-title" className="mb-10">
        <div className="mb-1 flex flex-wrap items-center gap-3">
          <h2
            id="briefing-title"
            className="font-display mr-auto text-lg font-semibold"
          >
            Trend briefing
          </h2>
          {!phone && (
            <Button
              size="sm"
              icon={Sparkles}
              busy={data.briefing_running}
              disabled={
                !data.briefing_offer.available || data.keywords.length === 0
              }
              onClick={() => setAsking("briefing")}
            >
              {data.briefing ? "Get a new briefing" : "Get a briefing"}
            </Button>
          )}
        </div>
        <p className="mb-4 max-w-prose text-sm text-muted">
          Claude searches the web for what's rising in your niche and writes a
          short summary with dated sources. Only your keywords, language and
          region are sent.{" "}
          {data.briefing_weekly
            ? "It runs by itself once a week."
            : "Switch on a weekly briefing in Settings."}
        </p>
        {!data.briefing_offer.available && !phone && (
          <p className="mb-3 text-sm text-muted">
            {data.briefing_offer.reason}{" "}
            <Link href="/settings" className="underline underline-offset-2">
              Open Settings
            </Link>
          </p>
        )}
        {data.briefing_problem && (
          <div className="mb-3">
            <Notice>{data.briefing_problem}</Notice>
          </div>
        )}
        {data.briefing_running && (
          <p className="mb-3 text-sm text-muted" role="status">
            Writing the briefing… this can take a minute or two.
          </p>
        )}
        {data.briefing &&
          (data.briefing.items.length === 0 ? (
            <p className="rounded-lg border border-dashed border-line px-5 py-6 text-base text-muted">
              The last briefing ({fetchedWords(data.briefing.at)}) found nothing
              it could back up with dated sources.
            </p>
          ) : (
            <div className="rounded-lg bg-panel p-5">
              <p className="mb-3 text-xs text-muted">
                Written {fetchedWords(data.briefing.at)} ·{" "}
                {data.briefing.searches} web search
                {data.briefing.searches === 1 ? "" : "es"} · cost $
                {data.briefing.cost.toFixed(2)}
              </p>
              <ul className="flex flex-col gap-4">
                {data.briefing.items.map((b) => (
                  <li key={b.topic}>
                    <p className="font-semibold text-paper">{b.topic}</p>
                    <p className="text-sm">{b.why}</p>
                    <p className="text-sm">
                      <span className="text-muted">Angle: </span>
                      {b.angle}
                    </p>
                    <ul className="mt-1 flex flex-col gap-0.5 text-sm">
                      {b.sources.map((s) => (
                        <li key={s.url}>
                          <a
                            href={s.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="break-words underline underline-offset-2"
                          >
                            {s.title}
                          </a>{" "}
                          <span className="text-muted">({s.date})</span>
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            </div>
          ))}
      </section>

      <details className="mb-6 max-w-prose rounded-lg border border-line px-5 py-4 text-sm text-muted">
        <summary className="cursor-pointer font-semibold text-paper">
          Where this comes from
        </summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5">
          <li>
            YouTube Data API, with your connected account: searches for your
            keywords over the last 7 days (at most 10 a day, out of YouTube's
            daily allowance), and the recent uploads of the channels you watch.
            Only public titles, descriptions, lengths and numbers are read; no
            video is ever downloaded.
          </li>
          <li>
            Your own posts: what has worked for you (Insights) shapes the hook
            and length suggestions.
          </li>
          <li>
            Claude with web search, only with your key and within your AI
            budget, for the briefing.
          </li>
          <li>
            Google Trends isn't used: its API is an invitation-only test.
            YouTube's "most popular" chart isn't used either: since July 2025 it
            only covers music, films and gaming.
          </li>
          <li>
            Trending sounds can't be added by ClipMaker: the platforms don't
            allow it through their posting tools. Add a sound in the platform's
            own app when you finish the post. ClipMaker never adds copyrighted
            music.
          </li>
        </ul>
      </details>

      <Dialog
        open={asking === "refresh"}
        title="Refresh trends"
        onClose={() => setAsking(null)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setAsking(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              busy={starting}
              disabled={!cost?.possible}
              onClick={() => void start("refresh")}
            >
              Refresh
            </Button>
          </>
        }
      >
        {cost ? (
          <p className="text-base">{cost.words}</p>
        ) : (
          <p className="text-base text-muted">Working out what it uses…</p>
        )}
      </Dialog>
      <Dialog
        open={asking === "briefing"}
        title="Get a Trend briefing"
        onClose={() => setAsking(null)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setAsking(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              busy={starting}
              onClick={() => void start("briefing")}
            >
              Get the briefing
            </Button>
          </>
        }
      >
        <p className="text-base">{data.briefing_offer.cost_words}</p>
        <p className="mt-2 text-sm text-muted">
          Sends your niche keywords ({data.keywords.join(", ")}), language and
          region to Anthropic. Nothing else.
        </p>
      </Dialog>
    </>,
  );
}

function TrendCard({
  trend: t,
  fetchedAt,
}: {
  trend: Trend;
  fetchedAt: number | null;
}) {
  const titleId = `trend-${t.id}`;
  return (
    <li
      aria-labelledby={titleId}
      className="flex flex-col gap-3 rounded-lg bg-panel p-5"
    >
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3
          id={titleId}
          className="font-display mr-auto text-lg font-semibold text-paper"
        >
          {t.topic}
        </h3>
        <span
          className={`text-xs font-semibold ${t.fit === "loose" ? "text-muted" : "text-amber-text"}`}
        >
          {FIT_LABEL[t.fit]}
        </span>
      </div>
      <p className="text-sm">{t.why}</p>
      <p className="text-sm text-muted">
        {t.fresh} {t.fit_words}
      </p>
      <div>
        <p className="mb-1 text-xs font-semibold text-muted">Evidence</p>
        <ul className="flex flex-col gap-1.5 text-sm">
          {t.evidence.map((e) => (
            <li key={e.url} className="min-w-0">
              <a
                href={e.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex max-w-full items-baseline gap-1 underline underline-offset-2"
              >
                <span className="truncate">{e.title}</span>
                <ExternalLink aria-hidden size={12} className="shrink-0" />
                <span className="sr-only"> (opens YouTube)</span>
              </a>
              <span className="block text-xs text-muted">
                {e.channel} · {e.published_words} · {e.views_words} ·{" "}
                {e.ratio_words}
              </span>
            </li>
          ))}
        </ul>
      </div>
      <dl className="grid gap-1 border-t border-line pt-3 text-sm">
        <div>
          <dt className="inline text-muted">Angle: </dt>
          <dd className="inline">{t.angle}</dd>
        </div>
        <div>
          <dt className="inline text-muted">Length: </dt>
          <dd className="inline">{t.length}</dd>
        </div>
        <div>
          <dt className="inline text-muted">Hook: </dt>
          <dd className="inline">{t.hook}</dd>
        </div>
      </dl>
      {fetchedAt && (
        <p className="text-xs text-muted">Fetched {fetchedWords(fetchedAt)}</p>
      )}
    </li>
  );
}
