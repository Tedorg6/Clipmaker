"""Exports from the editor (brief section 5.7): a queue that runs in the background while you keep editing.

Each export renders the edit as it was when it was asked for (a copy is kept with it, and a restore point is
made), in the shape, frame rate and quality chosen, and is kept as a version of the clip: the newest one is
also the clip's file on the results page, and older ones stay downloadable until you delete them.

The same pipeline also makes quick previews (five seconds from the playhead, small) and cover pictures (one
frame, optionally with a title), so both show exactly what the export will look like.

Exports run one at a time in the worker's "exports" lane. Previews and covers have their own lane, so a quick
look never waits behind a long export.
"""

from __future__ import annotations

import dataclasses
import logging
import shutil
import time
import traceback
from glob import escape as glob_escape
from pathlib import Path
from typing import Callable, Optional

from backend import config, db
from backend.errors import Cancelled, ClipMakerError, friendly
from backend.services import ffmpeg, notify, proc, storage
from backend.timeline import compiler, translation
from backend.timeline.document import OverlayTrack, Shadow, Stroke, TextItem, TextStyle, TimelineDoc, Transform

log = logging.getLogger(__name__)

# key -> (label, width, height)
PRESETS: dict[str, tuple[str, int, int]] = {
    "vertical": ("TikTok, Reels and Shorts", 1080, 1920),
    "square": ("Square", 1080, 1080),
    "portrait": ("Portrait", 1080, 1350),
    "landscape": ("Landscape", 1920, 1080),
}
OWN = "own"  # keep each clip's own shape (Export all clips)
QUALITIES = ("draft", "standard", "high")
QUALITY_LABELS = {"draft": "Draft", "standard": "Standard", "high": "High"}
FRAME_RATES = ("source", "30", "60")
DRAFT_SHORT_SIDE = 720
PREVIEW_SHORT_SIDE = 540
PREVIEW_SECONDS = 5.0
HIGH_AUDIO = "256k"

EXPORT_KINDS = ("export", "post")  # post: the file made for one platform (backend/services/posting/media.py)
QUICK_KINDS = ("preview", "cover", "still", "post_cover")  # still: a small picture (Apply to all shows three first);
# post_cover: the cover picture of one post (kept with the post, never tidied away)
ACTIVE = ("queued", "running")

# Draft: fast. Standard: the full settings of the first brief (the hardware encoder when it's on and works).
# High: libx264 with a slower preset and more bits, for the best picture per byte.
DRAFT_X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-profile:v", "high"]
HIGH_X264 = ["-c:v", "libx264", "-preset", "slow", "-crf", "17", "-profile:v", "high"]
PREVIEW_X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26"]

# What one second of video costs before anything has been measured on this computer, for the canvas at
# 1080 x 1920 and 30 frames a second: seconds of work, and bits per pixel per frame of the file.
REF_PIXELS_PER_SECOND = 1080 * 1920 * 30
FIRST_GUESS_SPEED = {"draft": 0.9, "standard": 1.8, "high": 3.4}
QUALITY_COST = {"draft": 0.5, "standard": 1.0, "high": 1.9}  # compared with the clip renders, if those are known
FIRST_GUESS_BPP = {"draft": 0.07, "standard": 0.085, "high": 0.13}
AUDIO_BITS = {"draft": 192_000, "standard": 192_000, "high": 256_000}


# --- shapes, sizes, frame rates -----------------------------------------------------------------------------


def preset_of(width: int, height: int) -> Optional[str]:
    for key, (_, w, h) in PRESETS.items():
        if w * height == h * width:
            return key
    return None


def even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def scaled_to(width: int, height: int, short_side: int) -> tuple[int, int]:
    """The size with its short side at `short_side` (never bigger than it was), both even."""
    k = min(1.0, short_side / min(width, height))
    return even(width * k), even(height * k)


def frame_rate(doc: TimelineDoc, media, choice: str) -> float:
    if choice == "30":
        return 30.0
    if choice == "60":
        return 60.0
    first = doc.main().items[0] if doc.main().items else None
    if first is not None and first.asset_id == "src" and media is not None:
        return compiler.source_fps(media)
    return doc.canvas.fps


def shaped(doc: TimelineDoc, preset: str, fps: str, media) -> TimelineDoc:
    """A copy of the document in the chosen shape and frame rate. Everything else on the canvas is placed
    by fractions of its size, so changing the size is all a shape change needs (as in the editor)."""
    out = doc.model_copy(deep=True)
    if preset in PRESETS:
        _, out.canvas.width, out.canvas.height = PRESETS[preset]
    out.canvas.fps = frame_rate(doc, media, fps)
    return out


def output_size(doc: TimelineDoc, quality: str) -> tuple[int, int]:
    if quality == "draft":
        return scaled_to(doc.canvas.width, doc.canvas.height, DRAFT_SHORT_SIDE)
    return doc.canvas.width, doc.canvas.height


def encoder_attempts(quality: str) -> list[list[str]]:
    from backend.pipeline import render

    use_hw = bool(db.get_setting("hardware_encoder")) and ffmpeg.hardware_encoder() is not None
    if quality == "high":
        return [HIGH_X264]
    if quality == "draft":
        return [render._encoder_args(True), DRAFT_X264] if use_hw else [DRAFT_X264]
    return [render._encoder_args(True), render._encoder_args(False)] if use_hw else [render._encoder_args(False)]


def planned_encoder(quality: str) -> str:
    attempts = encoder_attempts(quality)
    first = attempts[0]
    return first[first.index("-c:v") + 1]


# --- estimates ----------------------------------------------------------------------------------------------


@dataclasses.dataclass
class Estimate:
    seconds: float
    bytes: int
    measured: bool  # from exports on this computer (otherwise a first guess)
    width: int
    height: int
    fps: float
    encoder: str


def _sizes() -> dict[str, list[float]]:
    return db.get_setting("export_sizes") or {}


def remember_size(quality: str, bytes_: int, seconds: float, width: int, height: int, fps: float) -> None:
    """Bits per pixel per frame of a finished export (the last seven of each quality are kept)."""
    pixels = width * height * fps * seconds
    if pixels <= 0 or bytes_ <= 0:
        return
    audio = AUDIO_BITS[quality] * seconds / 8
    bpp = max(0.005, (bytes_ - audio) * 8 / pixels)
    sizes = _sizes()
    sizes[quality] = ([*sizes.get(quality, []), round(bpp, 5)])[-7:]
    db.set_setting("export_sizes", sizes)


def _median(values: list[float]) -> float:
    v = sorted(values)
    return v[len(v) // 2]


def estimate(doc: TimelineDoc, quality: str) -> Estimate:
    """How long an export of `doc` (already in its export shape and frame rate) will take on this computer, and
    how big the file will be. Exact once a few exports of that quality have been measured."""
    seconds = doc.duration
    work = seconds * doc.canvas.width * doc.canvas.height * doc.canvas.fps / REF_PIXELS_PER_SECOND
    speed = db.speed_factor(f"export-{quality}")
    measured = speed is not None
    if speed is None:
        renders = db.speed_factor("clips")  # the clip renders also frame the shots, so they're a little slower
        speed = renders * QUALITY_COST[quality] if renders else FIRST_GUESS_SPEED[quality]
    w, h = output_size(doc, quality)
    known = _sizes().get(quality)
    bpp = _median(known) if known else FIRST_GUESS_BPP[quality]
    size = seconds * (w * h * doc.canvas.fps * bpp + AUDIO_BITS[quality]) / 8
    return Estimate(seconds=round(max(1.0, speed * work), 1), bytes=int(size), measured=measured and bool(known),
                    width=w, height=h, fps=doc.canvas.fps, encoder=planned_encoder(quality))


# --- the queue ----------------------------------------------------------------------------------------------


def request(conn, clip_id: int, kind: str, doc: TimelineDoc, preset: str = OWN, quality: str = "standard",
            fps: str = "source", params: Optional[dict] = None) -> int:
    """Queue an export of `doc` (the document is kept with it, so editing can go on)."""
    version = 0
    if kind == "export":
        row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM exports WHERE clip_id=? AND kind='export'",
                           (clip_id,)).fetchone()
        version = int(row[0]) + 1
    cur = conn.execute(
        "INSERT INTO exports(clip_id, kind, preset, quality, fps, version, document, params, status, progress, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,'queued',0,?)",
        (clip_id, kind, preset, quality, fps, version, doc.model_dump_json(by_alias=True), db.dumps(params or {}), db.now()),
    )
    return int(cur.lastrowid)


def claim(kinds: tuple[str, ...]) -> Optional[dict]:
    marks = ",".join("?" for _ in kinds)
    with db.db() as conn:
        row = conn.execute(
            f"UPDATE exports SET status='running', started_at=?, progress=0 WHERE id = ("
            f"SELECT id FROM exports WHERE status='queued' AND kind IN ({marks}) ORDER BY id LIMIT 1) RETURNING *",
            (db.now(), *kinds),
        ).fetchone()
        return dict(row) if row else None


def resume_interrupted() -> None:
    """When the worker starts: exports that were cut off start again from the beginning; previews and covers
    were for a moment that has passed, so they're dropped."""
    with db.db() as conn:
        conn.execute("UPDATE exports SET status='queued', progress=0, started_at=NULL WHERE status='running'"
                     " AND kind IN ('export','post')")
        err = db.dumps(friendly("interrupted").model_dump())
        conn.execute("UPDATE exports SET status='failed', error=?, finished_at=? WHERE status IN ('queued','running')"
                     " AND kind NOT IN ('export','post')", (err, db.now()))
    for pdir in storage.project_dirs():
        shutil.rmtree(pdir / "exports" / ".work", ignore_errors=True)


def cancel(conn, export_id: int) -> None:
    conn.execute("UPDATE exports SET cancel_requested=1 WHERE id=? AND status IN ('queued','running')", (export_id,))
    conn.execute("UPDATE exports SET status='cancelled', finished_at=? WHERE id=? AND status='queued'", (db.now(), export_id))


def cancel_token(export_id: int) -> proc.CancelToken:
    def probe() -> bool:
        with db.db() as conn:
            row = conn.execute("SELECT cancel_requested FROM exports WHERE id=?", (export_id,)).fetchone()
        return row is None or bool(row["cancel_requested"])

    return proc.CancelToken(probe)


def folder(pdir: Path, clip_id: int) -> Path:
    return pdir / "exports" / f"clip{clip_id}"


def remove_files(row: dict) -> None:
    for key in ("path", "srt_path"):
        if row.get(key):
            Path(row[key]).unlink(missing_ok=True)
    if row.get("path") and str(row["path"]).endswith(".mp4"):
        video = Path(row["path"])
        video.with_suffix(".jpg").unlink(missing_ok=True)
        for second in video.parent.glob(f"{glob_escape(video.stem)}.*.srt"):  # a second caption language
            second.unlink(missing_ok=True)


class _Progress:
    """Writes progress to the row now and then (not on every ffmpeg line)."""

    def __init__(self, export_id: int):
        self.id = export_id
        self.last = 0.0
        self.when = 0.0

    def __call__(self, frac: float) -> None:
        frac = max(0.0, min(0.99, frac))
        now = time.monotonic()
        if frac - self.last < 0.01 and now - self.when < 1.0:
            return
        self.last, self.when = frac, now
        with db.db() as conn:
            conn.execute("UPDATE exports SET progress=? WHERE id=?", (round(frac, 4), self.id))


def title_item(doc: TimelineDoc, title: str, at: float, font: str = "anton", color: str = "#FFFFFF") -> TextItem:
    """A big title for a cover picture (in the brand kit's first font and color, when there are any)."""
    w = doc.canvas.width
    style = TextStyle(font=font, size=round(min(w, doc.canvas.height) * 0.11), fill=color, uppercase=True,
                      stroke=Stroke(color="#000000", width=round(w * 0.007)),
                      shadow=Shadow(color="#000000", opacity=0.5, x=0, y=round(w * 0.006)), width=0.86)
    start = max(0.0, at - 0.5)
    return TextItem(id="cover-title", start=start, duration=min(doc.duration - start, 1.0) or 1.0, text=title[:120],
                    style=style, transform=Transform(x=0.5, y=0.2 if doc.canvas.height > doc.canvas.width else 0.22))


def with_title(doc: TimelineDoc, title: str, at: float, font: str = "anton", color: str = "#FFFFFF",
               font_library_id: Optional[int] = None) -> TimelineDoc:
    from backend.timeline.document import AssetRef

    out = doc.model_copy(deep=True)
    if font_library_id is not None:
        out.assets[font] = AssetRef(kind="font", source="library", library_id=font_library_id)
    out.tracks.append(OverlayTrack(id="cover-title-track", name="Cover title", items=[title_item(out, title, at, font, color)]))
    return TimelineDoc.model_validate(out.model_dump(by_alias=True))


# --- running one ----------------------------------------------------------------------------------------------


def run(row: dict) -> None:
    """Make one export, preview or cover. Failures are kept on the row (with a plain reason)."""
    export_id = row["id"]
    try:
        _run(row, cancel_token(export_id))
        _notify(row, None)
    except Cancelled:
        _close(export_id, "cancelled")
    except ClipMakerError as exc:
        log.warning("export %s failed: %s", export_id, exc)
        _close(export_id, "failed", exc.friendly.model_dump())
        _notify(row, exc.friendly.model_dump())
    except Exception as exc:
        log.exception("export %s crashed", export_id)
        err = friendly("render_failed", details="".join(traceback.format_exception(exc))).model_dump()
        _close(export_id, "failed", err)
        _notify(row, err)


def _notify(row: dict, error: Optional[dict]) -> None:
    """Tell the desktop app an export from the editor finished (previews and covers are quick; no need)."""
    if row["kind"] != "export":
        return
    with db.db() as conn:
        clip = conn.execute("SELECT title FROM clips WHERE id=?", (row["clip_id"],)).fetchone()
        version = conn.execute("SELECT version FROM exports WHERE id=?", (row["id"],)).fetchone()
    title = notify.quote(clip["title"] if clip else "your clip")
    link = f"/clip/{row['clip_id']}"
    if error is None:
        notify.add("export_ready", "Export ready", f"{title}, version {version['version'] if version else 1}", link)
    else:
        notify.add("failed", "The export didn't finish", f"{title}: {error.get('message') or 'Something went wrong.'}", link)


def _close(export_id: int, status: str, error: Optional[dict] = None) -> None:
    with db.db() as conn:
        conn.execute("UPDATE exports SET status=?, error=?, finished_at=? WHERE id=?",
                     (status, db.dumps(error) if error else None, db.now(), export_id))
        row = conn.execute("SELECT * FROM exports WHERE id=?", (export_id,)).fetchone()
    if row is not None and status != "done":
        remove_files(dict(row))


def _run(row: dict, cancel: proc.CancelToken) -> None:
    from backend.pipeline import render, runner

    t0 = time.monotonic()
    kind = row["kind"]
    with db.db() as conn:
        clip = conn.execute("SELECT * FROM clips WHERE id=?", (row["clip_id"],)).fetchone()
        project = conn.execute("SELECT * FROM projects WHERE id=?", (clip["project_id"],)).fetchone() if clip else None
    if clip is None or project is None:
        raise ClipMakerError("source_missing", "the clip has been deleted")
    clip, project = dict(clip), dict(project)
    pdir = storage.project_dir(project)
    media = runner.load_media(pdir)
    transcript = runner.load_transcript(pdir)
    if media is None or transcript is None:
        raise ClipMakerError("source_missing", "project analysis files are missing")
    params = db.loads(row["params"], {})
    doc = shaped(TimelineDoc.model_validate_json(row["document"]), row["preset"], row["fps"], media)
    second = translation.of(doc)
    second_srt = translation.srt(doc, transcript) if second and second.lines else ""
    doc = translation.apply(doc, transcript)  # the second caption language, when it's shown on screen
    if params.get("watermark"):
        from backend.pipeline import watermark

        doc = watermark.apply(doc, params["watermark"], project)
    if kind in ("cover", "post_cover") and params.get("title"):
        doc = with_title(doc, params["title"], float(params.get("t", 0)), params.get("font") or "anton",
                         params.get("color") or "#FFFFFF", params.get("font_library_id"))
    report = _Progress(row["id"])
    work = pdir / "exports" / ".work" / str(row["id"])
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    try:
        prep = runner.prepare(doc, clip["project_id"], pdir, media, transcript, work, cancel,
                              lambda f, framing: report(0.15 * f), platform=params.get("platform"))
        t_prep = time.monotonic() - t0
        on = lambda f: report(0.15 + 0.85 * f)  # noqa: E731
        out_dir = folder(pdir, clip["id"])
        out_dir.mkdir(parents=True, exist_ok=True)
        if kind == "preview":
            start = max(0.0, min(float(params.get("start", 0)), max(0.0, doc.duration - 0.5)))
            size = scaled_to(doc.canvas.width, doc.canvas.height, PREVIEW_SHORT_SIDE)
            done = render.render_export(doc, prep.ctx, work, cancel, on, [PREVIEW_X264], scale=size,
                                        window=(start, PREVIEW_SECONDS))
            final = out_dir / f"preview-{row['id']}.mp4"
            shutil.move(str(done.path), final)
            _finish(row, final, None, size, done, {"prepare": t_prep, "total": time.monotonic() - t0},
                    min(PREVIEW_SECONDS, doc.duration - start))
            drop_older(clip["id"], "preview", row["id"])
            return
        if kind in ("cover", "still", "post_cover"):
            t = max(0.0, min(float(params.get("t", 0)), max(0.0, doc.duration - 1 / doc.canvas.fps)))
            size = (doc.canvas.width, doc.canvas.height)
            if kind == "still":
                size = scaled_to(doc.canvas.width, doc.canvas.height, PREVIEW_SHORT_SIDE)
            done = render.render_export(doc, prep.ctx, work, cancel, on, still=True, window=(t, 1 / doc.canvas.fps),
                                        scale=size if kind == "still" else None)
            final = out_dir / f"{kind}-{row['id']}.jpg"
            shutil.move(str(done.path), final)
            _finish(row, final, None, size, done, {"prepare": t_prep, "total": time.monotonic() - t0}, 0.0)
            if kind != "post_cover":
                drop_older(clip["id"], kind, row["id"])
            return
        quality = row["quality"] if row["quality"] in QUALITIES else "standard"
        size = output_size(doc, quality)
        done = render.render_export(doc, prep.ctx, work, cancel, on, encoder_attempts(quality),
                                    scale=size if size != (doc.canvas.width, doc.canvas.height) else None,
                                    audio_bitrate=HIGH_AUDIO if quality == "high" else config.AUDIO_BITRATE)
        if kind == "post":  # the file for one platform: kept with the post, not as a version of the clip
            final = out_dir / f"post-{row['id']}-{params.get('platform') or 'any'}.mp4"
            shutil.move(str(done.path), final)
            srt = final.with_suffix(".srt")
            srt.write_text(prep.srt, encoding="utf-8", newline="\n")
            render.poster(final, final.with_suffix(".jpg"))
            _finish(row, final, srt, size, done, {"prepare": t_prep, "total": time.monotonic() - t0}, doc.duration)
            return
        name = Path(storage.clip_filename(clip["rank"], clip["title"] or f"Clip {clip['rank']}")).stem
        final = out_dir / f"{name} v{row['version']}.mp4"
        shutil.move(str(done.path), final)
        srt = final.with_suffix(".srt")
        srt.write_text(prep.srt, encoding="utf-8", newline="\n")
        if second_srt:
            final.with_name(f"{final.stem}.{second.lang}.srt").write_text(second_srt, encoding="utf-8", newline="\n")
        render.poster(final, final.with_suffix(".jpg"))
        total = time.monotonic() - t0
        timings = {"prepare": round(t_prep, 2), "loudness": round(done.measure_seconds, 2),
                   "encode": round(done.encode_seconds, 2), "total": round(total, 2)}
        _finish(row, final, srt, size, done, timings, doc.duration)
        # What this computer does per second of video, for the next estimate.
        work_seconds = doc.duration * doc.canvas.width * doc.canvas.height * doc.canvas.fps / REF_PIXELS_PER_SECOND
        db.record_timing(f"export-{quality}", work_seconds, total)
        remember_size(quality, final.stat().st_size, doc.duration, size[0], size[1], doc.canvas.fps)
        with db.db() as conn:
            plan = prep.plans[doc.main().items[0].id]
            conn.execute(
                "UPDATE clips SET status='done', error=NULL, output_path=?, srt_path=?, crop_path=?, version=version+1,"
                " updated_at=? WHERE id=?", (str(final), str(srt), plan.model_dump_json(), db.now(), clip["id"]))
        from backend.services import learning

        learning.record_safely(clip["id"], "exported")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _finish(row: dict, final: Path, srt: Optional[Path], size: tuple[int, int], done, timings: dict, duration: float) -> None:
    with db.db() as conn:
        conn.execute(
            "UPDATE exports SET status='done', progress=1, path=?, srt_path=?, size_bytes=?, duration=?, width=?, height=?,"
            " encoder=?, timings=?, error=NULL, finished_at=? WHERE id=?",
            (str(final), str(srt) if srt else None, final.stat().st_size, round(duration, 3), size[0], size[1],
             done.encoder, db.dumps({k: round(v, 2) for k, v in timings.items()}), db.now(), row["id"]),
        )


def drop_older(clip_id: int, kind: str, keep: int) -> None:
    """Only the newest quick preview, cover and Apply-to-all picture of a clip are kept."""
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM exports WHERE clip_id=? AND kind=? AND id<? AND status NOT IN ('queued','running')",
            (clip_id, kind, keep))]
        for r in rows:
            conn.execute("DELETE FROM exports WHERE id=?", (r["id"],))
    for r in rows:
        remove_files(r)


def lane(kinds: tuple[str, ...], stop, on_job: Optional[Callable[[dict], None]] = None) -> None:
    """The worker's loop for one lane of exports."""
    while not stop.is_set():
        row = claim(kinds)
        if row is None:
            stop.wait(0.4)
            continue
        log.info("starting %s %s for clip %s", row["kind"], row["id"], row["clip_id"])
        (on_job or run)(row)
        log.info("finished %s %s", row["kind"], row["id"])
