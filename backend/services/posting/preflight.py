"""Pre-flight (brief section 8.2): everything checked before a clip is posted or queued, as a list of passes and
problems. A problem that ClipMaker can put right by itself has a Fix.

Problems ("fail") stop Post now; warnings don't. A source not marked "mine or licensed" is a warning here (the brief:
required for Autopilot, warned about otherwise).
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Optional

from backend import db
from backend.services import platforms
from backend.services.posting import store
from backend.services.posting.media import BLANK_LUMA, LOUDNESS_RANGE, LOUDNESS_TARGET, Measured, hamming, similarity
from backend.timeline.document import CaptionsTrack, OverlayTrack, TextItem, TimelineDoc

DAY = 86400.0
FRAME_MATCH_BITS = 10  # five frames, average difference at most 10 of 64 bits: the same video
WORDS_MATCH = 0.8  # share of three-word runs in common: the same clip


@dataclass
class Check:
    id: str
    label: str
    state: str  # ok | warn | fail | info | wait
    detail: str
    fix: Optional[str] = None  # what the Fix button does (see posting.fix)
    fix_label: str = ""


@dataclass
class Text:
    """The post text exactly as it would be sent."""
    title: str
    caption: str  # the words and the hashtags
    words_only: str
    hashtags: list[str]


def text_of(conn, clip_id: int, pid: str) -> Optional[Text]:
    from backend.pipeline import post_text

    row = conn.execute("SELECT * FROM post_texts WHERE clip_id=? AND platform=?", (clip_id, pid)).fetchone()
    if row is None:
        return None
    tags = db.loads(row["hashtags"], [])
    return Text(title=row["title"] if platforms.has_title(pid) else "",
                caption=post_text.post_caption(row["caption"], tags), words_only=row["caption"],
                hashtags=[t["tag"] for t in tags])


def _limit(pid: str, part: str, key: str = "video") -> Optional[float]:
    section = platforms.platform(pid).get(key, {})
    v = (section.get(part) or {}).get("value")
    return None if v is None else float(v)


def _mb(n: float) -> str:
    return f"{n / 1_000_000:.0f} MB" if n < 1_000_000_000 else f"{n / 1_000_000_000:.1f} GB"


def _when(ts: float) -> str:
    t = time.localtime(ts)
    return f"{time.strftime('%b', t)} {t.tm_mday}"


# --- the file ----------------------------------------------------------------------------------------------------

def file_checks(pid: str, m: Measured) -> list[Check]:
    name = platforms.name(pid)
    out: list[Check] = []
    lo, hi = _limit(pid, "min_seconds"), _limit(pid, "max_seconds")
    secs = f"{m.duration:.1f} seconds"
    if lo and m.duration < lo:
        out.append(Check("length", "Length", "fail", f"{secs}; {name} needs at least {lo:.0f}. Make the clip longer in the editor."))
    elif hi and m.duration > hi:
        if pid == "youtube":
            out.append(Check("length", "Length", "warn", f"{secs}: longer than {hi:.0f} seconds, so YouTube treats it as a "
                             "normal video, not a Short."))
        else:
            out.append(Check("length", "Length", "fail", f"{secs}; {name} allows at most {hi:.0f}. Make the clip shorter in the editor."))
    else:
        out.append(Check("length", "Length", "ok", secs + "."))

    problems = []
    for part, v, word in (("min_width", m.width, "wide"), ("min_height", m.height, "tall")):
        need = _limit(pid, part)
        if need and v < need:
            problems.append(f"at least {need:.0f} pixels {word}")
    for part, v, word in (("max_width", m.width, "wide"), ("max_height", m.height, "tall")):
        most = _limit(pid, part)
        if most and v > most:
            problems.append(f"at most {most:.0f} pixels {word}")
    size = f"{m.width} x {m.height}"
    out.append(Check("resolution", "Picture size", "fail", f"{size}; {name} needs " + " and ".join(problems) + ".", "size",
                     "Resize") if problems else Check("resolution", "Picture size", "ok", size + "."))

    lo_f, hi_f = _limit(pid, "min_fps"), _limit(pid, "max_fps")
    rate = f"{m.fps:g} frames a second"
    if (lo_f and m.fps < lo_f - 0.05) or (hi_f and m.fps > hi_f + 0.05):
        rng = f"{lo_f:.0f} to {hi_f:.0f}" if lo_f and hi_f else f"up to {hi_f:.0f}" if hi_f else f"at least {lo_f:.0f}"
        out.append(Check("fps", "Frame rate", "fail", f"{rate}; {name} takes {rng}.", "fps", "Change to 30"))
    elif m.vfr and pid == "facebook":
        out.append(Check("fps", "Frame rate", "fail", f"{rate}, but it varies; Facebook needs a fixed frame rate.", "fps", "Make it fixed"))
    else:
        out.append(Check("fps", "Frame rate", "ok", rate + "."))

    most_b = _limit(pid, "max_bytes")
    if most_b and m.size_bytes > most_b:
        out.append(Check("file_size", "File size", "fail", f"{_mb(m.size_bytes)}; {name} takes up to {_mb(most_b)}.", "bitrate",
                         "Make it smaller"))
    else:
        out.append(Check("file_size", "File size", "ok", _mb(m.size_bytes) + "."))
    most_r = _limit(pid, "max_bitrate")
    if most_r and m.bitrate > most_r:
        out.append(Check("bitrate", "Bitrate", "fail", f"{m.bitrate / 1e6:.1f} Mbps; {name} takes up to {most_r / 1e6:.0f} Mbps.",
                         "bitrate", "Lower it"))
    elif most_r:
        out.append(Check("bitrate", "Bitrate", "ok", f"{m.bitrate / 1e6:.1f} Mbps."))

    out.append(Check("sdr", "Colours", "fail", "The video is in HDR; platforms show HDR Shorts and Reels unevenly.", "sdr",
                     "Convert to normal colours") if m.hdr else Check("sdr", "Colours", "ok", "Normal (SDR) colours."))
    if not m.has_audio:
        out.append(Check("audio", "Sound", "warn", "The video has no sound."))
    else:
        out.append(Check("audio", "Sound", "ok", "The video has sound."))
        if m.loudness is None:
            out.append(Check("loudness", "Loudness", "warn", "The sound is silent or couldn't be measured."))
        elif abs(m.loudness - LOUDNESS_TARGET) > LOUDNESS_RANGE:
            out.append(Check("loudness", "Loudness", "warn", f"{m.loudness:g} LUFS; ClipMaker aims for {LOUDNESS_TARGET:g}, "
                             "as loud as most Shorts and Reels.", "loudness", "Even it out"))
        else:
            out.append(Check("loudness", "Loudness", "ok", f"{m.loudness:g} LUFS, near the {LOUDNESS_TARGET:g} target."))
    blank = m.first_frame_luma is not None and (m.first_frame_luma < BLANK_LUMA or m.first_frame_flat)
    out.append(Check("first_frame", "First frame", "warn", "The first frame is black or blank, and platforms often show it "
                     "before the video plays.", "first_frame", "Start at the picture") if blank
               else Check("first_frame", "First frame", "ok", "The first frame shows the picture."))
    return out


# --- the edit --------------------------------------------------------------------------------------------------------

def safe_area_problems(doc: TimelineDoc) -> list[str]:
    """What sits where the platforms' buttons and text go (the margin in platforms.json)."""
    safe = platforms.load()["safe_area"]
    top, bottom, left, right = safe["top"], 1 - safe["bottom"], safe["left"], 1 - safe["right"]
    out: list[str] = []
    for t in doc.tracks:
        if isinstance(t, CaptionsTrack) and not t.hidden and t.style.preset != "none":
            y = t.style.y
            if y is not None and y > bottom + 0.005:
                out.append("the captions are low enough to sit under the buttons and the account name")
        if isinstance(t, OverlayTrack) and not t.hidden and t.id != "watermark-track":
            for it in t.items:
                if isinstance(it, TextItem):
                    x, y = it.transform.x, it.transform.y
                    if not (top - 0.005 <= y <= bottom + 0.005 and left - 0.005 <= x <= right + 0.005):
                        out.append(f'the text "{it.text[:30]}" is near the edge, where the platform draws its buttons')
    return out


def edit_checks(doc: TimelineDoc) -> list[Check]:
    problems = safe_area_problems(doc)
    if problems:
        return [Check("safe_area", "Safe area", "warn", problems[0][0].upper() + problems[0][1:] + ".", "safe_area",
                      "Move it in")]
    return [Check("safe_area", "Safe area", "ok", "Captions and text stay clear of the platform's buttons.")]


# --- the text --------------------------------------------------------------------------------------------------------

def text_checks(pid: str, text: Optional[Text]) -> list[Check]:
    if text is None:
        return [Check("text", "Post text", "fail", "There's no post text yet. Write or suggest it above.")]
    out: list[Check] = []
    name = platforms.name(pid)
    tl = platforms.text_limit(pid, "title")
    if tl:
        n = platforms.measure(text.title, tl.get("count", "chars"))
        if not text.title.strip():
            out.append(Check("title", "Title", "fail", f"{name} needs a title."))
        elif "<" in text.title or ">" in text.title:
            out.append(Check("title", "Title", "fail", "YouTube doesn't allow < or > in titles.", "title", "Take them out"))
        elif n > tl["value"]:
            out.append(Check("title", "Title", "fail", f"{n} characters; the most is {tl['value']}.", "title", "Shorten it"))
        else:
            out.append(Check("title", "Title", "ok", f"{n} of {tl['value']} characters."))
    cl = platforms.text_limit(pid, "caption")
    unit = "bytes" if cl.get("count") == "bytes" else "characters"
    n = platforms.measure(text.caption, cl.get("count", "chars"))
    label = cl.get("label") or "Caption"
    if pid == "youtube" and ("<" in text.caption or ">" in text.caption):
        out.append(Check("caption", label, "fail", "YouTube doesn't allow < or > in descriptions.", "caption", "Take them out"))
    elif n > cl["value"]:
        out.append(Check("caption", label, "fail", f"{n} {unit} with the hashtags; the most is {cl['value']}.", "caption",
                         "Shorten it"))
    else:
        out.append(Check("caption", label, "ok", f"{n} of {cl['value']} {unit}, hashtags included."))
    most, _ = platforms.hashtag_room(pid)
    k = len(text.hashtags)
    if most is not None and k > most:
        out.append(Check("hashtags", "Hashtags", "fail", f"{k} hashtags; {name} allows {most}.", "hashtags",
                         f"Keep the first {most}"))
    else:
        out.append(Check("hashtags", "Hashtags", "ok", f"{k} hashtag{'s' if k != 1 else ''}" +
                         (f" of {most} allowed." if most is not None else ".")))
    return out


# --- the rest ------------------------------------------------------------------------------------------------------

RIGHTS_WORDS = {"mine": "Marked as yours.", "licensed": "Marked as licensed to you."}


def rights_check(rights: str, required: bool = False) -> Check:
    """A warning for Post now; a failing check (`required`) for a post that goes out from the plan, which is sent
    when nobody is pressing a button (brief 10.2: Autopilot posts only from videos marked as yours or licensed)."""
    if rights in RIGHTS_WORDS:
        return Check("rights", "Rights", "ok", RIGHTS_WORDS[rights])
    state = "fail" if required else "warn"
    if rights == "not_mine":
        return Check("rights", "Rights", state, "You said this video isn't yours. Posting other people's videos without "
                     "permission can get your account penalized or removed, so ClipMaker never posts it from the plan.")
    if required:
        return Check("rights", "Rights", state, "Say who owns this video on the video's page (mine, or licensed to me). "
                     "ClipMaker only posts from the plan when it's marked as yours or licensed to you.")
    return Check("rights", "Rights", state, "Say who owns this video on the video's page (mine, or licensed to me). "
                 "Posting other people's videos without permission can get your account penalized or removed, and "
                 "Autopilot only posts videos marked as yours.")


def duplicates(conn, post: dict, file_hash: Optional[str], frame_hash: Optional[str], words: str) -> Optional[Check]:
    """A post of the same clip, the same file, a video that looks the same or says the same words, already out
    there (or on its way) on this platform."""
    name = platforms.name(post["platform"])
    marks = ",".join("?" for _ in store.BLOCKING)
    rows = [dict(r) for r in conn.execute(
        f"SELECT * FROM posts WHERE platform=? AND id != ? AND state IN ({marks}) ORDER BY id DESC",
        (post["platform"], post["id"], *store.BLOCKING))]
    for r in rows:
        when = _when(r["planned_at"] if r["state"] == "planned" else (r["posted_at"] or r["started_at"] or r["created_at"]))
        what = ("is already on its way to" if r["state"] in store.IN_FLIGHT else "is already planned for"
                if r["state"] == "planned" else "was already posted to")
        if r["clip_id"] == post["clip_id"] and r["clip_id"] is not None:
            return Check("duplicate", "Not posted before", "fail", f"This clip {what} {name} ({when}).")
        if file_hash and r["file_hash"] == file_hash:
            return Check("duplicate", "Not posted before", "fail", f"This exact video {what} {name} ({when}).")
        if frame_hash and r["frame_hash"]:
            a, b = frame_hash.split(), r["frame_hash"].split()
            pairs = [(x, y) for x, y in zip(a, b) if x != "-" and y != "-"]
            if len(pairs) >= 3 and sum(hamming(x, y) for x, y in pairs) / len(pairs) <= FRAME_MATCH_BITS:
                return Check("duplicate", "Not posted before", "fail", f"A video that looks the same {what} {name} ({when}).")
        if words and r["words"] and similarity(words, r["words"]) >= WORDS_MATCH:
            return Check("duplicate", "Not posted before", "fail", f"A clip with the same words {what} {name} ({when}).")
    return None


DISCLOSURES = {
    "youtube": [("made_for_kids", "Made for kids"), ("synthetic", "Altered or synthetic content"),
                ("paid", "Paid promotion")],
    "instagram": [("paid", "Paid partnership"), ("synthetic", "AI-made or altered")],
    "facebook": [("paid", "Paid partnership"), ("synthetic", "AI-made or altered")],
    "tiktok": [("branded", "Branded content (paid)"), ("own_brand", "Promotes your own business"),
               ("synthetic", "AI-generated")],
}


def disclosure_check(pid: str, options: dict) -> Check:
    answered = db.get_setting("disclosures_confirmed") or {}
    if options.get("disclosures_confirmed") or answered.get(pid):
        yes = [label for key, label in DISCLOSURES[pid] if (options.get("disclosures") or {}).get(key)]
        return Check("disclosures", "Disclosures", "ok", ("Marked: " + ", ".join(yes) + ".") if yes else "None apply.")
    return Check("disclosures", "Disclosures", "fail", "Answer the disclosure questions. They start at No; "
                 "confirm them the first time you post here.")


def posts_left(conn, pid: str) -> Check:
    """How many more posts fit in the platform's limit, counting ClipMaker's own posts of the last 24 hours."""
    since = db.now() - DAY
    marks = ",".join("?" for _ in store.OUT_THERE + store.IN_FLIGHT)
    used = conn.execute(f"SELECT COUNT(*) FROM posts WHERE platform=? AND COALESCE(started_at, created_at) > ?"
                        f" AND state IN ({marks}) AND state != 'posted_manual'", (pid, since, *store.OUT_THERE, *store.IN_FLIGHT)).fetchone()[0]
    most = platforms.platform(pid)["posts_per_day"].get("value")
    if pid == "instagram":
        rec = conn.execute("SELECT last_check FROM accounts WHERE platform='instagram'").fetchone()
        live = next((c for c in db.loads(rec["last_check"] if rec else None, []) or [] if c.get("id") == "limit"), None)
        detail = (live["detail"] + " " if live else "") + "ClipMaker reads the live number again just before posting."
        return Check("limit", "Posts left today", "info", detail)
    if pid == "tiktok":
        return Check("limit", "Posts left today", "info", "TikTok lets each account keep at most 5 unposted drafts a day.")
    if most is None:
        return Check("limit", "Posts left today", "info", "No daily limit is documented.")
    left = int(most) - used
    if left <= 0:
        return Check("limit", "Posts left today", "fail", f"ClipMaker has made {used} posts here in the last 24 hours, "
                     f"the most {platforms.name(pid)} allows ({int(most)}).")
    return Check("limit", "Posts left today", "ok", f"{left} of {int(most)} left in the last 24 hours.")


def as_dicts(checks: list[Check]) -> list[dict]:
    return [asdict(c) for c in checks]


def blocking(checks: list[dict]) -> list[dict]:
    return [c for c in checks if c["state"] in ("fail", "wait")]
