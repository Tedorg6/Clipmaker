// Settings > Your niche (brief section 13.1): the keywords, language and region Trends searches for, the public
// YouTube channels to watch, keyword suggestions from the user's own videos (added only when the user picks them),
// alerts, and the weekly Trend briefing (with its cost).
import { useCallback, useEffect, useState } from "react";
import { Plus, X } from "lucide-react";
import { api, toFriendly, type TrendProfile, type Trends } from "../api/client";
import { Link } from "../router";
import { Button, Field, IconButton, Input, Select, Switch, toast } from "../ui";
import { addKeywords } from "./trendsText";

const LANGS: [string, string][] = [
  ["", "Same as my videos"],
  ["en", "English"],
  ["es", "Spanish"],
  ["fr", "French"],
  ["de", "German"],
  ["it", "Italian"],
  ["pt", "Portuguese"],
  ["nl", "Dutch"],
  ["pl", "Polish"],
  ["tr", "Turkish"],
  ["ru", "Russian"],
  ["uk", "Ukrainian"],
  ["ar", "Arabic"],
  ["he", "Hebrew"],
  ["hi", "Hindi"],
  ["ja", "Japanese"],
  ["ko", "Korean"],
  ["zh", "Chinese"],
  ["id", "Indonesian"],
  ["vi", "Vietnamese"],
  ["th", "Thai"],
  ["sv", "Swedish"],
];
const REGIONS = [
  "US",
  "GB",
  "CA",
  "AU",
  "NZ",
  "IE",
  "IN",
  "ZA",
  "NG",
  "DE",
  "FR",
  "ES",
  "IT",
  "NL",
  "BE",
  "SE",
  "NO",
  "DK",
  "PL",
  "PT",
  "BR",
  "MX",
  "AR",
  "CO",
  "JP",
  "KR",
  "ID",
  "PH",
  "SG",
  "MY",
  "TR",
  "AE",
  "SA",
  "EG",
];

function regionName(code: string): string {
  try {
    return (
      new Intl.DisplayNames(undefined, { type: "region" }).of(code) ?? code
    );
  } catch {
    return code;
  }
}

export function NicheSettings() {
  const [p, setP] = useState<TrendProfile | null>(null);
  const [offer, setOffer] = useState<Trends["briefing_offer"] | null>(null);
  const [typed, setTyped] = useState("");
  const [channel, setChannel] = useState("");
  const [adding, setAdding] = useState(false);
  const [suggested, setSuggested] = useState<string[] | null>(null);
  const [suggesting, setSuggesting] = useState(false);

  const load = useCallback(async () => {
    try {
      const [profile, t] = await Promise.all([
        api.trendProfile(),
        api.trends(),
      ]);
      setP(profile);
      setOffer(t.briefing_offer);
    } catch {
      setP(null);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const save = async (
    body: Parameters<typeof api.setTrendProfile>[0],
    done?: string,
  ) => {
    try {
      setP(await api.setTrendProfile(body));
      if (done) toast(done);
    } catch (e) {
      toast(toFriendly(e).message);
    }
  };

  if (!p) return null;

  const addTyped = () => {
    const next = addKeywords(p.keywords, typed, p.max_keywords);
    if (next.length === p.keywords.length) {
      if (typed.trim() && p.keywords.length >= p.max_keywords)
        toast(
          `Up to ${p.max_keywords} keywords: keep the ones that matter most.`,
        );
      return;
    }
    setTyped("");
    void save({ keywords: next });
  };
  const suggest = async () => {
    setSuggesting(true);
    try {
      setSuggested((await api.suggestTrendKeywords()).keywords);
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setSuggesting(false);
    }
  };
  const addChannel = async () => {
    if (!channel.trim()) return;
    setAdding(true);
    try {
      setP(await api.addTrendChannel(channel.trim()));
      setChannel("");
    } catch (e) {
      toast(toFriendly(e).message);
    } finally {
      setAdding(false);
    }
  };
  const detected = LANGS.find(([c]) => c === p.detected_language)?.[1];

  return (
    <>
      <div>
        <Field
          label="Keywords"
          hint="What your videos are about, in the words people search for. Press Enter or type a comma to add one."
        >
          {(fp) => (
            <div className="flex gap-2">
              <Input
                {...fp}
                value={typed}
                maxLength={200}
                placeholder="e.g. easy dinners"
                onChange={(e) => {
                  const v = e.target.value;
                  if (v.includes(",")) {
                    const next = addKeywords(p.keywords, v, p.max_keywords);
                    setTyped("");
                    if (next.length !== p.keywords.length)
                      void save({ keywords: next });
                  } else setTyped(v);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addTyped();
                  }
                }}
              />
              <Button icon={Plus} onClick={addTyped} disabled={!typed.trim()}>
                Add
              </Button>
            </div>
          )}
        </Field>
        {p.keywords.length > 0 && (
          <ul aria-label="Your keywords" className="mt-3 flex flex-wrap gap-2">
            {p.keywords.map((k) => (
              <li
                key={k}
                className="inline-flex items-center gap-1 rounded-full border border-line bg-panel py-0.5 pl-3 pr-1 text-sm"
              >
                {k}
                <IconButton
                  size="sm"
                  icon={X}
                  label={`Remove ${k}`}
                  onClick={() =>
                    void save({ keywords: p.keywords.filter((x) => x !== k) })
                  }
                />
              </li>
            ))}
          </ul>
        )}
        <div className="mt-3">
          <Button
            size="sm"
            variant="quiet"
            busy={suggesting}
            onClick={() => void suggest()}
          >
            Suggest keywords from my videos
          </Button>
          {suggested !== null &&
            (suggested.length === 0 ? (
              <p className="mt-2 text-sm text-muted">
                Nothing new to suggest: process a few videos first, or your
                keywords already cover them.
              </p>
            ) : (
              <div className="mt-2">
                <p className="mb-1.5 text-sm text-muted">
                  Words that come up in your videos. Add the ones that fit:
                </p>
                <ul
                  aria-label="Suggested keywords"
                  className="flex flex-wrap gap-2"
                >
                  {suggested
                    .filter(
                      (k) =>
                        !p.keywords.some(
                          (x) => x.toLowerCase() === k.toLowerCase(),
                        ),
                    )
                    .map((k) => (
                      <li key={k}>
                        <Button
                          size="sm"
                          icon={Plus}
                          onClick={() =>
                            void save({
                              keywords: addKeywords(
                                p.keywords,
                                k,
                                p.max_keywords,
                              ),
                            })
                          }
                        >
                          {k}
                        </Button>
                      </li>
                    ))}
                </ul>
              </div>
            ))}
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label="Language"
          hint={
            detected && !p.language
              ? `Your videos are mostly in ${detected}.`
              : undefined
          }
        >
          {(fp) => (
            <Select
              {...fp}
              value={p.language}
              onChange={(e) => void save({ language: e.target.value })}
            >
              {LANGS.map(([c, name]) => (
                <option key={c} value={c}>
                  {name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Region" hint="Where most of your viewers are.">
          {(fp) => (
            <Select
              {...fp}
              value={p.region}
              onChange={(e) => void save({ region: e.target.value })}
            >
              <option value="">Anywhere</option>
              {REGIONS.map((c) => (
                <option key={c} value={c}>
                  {regionName(c)}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>

      <div>
        <Field
          label="Channels to watch"
          hint={
            p.youtube_connected ? (
              "Similar public YouTube channels. Type an @handle or paste a channel link."
            ) : (
              <>
                Connect YouTube in{" "}
                <Link href="/accounts" className="underline underline-offset-2">
                  Accounts
                </Link>{" "}
                first: ClipMaker looks channels up there.
              </>
            )
          }
        >
          {(fp) => (
            <div className="flex gap-2">
              <Input
                {...fp}
                value={channel}
                maxLength={200}
                placeholder="@channel"
                disabled={
                  !p.youtube_connected || p.channels.length >= p.max_channels
                }
                onChange={(e) => setChannel(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void addChannel();
                  }
                }}
              />
              <Button
                icon={Plus}
                busy={adding}
                disabled={!channel.trim() || !p.youtube_connected}
                onClick={() => void addChannel()}
              >
                Add
              </Button>
            </div>
          )}
        </Field>
        {p.channels.length > 0 && (
          <ul
            aria-label="Channels you watch"
            className="mt-3 flex flex-col gap-1.5"
          >
            {p.channels.map((c) => (
              <li
                key={c.id}
                className="flex items-center gap-2 rounded-md bg-panel py-1 pl-3 pr-1 text-sm"
              >
                <span className="mr-auto min-w-0 truncate">
                  {c.title}{" "}
                  {c.handle && <span className="text-muted">{c.handle}</span>}
                </span>
                <IconButton
                  size="sm"
                  icon={X}
                  label={`Stop watching ${c.title}`}
                  onClick={() => void api.removeTrendChannel(c.id).then(setP)}
                />
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="flex items-start justify-between gap-4">
        <div>
          <p id="trend-alerts-label" className="font-semibold">
            Trend alerts
          </p>
          <p id="trend-alerts-desc" className="text-sm text-muted">
            A notification when videos about one of your keywords suddenly speed
            up, or a rising topic matches one of your videos.
          </p>
        </div>
        <Switch
          checked={p.alerts}
          labelledBy="trend-alerts-label"
          describedBy="trend-alerts-desc"
          onChange={(v) =>
            void save(
              { alerts: v },
              v ? "Trend alerts on." : "Trend alerts off.",
            )
          }
        />
      </div>

      <div className="flex items-start justify-between gap-4">
        <div>
          <p id="trend-briefing-label" className="font-semibold">
            Weekly Trend briefing
          </p>
          <p id="trend-briefing-desc" className="text-sm text-muted">
            Once a week, Claude searches the web for what's rising in your niche
            and writes a short summary with dated sources. Sends only your
            keywords, language and region. {offer?.cost_words || offer?.reason}
          </p>
        </div>
        <Switch
          checked={p.briefing_weekly}
          disabled={!p.briefing_weekly && !offer?.available}
          labelledBy="trend-briefing-label"
          describedBy="trend-briefing-desc"
          onChange={(v) =>
            void save(
              { briefing_weekly: v },
              v ? "Weekly briefing on." : "Weekly briefing off.",
            )
          }
        />
      </div>
    </>
  );
}
