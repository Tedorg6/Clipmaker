"""Typed data shared by the API and the pipeline. Pipeline stages take and return these."""

from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Length = Literal["auto", "short", "medium", "long"]
Shape = Literal["9:16", "1:1", "4:5", "16:9"]
CaptionPreset = Literal["bold", "clean", "box", "pop", "karaoke", "typewriter", "minimal", "none"]
FramingMode = Literal["auto", "face", "center", "fit", "split", "manual"]
Count = Union[Literal["auto"], int]


class Out(BaseModel):
    """Base for data the API only sends. Fields with defaults are always present in responses."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


# --- transcript ----------------------------------------------------------------

class Word(Out):
    text: str
    start: float
    end: float
    prob: float = 1.0
    speaker: Optional[int] = None  # Speaker.id, once ClipMaker has told the voices apart


class Sentence(Out):
    id: int
    start: float
    end: float
    text: str
    first_word: int
    last_word: int  # inclusive
    speaker: Optional[int] = None  # who says most of it


class Speaker(Out):
    """A voice in the video: "Speaker 1", "Speaker 2"... until the person names it."""

    id: int  # 0, 1, 2... in the order they first speak
    name: str = ""  # empty: "Speaker {id + 1}"
    color: str = "#F59E0B"
    seconds: float = 0.0  # how long they talk in the whole video

    @property
    def label(self) -> str:
        return self.name or f"Speaker {self.id + 1}"


class Transcript(Out):
    language: str = ""
    model: str = ""
    duration: float = 0.0
    words: list[Word] = Field(default_factory=list)
    sentences: list[Sentence] = Field(default_factory=list)
    no_speech: bool = False
    # Who is speaking (brief section 6.1). `speakers_checked`: the voices were told apart (there may be only one).
    speakers: list[Speaker] = Field(default_factory=list)
    turns: list[tuple[float, float, int]] = Field(default_factory=list)  # (start, end, speaker id), source seconds
    speakers_checked: bool = False


# --- source information ------------------------------------------------------

class Chapter(Out):
    start: float
    end: float
    title: str = ""


class HeatPoint(Out):
    start: float
    end: float
    value: float


class VideoInfo(Out):
    """What we know about a link before downloading it (the preview card)."""

    url: str
    webpage_url: str = ""
    title: str = ""
    channel: str = ""
    duration: float = 0.0
    thumbnail: str = ""
    extractor: str = ""
    chapters: list[Chapter] = Field(default_factory=list)
    heatmap: list[HeatPoint] = Field(default_factory=list)
    is_live: bool = False


class MediaInfo(Out):
    """What ffprobe tells us about a video file."""

    duration: float
    width: int  # as displayed, after rotation
    height: int
    coded_width: int
    coded_height: int
    fps: float
    vfr: bool = False
    rotation: int = 0
    has_video: bool = True
    has_audio: bool = False
    audio_channels: int = 0
    sample_rate: int = 0
    is_hdr: bool = False
    color_transfer: str = ""
    vcodec: str = ""
    acodec: str = ""
    pix_fmt: str = ""
    size_bytes: int = 0


# --- options -----------------------------------------------------------------------

class CaptionStyle(BaseModel):
    preset: CaptionPreset = "bold"
    text_color: str = "#FFFFFF"
    highlight_color: str = "#FFD60A"
    keyword_color: str = "#4ADE80"
    size: float = Field(1.0, ge=0.6, le=1.6)
    position: Literal["low", "middle", "high"] = "low"
    uppercase: bool = True
    # The editor's own choices (the same fields as the timeline document's caption style).
    font: Optional[str] = None
    outline: Optional[float] = Field(None, ge=0, le=30)
    outline_color: str = "#000000"
    background: Optional[str] = None
    background_opacity: float = Field(0.75, ge=0, le=1)
    y: Optional[float] = Field(None, ge=0.05, le=1.0)
    words_per_group: Optional[int] = Field(None, ge=1, le=12)
    speaker_names: bool = False  # the speaker's name above their captions (when the voices were told apart)


def _on_wheel(v: int) -> int:
    from backend import config

    if v not in config.WHEEL_SECONDS:
        raise ValueError(f"{v} seconds is not one of the lengths on the wheel")
    return v


class AutoLength(BaseModel):
    """Clip length chosen per moment (20 to 60 seconds)."""

    mode: Literal["auto"] = "auto"


class TargetLength(BaseModel):
    """Clips of about this many seconds (80 to 120 % of it)."""

    mode: Literal["target"] = "target"
    seconds: int

    @field_validator("seconds")
    @classmethod
    def _check(cls, v: int) -> int:
        return _on_wheel(v)


class RangeLength(BaseModel):
    """Clips between two lengths."""

    mode: Literal["range"] = "range"
    min: int
    max: int

    @field_validator("min", "max")
    @classmethod
    def _check(cls, v: int) -> int:
        return _on_wheel(v)

    @model_validator(mode="after")
    def _ordered(self) -> "RangeLength":
        if self.max < self.min:
            raise ValueError("the longest length can't be shorter than the shortest")
        return self


ClipLength = Annotated[Union[AutoLength, TargetLength, RangeLength], Field(discriminator="mode")]


class ClipOptions(BaseModel):
    # The length wheel's choice. Older projects only have `length` (auto, short, medium, long).
    clip_length: Optional[ClipLength] = None
    length: Length = "auto"
    count: Count = "auto"
    shape: Shape = "9:16"
    caption_style: CaptionPreset = "bold"
    range_start: Optional[float] = None
    range_end: Optional[float] = None
    language: str = "auto"


# --- analysis ---------------------------------------------------------------------

class Signals(Out):
    step: float = 0.5
    loudness: list[float] = Field(default_factory=list)  # dB per step, -90 = silence
    jumps: list[float] = Field(default_factory=list)  # times of sudden loudness rises
    scene_cuts: list[float] = Field(default_factory=list)
    motion: list[float] = Field(default_factory=list)  # 0..1 per step
    pauses: list[tuple[float, float]] = Field(default_factory=list)
    speech_rate: list[float] = Field(default_factory=list)  # words/sec per sentence
    heatmap: list[HeatPoint] = Field(default_factory=list)
    chapters: list[Chapter] = Field(default_factory=list)


class Candidate(Out):
    start: float
    end: float
    first_sentence: int = -1
    last_sentence: int = -1
    title: str = ""
    reason: str = ""
    category: str = ""
    scores: dict[str, float] = Field(default_factory=dict)
    score: float = 0.0
    source: Literal["free", "ai", "visual"] = "free"
    why: Optional["Why"] = None

    @property
    def duration(self) -> float:
        return self.end - self.start


# --- framing ----------------------------------------------------------------------

class CropKey(Out):
    t: float  # seconds from clip start
    x: float  # crop window centre, in source pixels
    y: float


class CropSegment(Out):
    start: float  # seconds from clip start
    end: float
    layout: Literal["track", "fit", "split"]
    keys: list[CropKey] = Field(default_factory=list)
    keys_b: list[CropKey] = Field(default_factory=list)  # second person for split


class CropPlan(Out):
    src_w: int
    src_h: int
    crop_w: int
    crop_h: int
    clip_start: float = 0.0  # seconds into the video where the plan's time 0 is
    segments: list[CropSegment] = Field(default_factory=list)
    faces_found: bool = False


# --- errors -------------------------------------------------------------------------

class FriendlyError(Out):
    code: str
    title: str
    message: str = ""
    action: str = "none"
    action_label: str = ""
    details: str = ""


# --- API shapes ---------------------------------------------------------------------

class InspectRequest(BaseModel):
    url: str


class InspectResult(Out):
    ok: bool
    info: Optional[VideoInfo] = None
    error: Optional[FriendlyError] = None
    long_video: bool = False


class CreateProjectRequest(BaseModel):
    url: str
    options: ClipOptions = Field(default_factory=ClipOptions)


class RenameRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    rights: Optional[Literal["unset", "mine", "licensed", "not_mine"]] = None


class MoreRequest(BaseModel):
    count: int = Field(5, ge=1, le=15)


class LengthRequest(BaseModel):
    clip_length: ClipLength


class RefindRequest(BaseModel):
    clip_length: ClipLength
    count: Optional[Count] = None
    # In AI mode, finding clips again costs money: the page shows the cost and sends this once it's accepted.
    ai_cost_ok: bool = False


class LengthEstimate(Out):
    found: int  # good moments at this length, up to 15
    will_make: int  # how many Re-find would make with the video's clip count
    replaces: int  # clips that weren't edited, which Re-find replaces
    keeps: int  # edited clips, which stay
    min_seconds: float
    max_seconds: float


class JobOut(Out):
    id: int
    kind: str
    status: str
    stage: str
    progress: float
    stage_progress: float
    message: str
    eta_seconds: Optional[float] = None
    clip_id: Optional[int] = None


class ClipSpeaker(Out):
    id: int  # Speaker.id
    share: float  # of the clip's words


class WhyPart(Out):
    """One part of a clip's score, in plain words (brief section 6.3). The parts' points add up to the score."""

    key: str  # opening, energy, reaction, heatmap, completeness, exchange, punchline, learned, ai_hook... or a weak point
    label: str  # "Strong opening question", "Ends a little abruptly"
    detail: str = ""  # the words, or "at 0:18"
    points: float  # what it adds to the score (negative for a weak point)
    max_points: float = 0.0  # what it could add at most (0: a bonus or a weak point)
    kind: Literal["good", "weak", "info"] = "good"
    spans: list[tuple[float, float]] = Field(default_factory=list)  # source seconds of the words it is about


class Why(Out):
    total: float
    source: Literal["free", "ai", "visual"] = "free"
    parts: list[WhyPart] = Field(default_factory=list)
    capped: bool = False  # the parts add up to more than 100 or less than 0
    measured: bool = False  # the parts were measured afterwards; the total is the score the clip was given then
    learned: str = ""  # "Picked for you: you usually keep short funny stories."


Candidate.model_rebuild()


class ClipPostMark(Out):
    """Where a clip went out, or is going (for the clip card)."""
    platform: Literal["youtube", "instagram", "facebook", "tiktok"]
    state: str


class ClipOut(Out):
    id: int
    project_id: int
    rank: int
    title: str
    reason: str
    category: str
    scores: dict[str, float]
    score: float
    start: float
    end: float
    orig_start: float
    orig_end: float
    shape: Shape
    framing_mode: FramingMode
    manual_crop: Optional[dict[str, float]] = None
    crop_path: Optional[CropPlan] = None
    caption_style: CaptionStyle
    caption_words: dict[str, str] = Field(default_factory=dict)
    status: str
    error: Optional[FriendlyError] = None
    version: int
    video_url: Optional[str] = None
    download_url: Optional[str] = None
    srt_url: Optional[str] = None
    poster_url: Optional[str] = None
    file_name: Optional[str] = None
    draft: Optional[dict] = None
    speakers: list[ClipSpeaker] = Field(default_factory=list)  # who talks in it, most first
    why: Optional[Why] = None
    rating: int = 0  # thumbs: 1 up, -1 down, 0 none
    posts: list[ClipPostMark] = Field(default_factory=list)  # posted, or on the way


class ProjectSummary(Out):
    id: int
    source_type: str
    source_url: Optional[str] = None
    title: str
    channel: str
    duration: float
    thumbnail_url: Optional[str] = None
    status: str
    stage: str
    clip_count: int
    size_bytes: int
    created_at: float
    updated_at: float
    clip_posters: list[str] = Field(default_factory=list)  # first few finished clips, best first
    # Who owns the video (brief section 10.2): unset, mine, licensed or not_mine. Autopilot needs mine or licensed.
    rights: Literal["unset", "mine", "licensed", "not_mine"] = "unset"


class Notice(Out):
    """Something worth knowing about a finished video, with an optional button."""

    text: str
    action: str = "none"
    action_label: str = ""


class ProjectDetail(ProjectSummary):
    options: ClipOptions
    error: Optional[FriendlyError] = None
    notices: list[Notice] = Field(default_factory=list)
    clips: list[ClipOut] = Field(default_factory=list)
    job: Optional[JobOut] = None
    preview_url: Optional[str] = None
    waveform_url: Optional[str] = None
    strip_url: Optional[str] = None  # strip.json; its sheets are next to it
    thumb_url: Optional[str] = None
    has_source: bool = False
    has_transcript: bool = False
    no_speech: bool = False
    media: Optional[MediaInfo] = None
    speakers: list[Speaker] = Field(default_factory=list)
    speakers_checked: bool = False


class ClipEdit(BaseModel):
    """Fields the editor can change. Missing fields are left alone."""

    title: Optional[str] = Field(None, max_length=120)
    start: Optional[float] = None
    end: Optional[float] = None
    shape: Optional[Shape] = None
    framing_mode: Optional[FramingMode] = None
    manual_crop: Optional[dict[str, float]] = None
    caption_style: Optional[CaptionStyle] = None
    caption_words: Optional[dict[str, str]] = None
    draft: Optional[dict] = None
    clear_draft: bool = False


class FramingPreviewRequest(BaseModel):
    start: float
    end: float
    shape: Shape = "9:16"
    framing_mode: FramingMode = "auto"
    manual_crop: Optional[dict[str, float]] = None
    asset_id: Optional[int] = None  # an imported video's library id; empty: the project's own video


class WindowWord(Out):
    i: int  # index in the whole transcript (caption edits use it)
    text: str
    start: float
    end: float
    speaker: Optional[int] = None


class TranscriptWindow(Out):
    language: str
    words: list[WindowWord]
    sentence_starts: list[float]
    sentence_ends: list[float]
    speakers: list[Speaker] = Field(default_factory=list)  # empty: not told apart, or only one voice


class SpeakerRename(BaseModel):
    name: str = Field("", max_length=40)


class CaptionLayoutRequest(BaseModel):
    start: float
    end: float
    shape: Shape = "9:16"
    caption_style: CaptionStyle = Field(default_factory=CaptionStyle)
    caption_words: dict[str, str] = Field(default_factory=dict)


class CaptionLine(Out):
    words: list[int]  # word indexes into the transcript


class CaptionLabel(Out):
    """The speaker's name above a caption (brief section 6.1)."""

    text: str
    color: str  # the voice's colour
    x: float  # centre, canvas pixels
    y: float  # bottom of the name, canvas pixels
    size: int  # ASS font size


class CaptionGroup(Out):
    start: float  # clip-relative seconds
    end: float
    lines: list[CaptionLine]
    word_times: list[tuple[int, float, float]]  # (word index, start, end) clip-relative
    font_size: int
    speaker: Optional[int] = None
    label: Optional[CaptionLabel] = None


class CaptionEmoji(Out):
    """An emoji above a caption, from its word on: a picture, in the preview and the export."""

    word: int  # timeline word number
    char: str
    cp: str  # served from /api/emoji/<cp>
    x: float  # centre, canvas pixels
    y: float
    size: float
    start: float
    end: float


class CaptionLook(Out):
    """How the captions are drawn, beyond the layout (the preview draws from this, not its own copy)."""

    mode: Literal["highlight", "karaoke", "typewriter"] = "highlight"
    outline: float = 0.0  # pixels on the canvas
    outline_color: str = "#000000"
    shadow: float = 0.0
    box: bool = False
    box_color: str = "#000000"
    box_opacity: float = 0.75
    pop: int = 100  # % size of the spoken word


class CaptionLayout(Out):
    width: int
    height: int
    font_family: str
    font_file: str  # served from /fonts/<font_file>; an imported font from /api/assets/<id>/file
    font_size: int  # ASS font size; CSS font-size = font_size * em_scale
    font_bold: bool = False  # asked for as bold in the ASS file (libass picks that face of the family)
    em_scale: float
    ascent: float = 0.8  # baseline position within a line (share of the line height)
    margin_v: int
    margin_l: int
    margin_r: int
    alignment: int  # ASS numpad alignment: 2 bottom, 5 middle, 8 top (all centred)
    rtl: bool = False
    groups: list[CaptionGroup]
    texts: dict[str, str]  # word index -> display text
    look: CaptionLook = Field(default_factory=CaptionLook)
    font_asset: Optional[str] = None  # set: the captions use this imported font
    emoji: list[CaptionEmoji] = Field(default_factory=list)
    sources: dict[str, int] = Field(default_factory=dict)  # timeline word number -> word number in the transcript
    keywords: list[int] = Field(default_factory=list)  # timeline word numbers drawn in the keyword colour


class LicenseOut(Out):
    name: str
    text: str


class AboutPartOut(Out):
    name: str
    version: str = ""
    use: str = ""  # what ClipMaker uses it for
    license: str
    source: str  # "Comes with ClipMaker", "Downloaded the first time it's needed" or "Made for ClipMaker"
    license_id: Optional[str] = None  # GET /api/about/licenses/{license_id} gives the text


class AboutGroupOut(Out):
    title: str
    note: str = ""
    parts: list[AboutPartOut]


class AboutOut(Out):
    version: str
    groups: list[AboutGroupOut]


class SettingsOut(Out):
    picking_mode: Literal["free", "ai"]
    ai_model: str
    ai_models: list[dict]
    ai_prices_checked: str
    ai_cost_confirmed: bool
    ai_budget: float
    has_api_key: bool
    key_storage: str
    speech_quality: str
    speech_models: list[dict]
    language: str
    video_quality: Literal["1080", "2160"]
    projects_dir: str
    keep_originals_days: int
    hardware_encoder: bool
    default_options: ClipOptions
    notify_when_done: bool
    hook_new_clips: bool
    find_speakers: bool
    learn_from_me: bool
    data_dir: str
    logs_dir: str


class SettingsUpdate(BaseModel):
    picking_mode: Optional[Literal["free", "ai"]] = None
    ai_model: Optional[str] = None
    ai_cost_confirmed: Optional[bool] = None
    ai_budget: Optional[float] = Field(None, ge=0, le=1000)
    speech_quality: Optional[Literal["fast", "balanced", "best"]] = None
    language: Optional[str] = None
    video_quality: Optional[Literal["1080", "2160"]] = None
    projects_dir: Optional[str] = None
    keep_originals_days: Optional[int] = Field(None, ge=0, le=3650)
    hardware_encoder: Optional[bool] = None
    default_options: Optional[ClipOptions] = None
    notify_when_done: Optional[bool] = None
    hook_new_clips: Optional[bool] = None
    find_speakers: Optional[bool] = None
    learn_from_me: Optional[bool] = None


class ApiKeyRequest(BaseModel):
    key: str = Field(min_length=10, max_length=400)


class KeyTestResult(Out):
    ok: bool
    message: str


class HealthItem(Out):
    id: str
    label: str
    ok: bool
    message: str
    fix: Optional[str] = None  # fix id when an automatic fix exists
    fix_label: Optional[str] = None
    optional: bool = False


class HealthReport(Out):
    ok: bool
    items: list[HealthItem]


class SetupItem(Out):
    id: str
    label: str
    size_mb: float
    status: Literal["waiting", "downloading", "done", "failed"]
    progress: float = 0.0
    message: str = ""


class SetupStatus(Out):
    ready: bool
    running: bool
    items: list[SetupItem]


class StorageOut(Out):
    total_bytes: int
    originals_bytes: int
    clips_bytes: int
    working_bytes: int  # preview copies, sound, transcripts and other files the editor uses
    models_bytes: int  # the listening models
    freeable_bytes: int  # what "Free up space" would delete: originals of finished videos and leftovers
    free_bytes: int
    projects_dir: str


class CleanupRequest(BaseModel):
    originals: bool = True
    temp: bool = True


class CleanupResult(Out):
    freed_bytes: int


class CostEstimate(Out):
    model: str
    input_tokens: int
    output_tokens: int
    dollars: float
    prices_checked: str
    needs_confirmation: bool


class ActionResult(Out):
    ok: bool
    message: str = ""
