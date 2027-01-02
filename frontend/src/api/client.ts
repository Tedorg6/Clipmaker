// Typed calls to the backend. Types come from openapi.json (see scripts/gen_openapi.py).
import type { components } from "./schema";

type S = components["schemas"];
export type FriendlyError = S["FriendlyError"];
export type VideoInfo = S["VideoInfo"];
export type InspectResult = S["InspectResult"];
export type ClipOptions = S["ClipOptions"];
export type ProjectSummary = S["ProjectSummary"];
export type ProjectDetail = S["ProjectDetail"];
export type ClipOut = S["ClipOut"];
export type JobOut = S["JobOut"];
export type SettingsOut = S["SettingsOut"];
export type SettingsUpdate = S["SettingsUpdate"];
export type HealthReport = S["HealthReport"];
export type HealthItem = S["HealthItem"];
export type SetupStatus = S["SetupStatus"];
export type StorageOut = S["StorageOut"];
export type ActionResult = S["ActionResult"];
export type SwearOut = S["SwearOut"];
export type PlatformOut = S["PlatformOut"];
export type PlatformsOut = S["PlatformsOut"];
export type PostTextOut = S["PostTextOut"];
export type PostTextIn = S["PostTextIn"];
export type PostTag = S["PostTag-Output"];
export type PostSuggestOut = S["SuggestOut"];
export type HashtagSetOut = S["HashtagSetOut"];
export type Transcript = S["Transcript"];
export type Word = S["Word"];
export type CaptionStyle = S["CaptionStyle"];
export type CaptionLayout = S["CaptionLayout"];
export type ClipEdit = S["ClipEdit"];
export type CropPlan = S["CropPlan"];
export type KeyTestResult = S["KeyTestResult"];
export type CleanupResult = S["CleanupResult"];
export type TranscriptWindow = S["TranscriptWindow"];
export type WindowWord = S["WindowWord"];
export type AboutOut = S["AboutOut"];
export type LengthEstimate = S["LengthEstimate"];
export type ClipLengthChoice = S["LengthRequest"]["clip_length"];
export type Shape = ClipOut["shape"];
export type FramingMode = ClipOut["framing_mode"];
export type TimelineOut = S["TimelineOut"];
export type SnapshotOut = S["SnapshotOut"];
export type InsightsSummary = S["SummaryOut"];
export type Learned = S["LearnedOut"];
export type LearnRule = S["LearnRuleOut"];
export type Trends = S["TrendsOut"];
export type Trend = S["TrendOut"];
export type TrendMatch = S["MatchOut"];
export type TrendProfile = S["ProfileOut"];
export type RefreshCost = S["RefreshCostOut"];
export type InsightPost = S["InsightPostOut"];
export type InsightsFindings = S["FindingsOut"];
export type InsightFinding = S["FindingOut"];
export type InsightOption = S["OptionOut"];
export type BestTimes = S["BestTimesOut"];
export type BestTimesPlatform = S["BestTimesPlatformOut"];
export type RegistryEntry = S["RegistryEntry"];
export type MediaInfo = S["MediaInfo"];
export type AssetOut = S["AssetOut"];
export type SoundOut = S["SoundOut"];
export type BuiltinSound = S["BuiltinSound"];
export type AssetKind = "image" | "font" | "audio";
export type EmphasisSpot = S["EmphasisSpot"];
export type FontMetricsOut = S["FontMetricsOut"];
export type EmojiSuggestion = S["EmojiSuggestion"];
export type FillerOut = S["FillerOut"];
export type PauseOut = S["PauseOut"];
export type FitOut = S["FitOut"];
export type SentenceOut = S["SentenceOut"];
export type KeywordsOut = S["KeywordsOut"];
export type CaptionLook = S["CaptionLookOut"];
export type ExportOut = S["ExportOut"];
export type EstimateOut = S["EstimateOut"];
export type Speaker = S["Speaker"];
export type ClipSpeaker = S["ClipSpeaker"];
export type Why = S["Why"];
export type WhyPart = S["WhyPart"];
export type ExportPreset = NonNullable<S["ExportRequest"]["preset"]>;
export type DesktopOut = S["DesktopOut"];
export type DesktopTask = S["TaskOut"];
export type BringOverOut = S["BringOverOut"];
export type OldFolderOut = S["OldFolderOut"];
export type FolderPurpose = S["PickIn"]["purpose"];
export type ExportQuality = NonNullable<S["ExportRequest"]["quality"]>;
export type ExportFrameRate = NonNullable<S["ExportRequest"]["fps"]>;
export type TemplateOut = S["TemplateOut"];
export type TemplatePart = S["TemplateCreate"]["parts"][number];
export type BrandKitOut = S["BrandKitOut"];
export type WatermarkOut = S["WatermarkOut"];
export type BudgetOut = S["BudgetOut"];
export type TranslateOptions = S["TranslateOptions"];
export type TranslateOut = S["TranslateOut"];
export type CaptionTranslation = S["CaptionTranslation"];
export type TranslationModel = S["ModelOut"];
export type WatermarkSettings = S["Watermark"];
export type BrandFontOut = S["BrandFontOut"];
export type ProjectApplyOut = S["ProjectApplyOut"];
export type ExportChoice = { preset: ExportPreset; quality: ExportQuality; fps: ExportFrameRate; watermark?: boolean };
export type QueueItem = S["QueueItem"];
export type QueueOut = S["QueueOut"];
export type AddLinksOut = S["AddLinksOut"];
export type WatchFolderOut = S["WatchFolderOut"];
export type PhoneOut = S["PhoneOut"];
export type PhoneDevice = S["DeviceOut"];
export type PhoneMe = S["MeOut"];
export type AccountOut = S["AccountOut"];
export type AccountsOut = S["AccountsOut"];
export type AccountCheck = S["CheckOut"];
export type SignInOut = S["SignInOut"];
export type PlatformId = AccountOut["platform"];
export type PanelOut = S["PanelOut"];
export type PostOut = S["PostOut"];
export type PostCheck = S["PostCheckOut"];
export type PostOptionsIn = S["PostOptionsIn"];
export type PostFix = S["FixIn"]["fix"];
export type PackOut = S["PackOut"];
export type Rights = ProjectDetail["rights"];
export type PlanOut = S["PlanOut"];
export type PlanCard = S["PlanCardOut"];
export type PlanDay = S["DayOut"];
export type PlanSuggestion = S["SuggestionOut"];
export type PlanPlatform = S["PlanPlatformOut"];
export type ReadyClip = S["ReadyClipOut"];
export type PlanRulesOut = S["RulesOut"];
export type PlanRules = S["RulesPlatformOut"];
export type PlanRulesIn = S["RulesIn"];
export type PlanResult = S["PlanResultOut"];
export type ApprovalOut = S["ApprovalOut"];
export type ExportPlannedOut = S["ExportPlannedOut"];
export type NextSlotOut = S["NextSlotOut"];

export class ApiError extends Error {
  friendly: FriendlyError;
  status: number;
  constructor(friendly: FriendlyError, status: number) {
    super(friendly.title);
    this.friendly = friendly;
    this.status = status;
  }
}

export function toFriendly(err: unknown): FriendlyError {
  if (err instanceof ApiError) return err.friendly;
  const text = err instanceof Error ? err.message : String(err);
  if (/failed to fetch|networkerror|load failed/i.test(text)) {
    return {
      code: "app_offline",
      title: "ClipMaker isn't responding.",
      message: "Make sure its window is still open, then try again.",
      action: "retry",
      action_label: "Try again",
      details: text,
    };
  }
  return { code: "unexpected", title: "Something went wrong.", message: "", action: "retry", action_label: "Try again", details: text };
}

async function request<T>(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, {
    method,
    signal,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let friendly: FriendlyError = {
      code: "unexpected",
      title: "Something went wrong.",
      message: "",
      action: "retry",
      action_label: "Try again",
      details: `${res.status} ${res.statusText}`,
    };
    try {
      const data = await res.json();
      if (data && typeof data.detail === "object" && data.detail.title) friendly = data.detail;
      else if (data && data.detail) friendly = { ...friendly, details: JSON.stringify(data.detail) };
    } catch {
      /* not JSON */
    }
    if (res.status === 401 && friendly.code === "phone_pair") window.dispatchEvent(new Event("clipmaker:phone-signed-out"));
    throw new ApiError(friendly, res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  inspect: (url: string) => request<InspectResult>("POST", "/api/inspect", { url }),
  createProject: (url: string, options: ClipOptions) => request<ProjectDetail>("POST", "/api/projects", { url, options }),
  queue: () => request<QueueOut>("GET", "/api/queue"),
  addLinks: (urls: string[], options: ClipOptions) => request<AddLinksOut>("POST", "/api/queue/links", { urls, options }),
  setQueueOrder: (project_ids: number[]) => request<QueueOut>("POST", "/api/queue/order", { project_ids }),
  pauseQueued: (id: number) => request<QueueOut>("POST", `/api/queue/${id}/pause`),
  resumeQueued: (id: number) => request<QueueOut>("POST", `/api/queue/${id}/resume`),
  removeQueued: (id: number) => request<ActionResult>("DELETE", `/api/queue/${id}`),
  watchFolder: () => request<WatchFolderOut>("GET", "/api/watch-folder"),
  setWatchFolder: (folder: string) => request<WatchFolderOut>("PUT", "/api/watch-folder", { folder }),
  projects: (q = "") => request<ProjectSummary[]>("GET", `/api/projects${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  project: (id: number) => request<ProjectDetail>("GET", `/api/projects/${id}`),
  rename: (id: number, title: string) => request<ProjectDetail>("PATCH", `/api/projects/${id}`, { title }),
  deleteProject: (id: number) => request<ActionResult>("DELETE", `/api/projects/${id}`),
  cancel: (id: number) => request<ActionResult>("POST", `/api/projects/${id}/cancel`),
  resume: (id: number) => request<ProjectDetail>("POST", `/api/projects/${id}/resume`),
  more: (id: number, count = 5) => request<ProjectDetail>("POST", `/api/projects/${id}/more`, { count }),
  estimateLength: (id: number, clip_length: ClipLengthChoice, signal?: AbortSignal) =>
    request<LengthEstimate>("POST", `/api/projects/${id}/estimate-length`, { clip_length }, signal),
  refind: (id: number, clip_length: ClipLengthChoice, ai_cost_ok = false) =>
    request<ProjectDetail>("POST", `/api/projects/${id}/refind`, { clip_length, ai_cost_ok }),
  transcript: (id: number) => request<Transcript>("GET", `/api/projects/${id}/transcript`),
  zipUrl: (id: number, ids?: number[]) => `/api/projects/${id}/zip${ids && ids.length ? `?ids=${ids.join(",")}` : ""}`,
  clip: (id: number) => request<ClipOut>("GET", `/api/clips/${id}`),
  editClip: (id: number, edit: ClipEdit) => request<ClipOut>("PATCH", `/api/clips/${id}`, edit),
  renderClip: (id: number) => request<ClipOut>("POST", `/api/clips/${id}/render`),
  originalClip: (id: number) => request<ClipEdit>("GET", `/api/clips/${id}/original`),
  framingPreview: (id: number, body: S["FramingPreviewRequest"]) => request<CropPlan>("POST", `/api/clips/${id}/framing-preview`, body),
  renameSpeaker: (projectId: number, speakerId: number, name: string) =>
    request<Speaker[]>("PUT", `/api/projects/${projectId}/speakers/${speakerId}`, { name }),
  findSpeakers: (projectId: number) => request<ProjectDetail>("POST", `/api/projects/${projectId}/speakers/find`),
  why: (clipId: number) => request<Why>("GET", `/api/clips/${clipId}/why`),
  words: (projectId: number, start: number, end: number) =>
    request<TranscriptWindow>("GET", `/api/projects/${projectId}/words?start=${Math.max(0, start).toFixed(2)}&end=${Math.max(0, end).toFixed(2)}`),
  deleteClip: (id: number) => request<ActionResult>("DELETE", `/api/clips/${id}`),
  platforms: () => request<PlatformsOut>("GET", "/api/platforms"),
  postText: (clipId: number, platform: PlatformOut["id"]) => request<PostTextOut>("GET", `/api/clips/${clipId}/post-text/${platform}`),
  savePostText: (clipId: number, platform: PlatformOut["id"], patch: PostTextIn) =>
    request<PostTextOut>("PUT", `/api/clips/${clipId}/post-text/${platform}`, patch),
  suggestPostText: (clipId: number, platform: PlatformOut["id"], part: "title" | "caption" | "hashtags", tone: PostTextOut["tone"], free = false) =>
    request<PostSuggestOut>("POST", `/api/clips/${clipId}/post-text/${platform}/suggest`, { part, tone, free }),
  hashtagSets: () => request<HashtagSetOut[]>("GET", "/api/hashtag-sets"),
  saveHashtagSet: (name: string, tags: string[]) => request<HashtagSetOut>("POST", "/api/hashtag-sets", { name, tags }),
  deleteHashtagSet: (id: number) => request<ActionResult>("DELETE", `/api/hashtag-sets/${id}`),
  budget: () => request<BudgetOut>("GET", "/api/budget"),
  phone: () => request<PhoneOut>("GET", "/api/phone"),
  setPhone: (on: boolean) => request<PhoneOut>("PUT", "/api/phone", { on }),
  newPhonePin: () => request<PhoneOut>("POST", "/api/phone/pin"),
  signOutDevice: (id: number) => request<void>("DELETE", `/api/phone/devices/${id}`),
  phoneMe: () => request<PhoneMe>("GET", "/api/phone/me"),
  pairPhone: (pin: string, name: string) => request<PhoneMe>("POST", "/api/phone/pair", { pin, name }),
  signOutPhone: () => request<void>("POST", "/api/phone/signout"),
  translateOptions: (clipId: number) => request<TranslateOptions>("GET", `/api/clips/${clipId}/translate`),
  translate: (clipId: number, document: S["TimelineDoc"], lang: string, how: "ai" | "offline" | "blank") =>
    request<TranslateOut>("POST", `/api/clips/${clipId}/translate`, { document, lang, how }),
  translationLayers: (clipId: number, document: S["TimelineDoc"], signal?: AbortSignal) =>
    request<S["TranslationLayers"]>("POST", `/api/clips/${clipId}/timeline-translation`, { document }, signal),
  translationModel: (pair: string) => request<TranslationModel>("GET", `/api/translate/models/${pair.replace("_", "/")}`),
  downloadTranslationModel: (pair: string) => request<TranslationModel>("POST", `/api/translate/models/${pair.replace("_", "/")}`),
  removeTranslationModel: (pair: string) => request<ActionResult>("DELETE", `/api/translate/models/${pair.replace("_", "/")}`),
  captionLayout: (id: number, body: S["CaptionLayoutRequest"]) => request<CaptionLayout>("POST", `/api/clips/${id}/caption-layout`, body),
  timeline: (id: number) => request<TimelineOut>("GET", `/api/clips/${id}/timeline`),
  saveTimeline: (id: number, version: number, document: S["TimelineDoc"]) =>
    request<TimelineOut>("PUT", `/api/clips/${id}/timeline`, { version, document }),
  snapshots: (id: number) => request<SnapshotOut[]>("GET", `/api/clips/${id}/snapshots`),
  restoreSnapshot: (id: number, snapshotId: number) => request<TimelineOut>("POST", `/api/clips/${id}/snapshots/${snapshotId}/restore`),
  timelineCaptions: (id: number, document: S["TimelineDoc"], signal?: AbortSignal) =>
    request<CaptionLayout>("POST", `/api/clips/${id}/timeline-captions`, { document }, signal),
  registry: () => request<RegistryEntry[]>("GET", "/api/registry"),
  /** A light copy of start..end played backwards, for a reversed piece (the project's video, or an imported one). */
  reversed: (id: number, start: number, end: number, assetId: number | null) =>
    request<S["ReversedOut"]>("POST", `/api/clips/${id}/reversed`, { start, end, asset_id: assetId }),
  /** Words worth a punch-in: the loudest, or the AI's choice (useAi, with a key saved). */
  emphasis: (id: number, document: S["TimelineDoc"], useAi: boolean) =>
    request<S["EmphasisOut"]>("POST", `/api/clips/${id}/emphasis`, { document, use_ai: useAi }),
  timelineSwears: (id: number, document: S["TimelineDoc"], signal?: AbortSignal) =>
    request<S["SwearOut"]>("POST", `/api/clips/${id}/timeline-swears`, { document }, signal),
  cleanLanguage: () => request<S["CleanSettings"]>("GET", "/api/clean-language"),
  saveCleanLanguage: (body: S["CleanSettings"]) => request<S["CleanSettings"]>("PUT", "/api/clean-language", body),
  resetCleanWords: () => request<S["CleanSettings"]>("POST", "/api/clean-language/reset-words"),
  timelineSpeech: (id: number, document: S["TimelineDoc"], signal?: AbortSignal) =>
    request<S["SpeechOut"]>("POST", `/api/clips/${id}/timeline-speech`, { document }, signal),
  /** Clean up voice on a few seconds of the video's own sound: before, a pause, after (a WAV). */
  voiceSample: async (id: number, document: S["TimelineDoc"], at: number, clean: number): Promise<Blob> => {
    const res = await fetch(`/api/clips/${id}/voice-sample`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ document, at, clean }) });
    if (!res.ok) {
      const data = await res.json().catch(() => null);
      throw new ApiError(data?.detail?.title ? data.detail : toFriendly(new Error(res.statusText)), res.status);
    }
    return res.blob();
  },
  sounds: () => request<BuiltinSound[]>("GET", "/api/sounds"),
  assetSound: (id: number) => request<SoundOut>("GET", `/api/assets/${id}/sound`),
  assets: (projectId: number, kind?: AssetKind) =>
    request<AssetOut[]>("GET", `/api/assets?project_id=${projectId}${kind ? `&kind=${kind}` : ""}`),
  /** A picture made into a 20-second video of it standing still, to use as a piece of the edit. */
  stillVideo: (id: number) => request<AssetOut>("POST", `/api/assets/${id}/still`),
  deleteAsset: (id: number, force = false) => request<AssetOut | null>("DELETE", `/api/assets/${id}${force ? "?force=true" : ""}`),
  fontMetrics: (url: string, chars?: string) =>
    request<FontMetricsOut>("GET", chars === undefined ? url : `${url}?chars=${encodeURIComponent(chars)}`),
  captionEmoji: (id: number, document: S["TimelineDoc"]) => request<EmojiSuggestion[]>("POST", `/api/clips/${id}/caption-emoji`, { document }),
  // Smart tools: each one only suggests, for review in the editor.
  rateClip: (id: number, rating: number) => request<ActionResult>("PUT", `/api/clips/${id}/rating`, { rating }),
  learning: () => request<S["LearningOut"]>("GET", "/api/learning"),
  resetLearning: () => request<S["ResetOut"]>("POST", "/api/learning/reset"),
  accounts: () => request<AccountsOut>("GET", "/api/accounts"),
  account: (p: PlatformId) => request<AccountOut>("GET", `/api/accounts/${p}`),
  saveAccountApp: (p: PlatformId, body: S["AppIn"]) => request<AccountOut>("PUT", `/api/accounts/${p}/app`, body),
  forgetAccountApp: (p: PlatformId) => request<AccountOut>("DELETE", `/api/accounts/${p}/app`),
  saveAccountSteps: (p: PlatformId, steps: string[]) => request<AccountOut>("PUT", `/api/accounts/${p}/steps`, { steps }),
  startSignIn: (p: PlatformId) => request<SignInOut>("POST", `/api/accounts/${p}/sign-in`),
  signInStatus: (p: PlatformId) => request<SignInOut>("GET", `/api/accounts/${p}/sign-in`),
  cancelSignIn: (p: PlatformId) => request<SignInOut>("DELETE", `/api/accounts/${p}/sign-in`),
  pasteAccountToken: (p: PlatformId, token: string) => request<S["PasteOut"]>("POST", `/api/accounts/${p}/token`, { token }),
  chooseFacebookPage: (page_id: string) => request<AccountOut>("POST", "/api/accounts/facebook/page", { page_id }),
  testAccount: (p: PlatformId) => request<S["TestOut"]>("POST", `/api/accounts/${p}/test`),
  disconnectAccount: (p: PlatformId) => request<S["DisconnectOut"]>("POST", `/api/accounts/${p}/disconnect`),
  testUpload: (p: PlatformId) => request<S["TestUploadOut"]>("POST", `/api/accounts/${p}/test-upload`, { confirm: true }),
  // Posting (brief section 8). Only the worker talks to the platforms; these set up, check and queue.
  postPanel: (clipId: number, p: PlatformId) => request<PanelOut>("GET", `/api/clips/${clipId}/post/${p}`),
  clipPosts: (clipId: number) => request<S["ClipPostsOut"]>("GET", `/api/clips/${clipId}/posts`),
  postOptions: (postId: number, body: PostOptionsIn) => request<PanelOut>("PUT", `/api/posts/${postId}/options`, body),
  postFix: (postId: number, fix: PostFix) => request<PanelOut>("POST", `/api/posts/${postId}/fix`, { fix }),
  postNow: (postId: number) => request<PanelOut>("POST", `/api/posts/${postId}/publish`),
  stopPost: (postId: number) => request<PanelOut>("POST", `/api/posts/${postId}/stop`),
  manualDone: (postId: number, url: string | null) => request<PanelOut>("POST", `/api/posts/${postId}/manual-done`, { url }),
  notThere: (postId: number) => request<PanelOut>("POST", `/api/posts/${postId}/not-there`),
  checkPostNow: (postId: number) => request<PanelOut>("POST", `/api/posts/${postId}/check-now`),
  makePack: (postId: number) => request<PackOut>("POST", `/api/posts/${postId}/pack`),
  // The plan (brief section 9). Times go as the local day and "HH:MM" in the plan's time zone.
  plan: (view: "week" | "month", start?: string) =>
    request<PlanOut>("GET", `/api/plan?view=${view}${start ? `&start=${encodeURIComponent(start)}` : ""}`),
  planAttention: () => request<S["AttentionOut"]>("GET", "/api/plan/attention"),
  planReady: (p: PlatformId) => request<S["ReadyOut"]>("GET", `/api/plan/ready?platform=${p}`),
  planNext: (p: PlatformId) => request<NextSlotOut>("GET", `/api/plan/next?platform=${p}`),
  planRules: () => request<PlanRulesOut>("GET", "/api/plan/rules"),
  savePlanRules: (p: PlatformId, body: PlanRulesIn) => request<PlanRulesOut>("PUT", `/api/plan/rules/${p}`, body),
  setPlanZone: (zone: string, clock_12h: boolean) => request<PlanRulesOut>("PUT", "/api/plan/zone", { zone, clock_12h }),
  addToPlan: (clip_id: number, platform: PlatformId, day?: string, time?: string) =>
    request<PlanResult>("POST", "/api/plan", { clip_id, platform, day: day ?? null, time: time ?? null }),
  movePlanned: (postId: number, day: string, time?: string) => request<PlanResult>("PUT", `/api/posts/${postId}/plan`, { day, time: time ?? null }),
  unplan: (postId: number) => request<PlanResult>("DELETE", `/api/posts/${postId}/plan`),
  approvePost: (postId: number) => request<PlanResult>("POST", `/api/posts/${postId}/approve`),
  skipPost: (postId: number) => request<PlanResult>("POST", `/api/posts/${postId}/skip`),
  approval: (postId: number) => request<ApprovalOut>("GET", `/api/posts/${postId}/approval`),
  exportPlanned: (start: string, days: number) => request<ExportPlannedOut>("POST", "/api/plan/export", { start, days }),
  // Insights (brief section 11): read-only, except "Check now" (computer only, at most every 10 minutes).
  insightsSummary: () => request<InsightsSummary>("GET", "/api/insights/summary"),
  insightsPosts: () => request<InsightPost[]>("GET", "/api/insights/posts"),
  insightsFindings: () => request<InsightsFindings>("GET", "/api/insights/findings"),
  bestTimes: () => request<BestTimes>("GET", "/api/insights/best-times"),
  refreshInsights: () => request<S["RefreshOut"]>("POST", "/api/insights/refresh"),
  learned: () => request<Learned>("GET", "/api/insights/learning"),
  setLearned: (body: { rule?: string; on?: boolean; explore?: number }) => request<Learned>("PUT", "/api/insights/learning", body),
  // Trends (brief section 13): reading is free; Refresh spends YouTube searches, the briefing spends AI budget.
  trends: () => request<Trends>("GET", "/api/trends"),
  trendsRefreshCost: () => request<RefreshCost>("GET", "/api/trends/refresh-cost"),
  refreshTrends: () => request<S["StartedOut"]>("POST", "/api/trends/refresh"),
  trendBriefing: () => request<S["StartedOut"]>("POST", "/api/trends/briefing"),
  trendProfile: () => request<TrendProfile>("GET", "/api/trends/profile"),
  setTrendProfile: (body: { keywords?: string[]; language?: string; region?: string; alerts?: boolean; briefing_weekly?: boolean }) =>
    request<TrendProfile>("PUT", "/api/trends/profile", body),
  addTrendChannel: (text: string) => request<TrendProfile>("POST", "/api/trends/channels", { text }),
  removeTrendChannel: (id: string) => request<TrendProfile>("DELETE", `/api/trends/channels/${encodeURIComponent(id)}`),
  suggestTrendKeywords: () => request<S["KeywordSuggestOut"]>("GET", "/api/trends/suggest-keywords"),
  makeMoment: (projectId: number, start: number, term: string) =>
    request<S["StartedOut"]>("POST", `/api/projects/${projectId}/moment`, { start, term }),
  setPostLink: (postId: number, url: string) => request<PanelOut>("POST", `/api/posts/${postId}/link`, { url }),
  youtubePlaylists: () => request<S["PlaylistOut"][]>("GET", "/api/youtube/playlists"),
  setRights: (projectId: number, rights: Rights) => request<ProjectDetail>("PATCH", `/api/projects/${projectId}`, { rights }),
  teaser: (id: number, document: S["TimelineDoc"]) => request<S["TeaserOut"]>("POST", `/api/clips/${id}/teaser`, { document }),
  findFillers: (id: number, document: S["TimelineDoc"]) => request<S["FillersOut"]>("POST", `/api/clips/${id}/find-fillers`, { document }),
  findPauses: (id: number, document: S["TimelineDoc"], minLength: number) =>
    request<S["PausesOut"]>("POST", `/api/clips/${id}/find-pauses`, { document, min_length: minLength }),
  fitLength: (id: number, document: S["TimelineDoc"], target: number | null, useAi: boolean) =>
    request<S["FitOut"]>("POST", `/api/clips/${id}/fit-length`, { document, target, use_ai: useAi }),
  keywords: (id: number, document: S["TimelineDoc"], useAi: boolean) =>
    request<S["KeywordsOut"]>("POST", `/api/clips/${id}/keywords`, { document, use_ai: useAi }),
  hookTitles: (id: number, document: S["TimelineDoc"], free = false) => request<S["TitlesOut"]>("POST", `/api/clips/${id}/hook-titles`, { document, free }),
  captionLooks: () => request<CaptionLook[]>("GET", "/api/caption-looks"),
  saveCaptionLook: (name: string, style: Record<string, unknown>) => request<CaptionLook[]>("POST", "/api/caption-looks", { name, style }),
  deleteCaptionLook: (name: string) => request<CaptionLook[]>("DELETE", `/api/caption-looks/${encodeURIComponent(name)}`),
  importAsset: async (projectId: number, kind: AssetKind, file: File): Promise<AssetOut> => {
    const res = await fetch(`/api/assets?project_id=${projectId}&kind=${kind}&filename=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: file,
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(data?.detail?.title ? data.detail : toFriendly(new Error(res.statusText)), res.status);
    return data as AssetOut;
  },
  // Exports: a queue in the background; each export is kept as a version of the clip.
  startExport: (id: number, choice: ExportChoice) => request<ExportOut>("POST", `/api/clips/${id}/export`, choice),
  exportEstimate: (id: number, choice: ExportChoice, document: S["TimelineDoc"] | null, signal?: AbortSignal) =>
    request<EstimateOut>("POST", `/api/clips/${id}/export-estimate`, { ...choice, document }, signal),
  clipExports: (id: number) => request<ExportOut[]>("GET", `/api/clips/${id}/exports`),
  exportQueue: () => request<ExportOut[]>("GET", "/api/exports"),
  /** How fast the last exports went on this computer, newest first. */
  exportSpeed: () => request<S["ExportSpeed"][]>("GET", "/api/exports/speed"),
  exportJob: (id: number) => request<ExportOut>("GET", `/api/exports/${id}`),
  cancelExport: (id: number) => request<ExportOut>("POST", `/api/exports/${id}/cancel`),
  deleteExport: (id: number) => request<ExportOut[]>("DELETE", `/api/exports/${id}`),
  exportAll: (projectId: number, choice: ExportChoice) => request<ExportOut[]>("POST", `/api/projects/${projectId}/export-all`, choice),
  /** The next five seconds from `start`, small, made by the real export pipeline. */
  previewRender: (id: number, start: number, document: S["TimelineDoc"]) =>
    request<ExportOut>("POST", `/api/clips/${id}/preview-render`, { start, document }),
  cover: (id: number, t: number, title: string, document: S["TimelineDoc"], hideCaptions: boolean) =>
    request<ExportOut>("POST", `/api/clips/${id}/cover`, { t, title, document, hide_captions: hideCaptions }),
  captionsSrtUrl: (id: number) => `/api/clips/${id}/captions.srt`,
  // Templates, the brand kit and Apply to all.
  templates: () => request<TemplateOut[]>("GET", "/api/templates"),
  saveTemplate: (body: S["TemplateCreate"]) => request<TemplateOut>("POST", "/api/templates", body),
  renameTemplate: (id: number, name: string) => request<TemplateOut>("PUT", `/api/templates/${id}`, { name }),
  deleteTemplate: (id: number) => request<TemplateOut[]>("DELETE", `/api/templates/${id}`),
  applyTemplate: (id: number, clipId: number, document: S["TimelineDoc"], parts?: TemplatePart[]) =>
    request<S["DocumentOut"]>("POST", `/api/templates/${id}/apply`, { clip_id: clipId, document, parts: parts ?? null }),
  applyToAll: (projectId: number, body: S["ProjectApply"]) => request<ProjectApplyOut>("POST", `/api/projects/${projectId}/apply`, body),
  brandKit: () => request<BrandKitOut>("GET", "/api/brand-kit"),
  saveBrandKit: (colors: string[], fonts: string[]) => request<BrandKitOut>("PUT", "/api/brand-kit", { colors, fonts }),
  removeBrandLogo: () => request<BrandKitOut>("DELETE", "/api/brand-kit/logo"),
  watermark: () => request<WatermarkOut>("GET", "/api/watermark"),
  saveWatermark: (w: WatermarkSettings) => request<WatermarkOut>("PUT", "/api/watermark", w),
  brandFile: async (what: "font" | "logo", file: File): Promise<BrandKitOut> => {
    const res = await fetch(`/api/brand-kit/${what}?filename=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: file,
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(data?.detail?.title ? data.detail : toFriendly(new Error(res.statusText)), res.status);
    return data as BrandKitOut;
  },
  /** Import the brand logo or a brand font into a project (once), to use there. */
  brandToProject: (projectId: number, key: string) => request<AssetOut>("POST", "/api/brand-kit/use", { project_id: projectId, key }),
  settings: () => request<SettingsOut>("GET", "/api/settings"),
  about: () => request<AboutOut>("GET", "/api/about"),
  licenseText: (id: string) => request<S["LicenseOut"]>("GET", `/api/about/licenses/${encodeURIComponent(id)}`),
  saveSettings: (s: SettingsUpdate) => request<SettingsOut>("PUT", "/api/settings", s),
  saveKey: (key: string) => request<SettingsOut>("PUT", "/api/settings/api-key", { key }),
  deleteKey: () => request<SettingsOut>("DELETE", "/api/settings/api-key"),
  testKey: () => request<KeyTestResult>("POST", "/api/settings/test-key"),
  health: () => request<HealthReport>("GET", "/api/health"),
  fix: (id: string) => request<ActionResult>("POST", `/api/health/fix/${id}`),
  setup: () => request<SetupStatus>("GET", "/api/setup"),
  startSetup: () => request<SetupStatus>("POST", "/api/setup/start"),
  updateDownloader: () => request<ActionResult>("POST", "/api/tools/update-downloader"),
  openFolder: (which: "logs" | "data" | "projects") => request<ActionResult>("POST", `/api/tools/open-folder/${which}`),
  desktop: () => request<DesktopOut>("GET", "/api/desktop"),
  setAutostart: (enabled: boolean) => request<DesktopOut>("PUT", "/api/desktop/autostart", { enabled }),
  checkUpdate: () => request<DesktopOut>("POST", "/api/desktop/update/check"),
  installUpdate: () => request<DesktopOut>("POST", "/api/desktop/update/install"),
  pickFolder: (purpose: FolderPurpose) => request<S["PickOut"]>("POST", "/api/desktop/pick-folder", { purpose }),
  pickResult: (id: number) => request<S["PickResult"]>("GET", `/api/desktop/pick-folder/${id}`),
  bringOverStatus: () => request<BringOverOut>("GET", "/api/desktop/bring-over"),
  bringOver: (path: string) => request<BringOverOut>("POST", "/api/desktop/bring-over", { path }),
  moveData: (path: string) => request<DesktopOut>("POST", "/api/desktop/move", { path }),
  storage: () => request<StorageOut>("GET", "/api/storage"),
  cleanup: () => request<CleanupResult>("POST", "/api/storage/cleanup", { originals: true, temp: true }),
};

/** Import a video into a project's library, with progress (it is written to disk as it arrives, then checked
 * and given a light copy for the editor, which takes a moment for a long one). */
export function importVideo(projectId: number, file: File, onProgress: (fraction: number) => void): { promise: Promise<AssetOut>; abort: () => void } {
  return send<AssetOut>(`/api/assets/video?project_id=${projectId}&filename=${encodeURIComponent(file.name)}`, file, onProgress);
}

function send<T>(url: string, file: File, onProgress: (fraction: number) => void): { promise: Promise<T>; abort: () => void } {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<T>((resolve, reject) => {
    xhr.open("POST", url);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      try {
        const data = JSON.parse(xhr.responseText);
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new ApiError(data.detail && data.detail.title ? data.detail : toFriendly(new Error(xhr.statusText)), xhr.status));
      } catch {
        reject(new ApiError(toFriendly(new Error(xhr.statusText || "Upload failed")), xhr.status));
      }
    };
    xhr.onerror = () => reject(new ApiError(toFriendly(new Error("Failed to fetch")), 0));
    xhr.onabort = () => reject(new ApiError({ code: "cancelled", title: "Upload stopped.", message: "", action: "none", action_label: "", details: "" }, 0));
    xhr.send(file);
  });
  return { promise, abort: () => xhr.abort() };
}

/** Upload a file with progress. Resolves with the new project. */
export function uploadFile(
  file: File,
  options: ClipOptions,
  onProgress: (fraction: number) => void,
): { promise: Promise<ProjectDetail>; abort: () => void } {
  return send<ProjectDetail>(`/api/projects/upload?filename=${encodeURIComponent(file.name)}&options=${encodeURIComponent(JSON.stringify(options))}`, file, onProgress);
}

/** In the desktop app: open the system's folder picker and wait for the choice (null if cancelled). */
export async function chooseFolder(purpose: FolderPurpose): Promise<string | null> {
  const { id } = await api.pickFolder(purpose);
  for (;;) {
    await new Promise((r) => setTimeout(r, 400));
    const r = await api.pickResult(id);
    if (r.done) return r.path ?? null;
  }
}
