"""The job queue and the order of stages. Runs in the worker process, never in the web process.

Every stage saves its result to the project folder, so a crash or restart carries on from the
last finished stage. Progress, time estimates and cancel requests go through the jobs table.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import shutil
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

from backend import config, db
from backend.errors import Cancelled, ClipMakerError, friendly
from backend.models import (
    Candidate, ClipOptions, CropPlan, MediaInfo, Signals, Transcript, VideoInfo, Why,
)
from backend.services import assets, ffmpeg, notify, proc, storage

log = logging.getLogger("clipmaker.runner")

# What the user sees for each stage.
STEP_LABELS = {
    "fetch": "Getting the video",
    "prepare": "Getting the video",
    "transcribe": "Listening to it",
    "select": "Finding the best moments",
    "framing": "Framing the shots",
    "render": "Making your clips",
}
# Jobs that work on the whole project (one at a time, shown on the project's page).
PROJECT_JOBS = ("process", "more", "refind", "speakers")
# Share of the progress bar for each stage.
WEIGHTS = {"fetch": 0.15, "prepare": 0.08, "transcribe": 0.42, "select": 0.05, "clips": 0.30}


# --- queue ------------------------------------------------------------------------------

def enqueue(project_id: int, kind: str, clip_id: Optional[int] = None, params: Optional[dict] = None,
            *, first: bool = False, held: bool = False, position: Optional[float] = None) -> int:
    """Add a job at the end of the queue (or `first`, or at `position`); `held` adds it paused."""
    with db.db() as conn:
        cur = conn.execute(
            "INSERT INTO jobs(project_id, clip_id, kind, status, params, created_at) VALUES(?,?,?,?,?,?)",
            (project_id, clip_id, kind, "held" if held else "queued", db.dumps(params or {}), db.now()),
        )
        job_id = int(cur.lastrowid)
        if position is None and first:
            lowest = conn.execute("SELECT MIN(position) FROM jobs WHERE status IN ('queued','held')").fetchone()[0]
            position = (lowest if lowest is not None else job_id) - 1
        conn.execute("UPDATE jobs SET position=? WHERE id=?", (job_id if position is None else position, job_id))
        if kind in PROJECT_JOBS:
            conn.execute(
                "UPDATE projects SET status=?, error=NULL, updated_at=? WHERE id=?",
                ("paused" if held else "queued", db.now(), project_id),
            )
        return job_id


def pause(project_id: int) -> bool:
    """Pause the project's job in the queue: a waiting one stays where it is; a running one stops and goes back
    to its place, to carry on from its last finished stage when resumed. False if there was nothing to pause."""
    with db.db() as conn:
        job = conn.execute(
            f"SELECT * FROM jobs WHERE project_id=? AND kind IN ({_project_kinds()}) AND status IN ('queued','running')"
            " ORDER BY id DESC LIMIT 1", (project_id, *PROJECT_JOBS)).fetchone()
        if job is None:
            return False
        if job["status"] == "queued":
            conn.execute("UPDATE jobs SET status='held' WHERE id=?", (job["id"],))
            conn.execute("UPDATE projects SET status='paused', updated_at=? WHERE id=?", (db.now(), project_id))
        else:
            conn.execute("UPDATE jobs SET pause_requested=1, cancel_requested=1 WHERE id=?", (job["id"],))
        return True


def resume_held(project_id: int) -> bool:
    with db.db() as conn:
        n = conn.execute("UPDATE jobs SET status='queued' WHERE project_id=? AND status='held'", (project_id,)).rowcount
        if n:
            conn.execute("UPDATE projects SET status='queued', error=NULL, updated_at=? WHERE id=?",
                         (db.now(), project_id))
        return n > 0


def reorder(project_ids: list[int]) -> None:
    """Put the waiting (or paused) jobs of these projects in this order, keeping the places they held between
    them: everything else in the queue stays where it is."""
    with db.db() as conn:
        rows = conn.execute(
            f"SELECT id, project_id, position FROM jobs WHERE kind IN ({_project_kinds()})"
            " AND status IN ('queued','held')", PROJECT_JOBS).fetchall()
        by_project = {r["project_id"]: r for r in rows}
        chosen = [by_project[p] for p in dict.fromkeys(project_ids) if p in by_project]
        places = sorted(r["position"] for r in chosen)
        conn.execute("BEGIN")
        for row, place in zip(chosen, places):
            conn.execute("UPDATE jobs SET position=? WHERE id=?", (place, row["id"]))
        conn.execute("COMMIT")


def _project_kinds() -> str:
    return ",".join("?" for _ in PROJECT_JOBS)


def request_cancel(project_id: int) -> int:
    """Ask the worker to stop everything for this project. Returns the number of jobs affected."""
    with db.db() as conn:
        n = conn.execute(
            "UPDATE jobs SET cancel_requested=1, pause_requested=0 WHERE project_id=?"
            " AND status IN ('queued','held','running')",
            (project_id,),
        ).rowcount
        # Queued (or paused) jobs never started, so they can be marked cancelled right away.
        conn.execute(
            "UPDATE jobs SET status='cancelled', finished_at=? WHERE project_id=? AND status IN ('queued','held')",
            (db.now(), project_id),
        )
        running = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE project_id=? AND status='running'", (project_id,)
        ).fetchone()[0]
        if not running:
            conn.execute(
                "UPDATE projects SET status='cancelled', error=?, updated_at=? WHERE id=?"
                " AND status IN ('queued','working','paused')",
                (db.dumps(friendly("cancelled").model_dump()), db.now(), project_id),
            )
        return n


def claim(kinds: tuple[str, ...]) -> Optional[dict]:
    placeholders = ",".join("?" for _ in kinds)
    with db.db() as conn:
        row = conn.execute(
            f"UPDATE jobs SET status='running', started_at=? WHERE id = ("
            f"SELECT id FROM jobs WHERE status='queued' AND kind IN ({placeholders}) ORDER BY position, id LIMIT 1"
            f") RETURNING *",
            (db.now(), *kinds),
        ).fetchone()
        return dict(row) if row else None


def mark_interrupted() -> None:
    """Called when the worker starts: anything still 'running' was cut off by a crash or shutdown. A project's
    job goes back to the front of the queue, to carry on from its last finished stage; only once, so a video
    that makes ClipMaker stop can't do it over and over (the second time it waits for Try again)."""
    err = db.dumps(friendly("interrupted").model_dump())
    again: list[tuple[int, str, dict, bool, Optional[float]]] = []  # project, kind, params, paused, place
    with db.db() as conn:
        rows = conn.execute("SELECT * FROM jobs WHERE status='running'").fetchall()
        for r in rows:
            conn.execute("UPDATE jobs SET status='interrupted', finished_at=? WHERE id=?", (db.now(), r["id"]))
            if r["kind"] in PROJECT_JOBS:
                params = json.loads(r["params"] or "{}")
                if r["pause_requested"]:  # it was being paused when ClipMaker stopped: keep it paused
                    again.append((r["project_id"], r["kind"], params, True, r["position"]))
                    continue
                if not params.get("after_restart"):
                    again.append((r["project_id"], r["kind"], {**params, "after_restart": 1}, False, None))
                    continue
                conn.execute(
                    "UPDATE projects SET status='interrupted', error=?, updated_at=? WHERE id=?",
                    (err, db.now(), r["project_id"]),
                )
        conn.execute("UPDATE clips SET status='pending' WHERE status='rendering'")
    for project_id, kind, params, paused, place in again:
        if paused:
            enqueue(project_id, kind, params=params, held=True, position=place)
        else:
            enqueue(project_id, kind, params=params, first=True)
            log.info("project %s was cut off; it carries on first", project_id)
    storage.clear_all_temp()


# --- progress ---------------------------------------------------------------------------

class Reporter:
    """Writes progress, stage and time estimates for one job (throttled)."""

    def __init__(self, job_id: int, project_id: int, plan: dict[str, float], media_seconds: float):
        self.job_id = job_id
        self.project_id = project_id
        total = sum(plan.values()) or 1.0
        self.plan = {k: v / total for k, v in plan.items()}
        self.order = list(plan)
        self.media_seconds = media_seconds
        self.current: Optional[str] = None
        self.stage_started = time.monotonic()
        self.frac = 0.0
        self.last_write = 0.0
        self.message = ""
        self.step = ""

    def stage(self, name: str, step: Optional[str] = None) -> None:
        self.current = name
        self.step = step or STEP_LABELS.get(name, name)
        self.stage_started = time.monotonic()
        self.frac = 0.0
        self.message = ""
        with db.db() as conn:
            conn.execute("UPDATE projects SET stage=?, status='working', updated_at=? WHERE id=?",
                         (name, db.now(), self.project_id))
        self._write(force=True)

    def update(self, frac: float, message: str = "", step: Optional[str] = None) -> None:
        self.frac = max(0.0, min(1.0, frac))
        if message:
            self.message = message
        if step:
            self.step = step
        self._write()

    def finish_stage(self, timing_detail: str = "", media_seconds: Optional[float] = None) -> None:
        wall = time.monotonic() - self.stage_started
        if self.current:
            db.record_timing(self.current, media_seconds if media_seconds is not None else self.media_seconds, wall, timing_detail)
            log.info("stage %s took %.1fs for %.1fs of media (%s)", self.current, wall, self.media_seconds, timing_detail)
        self.frac = 1.0
        self._write(force=True)

    def overall(self) -> float:
        done = 0.0
        for name in self.order:
            if name == self.current:
                return min(0.999, done + self.plan[name] * self.frac)
            done += self.plan[name]
        return min(0.999, done)

    def eta(self) -> Optional[float]:
        """Seconds left, or None when we can't tell yet."""
        if self.current is None:
            return None
        elapsed = time.monotonic() - self.stage_started
        remaining = 0.0
        if self.frac >= 0.03 and elapsed >= 3:
            remaining += elapsed / self.frac * (1 - self.frac)
        else:
            f = db.speed_factor(self.current, _detail_for(self.current))
            if f is None:
                return None
            remaining += max(0.0, f * self.media_seconds - elapsed)
        after = self.order[self.order.index(self.current) + 1:]
        for name in after:
            f = db.speed_factor(name, _detail_for(name))
            if f is None:
                return None
            remaining += f * self.media_seconds
        return remaining

    def _write(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.last_write < 0.4:
            return
        self.last_write = now
        with db.db() as conn:
            conn.execute(
                "UPDATE jobs SET stage=?, progress=?, stage_progress=?, message=?, eta_seconds=? WHERE id=?",
                (self.step, self.overall(), self.frac, self.message, self.eta(), self.job_id),
            )


_timing_details: dict[str, str] = {}


def _detail_for(stage: str) -> str:
    return _timing_details.get(stage, "")


def cancel_token(job_id: int) -> proc.CancelToken:
    def probe() -> bool:
        with db.db() as conn:
            row = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
        return bool(row and row["cancel_requested"])

    return proc.CancelToken(probe)


# --- running a job ----------------------------------------------------------------------

def run_job(job: dict) -> None:
    cancel = cancel_token(job["id"])
    kind = job["kind"]
    try:
        if kind == "process":
            process_project(job, cancel)
        elif kind == "more":
            find_more(job, cancel)
        elif kind == "refind":
            refind(job, cancel)
        elif kind == "speakers":
            find_speakers_job(job, cancel)
        elif kind == "render":
            render_one(job, cancel)
        else:
            raise ValueError(f"unknown job kind {kind}")
        _finish(job, "done")
        _notify(job, ok=True)
    except Cancelled:
        if kind in PROJECT_JOBS and _pause_requested(job["id"]):
            # Paused while running: back to its place in the queue, to carry on from the last finished stage.
            _finish(job, "paused")
            enqueue(job["project_id"], kind, params=json.loads(job.get("params") or "{}"), held=True,
                    position=job.get("position"))
            return
        _finish(job, "cancelled")
        if kind in PROJECT_JOBS:
            _set_project(job["project_id"], status="cancelled", error=friendly("cancelled").model_dump())
        if kind == "render" and job.get("clip_id"):
            _reset_clip_after_cancel(job["clip_id"])
    except ClipMakerError as exc:
        log.warning("job %s failed: %s", job["id"], exc)
        _finish(job, "failed", exc.friendly.model_dump())
        if kind in PROJECT_JOBS:
            _set_project(job["project_id"], status="failed", error=exc.friendly.model_dump())
        _notify(job, ok=False, error=exc.friendly.model_dump())
    except Exception as exc:  # anything unexpected still becomes a friendly message
        log.exception("job %s crashed", job["id"])
        err = friendly("unexpected", details="".join(traceback.format_exception(exc))).model_dump()
        _finish(job, "failed", err)
        if kind in PROJECT_JOBS:
            _set_project(job["project_id"], status="failed", error=err)
        _notify(job, ok=False, error=err)
    finally:
        try:
            with db.db() as conn:
                row = conn.execute("SELECT * FROM projects WHERE id=?", (job["project_id"],)).fetchone()
            if row:
                storage.clear_temp(storage.project_dir(dict(row)))
        except OSError:
            pass


def _pause_requested(job_id: int) -> bool:
    with db.db() as conn:
        row = conn.execute("SELECT pause_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
    return bool(row and row["pause_requested"])


def _notify(job: dict, ok: bool, error: Optional[dict] = None) -> None:
    """Tell the desktop app when clips are ready or couldn't be made (it shows a notification)."""
    if job["kind"] not in PROJECT_JOBS:
        return
    with db.db() as conn:
        row = conn.execute("SELECT title FROM projects WHERE id=?", (job["project_id"],)).fetchone()
        count = conn.execute("SELECT COUNT(*) FROM clips WHERE project_id=? AND status='done'",
                             (job["project_id"],)).fetchone()[0]
    title = notify.quote(row["title"] if row else "your video")
    link = f"/project/{job['project_id']}"
    if ok:
        notify.add("clips_ready", "Your clips are ready", f"{count} clip{'' if count == 1 else 's'} from {title}", link)
    else:
        reason = (error or {}).get("message") or "Something went wrong."
        notify.add("failed", "Couldn't make clips", f"{title}: {reason}", link)


def _finish(job: dict, status: str, error: Optional[dict] = None) -> None:
    with db.db() as conn:
        conn.execute(
            "UPDATE jobs SET status=?, finished_at=?, error=?, progress=CASE WHEN ?='done' THEN 1 ELSE progress END, "
            "eta_seconds=NULL WHERE id=?",
            (status, db.now(), db.dumps(error) if error else None, status, job["id"]),
        )


def _set_project(project_id: int, **fields) -> None:
    if "error" in fields:
        fields["error"] = db.dumps(fields["error"]) if fields["error"] is not None else None
    if "options" in fields:
        fields["options"] = db.dumps(fields["options"])
    fields["updated_at"] = db.now()
    cols = ", ".join(f"{k}=?" for k in fields)
    with db.db() as conn:
        conn.execute(f"UPDATE projects SET {cols} WHERE id=?", (*fields.values(), project_id))


def _project(project_id: int) -> dict:
    with db.db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise ClipMakerError("unexpected", f"project {project_id} not found")
    return dict(row)


def _add_notice(project_id: int, text: str, action: str = "none", action_label: str = "") -> None:
    entry = {"text": text, "action": action, "action_label": action_label} if action != "none" else text
    with db.db() as conn:
        row = conn.execute("SELECT notice FROM projects WHERE id=?", (project_id,)).fetchone()
        notices = db.loads(row["notice"], []) if row else []
        if entry not in notices:
            notices.append(entry)
        conn.execute("UPDATE projects SET notice=? WHERE id=?", (db.dumps(notices), project_id))


# --- saved stage results ------------------------------------------------------------------

def _save(path: Path, model) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    data = model.model_dump_json() if hasattr(model, "model_dump_json") else json.dumps(model)
    tmp.write_text(data, encoding="utf-8", newline="\n")
    tmp.replace(path)


def load_transcript(pdir: Path) -> Optional[Transcript]:
    p = pdir / "transcript.json"
    return Transcript.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None


def save_transcript(pdir: Path, transcript: Transcript) -> None:
    _save(pdir / "transcript.json", transcript)


def load_media(pdir: Path) -> Optional[MediaInfo]:
    p = pdir / "media.json"
    return MediaInfo.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None


def load_signals(pdir: Path) -> Optional[Signals]:
    p = pdir / "signals.json"
    return Signals.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None


def load_info(pdir: Path) -> Optional[VideoInfo]:
    p = pdir / "info.json"
    return VideoInfo.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None


# --- the main pipeline ---------------------------------------------------------------------

def process_project(job: dict, cancel: proc.CancelToken) -> None:
    from backend.pipeline import fetch, probe, transcribe

    project = _project(job["project_id"])
    pid = project["id"]
    pdir = storage.project_dir(project)
    for sub in storage.SUBDIRS:
        (pdir / sub).mkdir(parents=True, exist_ok=True)
    options = ClipOptions(**db.loads(project["options"], {}))
    is_link = project["source_type"] == "link"
    settings = db.all_settings()
    speech_name = transcribe.model_name_for(settings.get("speech_quality"))
    _timing_details["transcribe"] = speech_name

    plan = dict(WEIGHTS)
    if not is_link:
        plan.pop("fetch")
    rep = Reporter(job["id"], pid, plan, max(project["duration"], 1.0))
    _set_project(pid, status="working", error=None)

    # 1-2. Getting the video
    if is_link:
        rep.stage("fetch")
        info = load_info(pdir)
        if info is None:
            rep.update(0.0, "Reading the video's details")
            info = fetch.inspect(project["source_url"], cancel=cancel)
            _save(pdir / "info.json", info)
            _set_project(pid, title=project["title"] or info.title, channel=info.channel, duration=info.duration)
        _fetch_thumbnail(info.thumbnail, pdir)
        rep.media_seconds = max(info.duration, 1.0)
        if storage.source_file(pdir) is None and not _reuse_source(project, pdir):
            max_h = 2160 if settings.get("video_quality") == "2160" else 1080
            fetch.download(
                project["source_url"], pdir / "source", expected_seconds=info.duration, max_height=max_h,
                cancel=cancel, on_progress=lambda f, m: rep.update(f, m),
            )
        rep.finish_stage()

    src = storage.source_file(pdir)
    if src is None:
        raise ClipMakerError("source_missing", "no source video in project folder")

    # 3. Prepare: probe, preview copy, audio for listening, thumbnail
    rep.stage("prepare")
    media = load_media(pdir)
    if media is None:
        media = probe.probe(src)
        _save(pdir / "media.json", media)
    if not media.has_video:
        raise ClipMakerError("not_a_video", "the file has no video stream")
    if not project["duration"] or abs(project["duration"] - media.duration) > 2:
        _set_project(pid, duration=media.duration)
    rep.media_seconds = max(_range_length(options, media.duration), 1.0)
    preview = pdir / "preview" / "preview.mp4"
    if not preview.exists():
        probe.make_preview(src, preview, media, cancel=cancel, on_progress=lambda f: rep.update(f * 0.8, "Making a preview copy"))
    speech_wav = pdir / "audio" / "speech.wav"
    if media.has_audio and not speech_wav.exists():
        start, end = _range(options, media.duration)
        probe.extract_audio(src, speech_wav, start=start, end=end, cancel=cancel)
    if not (pdir / "thumb.jpg").exists():
        probe.thumbnail(src, pdir / "thumb.jpg", at=min(media.duration * 0.1, 30.0))
    if not (pdir / "preview" / "waveform.json").exists():
        probe.waveform(src if media.has_audio else None, pdir / "preview" / "waveform.json", media.duration, cancel=cancel)
    if not (pdir / "preview" / "strip.json").exists():
        try:
            probe.thumb_strip(preview, pdir / "preview", media, cancel=cancel)
        except Cancelled:
            raise
        except Exception as exc:  # the editor works without it
            log.warning("thumbnail strip failed: %s", exc)
    rep.finish_stage(media_seconds=media.duration)
    if not media.has_audio:
        _add_notice(pid, friendly("no_audio").title)

    # 4. Listening
    rep.stage("transcribe")
    transcript = load_transcript(pdir)
    if transcript is None:
        transcript = _reuse_transcript(project, speech_name, options)
    if transcript is None:
        if media.has_audio:
            offset, _ = _range(options, media.duration)
            transcript = transcribe.transcribe(
                speech_wav, speech_name,
                language=options.language if options.language != "auto" else settings.get("language"),
                duration=_range_length(options, media.duration), cancel=cancel,
                on_progress=lambda f: rep.update(f * LISTEN_SHARE, "Listening for words"),
            )
            transcribe.release_model()
            if offset:
                transcript = _offset_transcript(transcript, offset)
            transcript.duration = media.duration
        else:
            transcript = Transcript(duration=media.duration, no_speech=True, model=speech_name)
        _save(pdir / "transcript.json", transcript)
        with db.db() as conn:
            conn.execute(
                "INSERT INTO transcripts(project_id, language, model, path) VALUES(?,?,?,?) "
                "ON CONFLICT(project_id) DO UPDATE SET language=excluded.language, model=excluded.model, path=excluded.path",
                (pid, transcript.language, transcript.model, str(pdir / "transcript.json")),
            )
        if wants_speakers(settings, transcript, media):
            transcript = find_speakers(pid, pdir, transcript, media, options, cancel,
                                       lambda f, msg: rep.update(LISTEN_SHARE + (1 - LISTEN_SHARE) * f, msg))
        rep.finish_stage(speech_name)
        if transcript.no_speech and media.has_audio:
            _add_notice(pid, friendly("no_speech").title)
    else:
        if wants_speakers(settings, transcript, media):  # picked up again after a stop, before the voices were told apart
            transcript = find_speakers(pid, pdir, transcript, media, options, cancel,
                                       lambda f, msg: rep.update(LISTEN_SHARE + (1 - LISTEN_SHARE) * f, msg))
        rep.finish_stage(speech_name, media_seconds=0)

    # 5. Finding the best moments
    rep.stage("select")
    with db.db() as conn:
        have_clips = conn.execute("SELECT COUNT(*) FROM clips WHERE project_id=?", (pid,)).fetchone()[0]
    if not have_clips:
        candidates = _select(pid, pdir, media, transcript, options, settings, cancel, rep, exclude=[], want=None)
        if not candidates:
            raise ClipMakerError("nothing_found", "no candidate passed the quality bar")
        _create_clips(pid, candidates, options, transcript)
    rep.finish_stage(media_seconds=0)

    # 6-8. Framing and making each clip, best first
    rep.stage("clips", step=STEP_LABELS["framing"])
    _render_pending(pid, pdir, media, transcript, cancel, rep)
    rep.finish_stage(media_seconds=0)
    _finish_project(pid)


def _clip_rows(pid: int) -> tuple[list[dict], list[dict]]:
    """A project's clips, split into those the person edited and the rest. Edited means: a saved edit (a
    new version, or one waiting to be made: only edits queue a render job), an unsaved draft, or a clip
    being made right now. Re-find keeps the edited ones and replaces the rest."""
    with db.db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM clips WHERE project_id=?", (pid,))]
        rendered = {r[0] for r in conn.execute("SELECT DISTINCT clip_id FROM jobs WHERE project_id=? AND kind='render'", (pid,))}
    edited = [r for r in rows if (r.get("version") or 0) > 1 or r.get("draft") or r.get("status") == "rendering" or r["id"] in rendered]
    ids = {r["id"] for r in edited}
    return edited, [r for r in rows if r["id"] not in ids]


def _candidates_at(pdir: Path, media: MediaInfo, transcript: Transcript, options: ClipOptions, exclude: list[Candidate], cap: int) -> list[Candidate]:
    """Free picking only (no AI, nothing sent anywhere), from the saved transcript and measurements."""
    from backend.pipeline import boundaries, select_free

    sig = load_signals(pdir)
    if sig is None:
        return []
    lo, hi = boundaries.length_bounds(options)
    start, end = _range(options, media.duration)
    if transcript.no_speech:
        candidates = select_free.select_visual(sig, media.duration, lo, hi, start, end)
    else:
        candidates = [boundaries.snap(c, transcript, lo, hi, start, end) for c in select_free.select_free(transcript, sig, lo, hi, start, end)]
    candidates = _learned([c for c in candidates if c is not None], transcript)
    return boundaries.choose(candidates, cap, existing=exclude, min_score=config.MIN_GOOD_SCORE)


def estimate_length(project: dict, options: ClipOptions) -> dict:
    """How many good moments there are at this length, and what Re-find would replace and keep."""
    from backend.pipeline import boundaries

    pdir = storage.project_dir(project)
    media = load_media(pdir)
    transcript = load_transcript(pdir)
    if media is None or transcript is None:
        raise ClipMakerError("source_missing", "project analysis files are missing")
    kept, gone = _clip_rows(project["id"])
    lo, hi = boundaries.length_bounds(options)
    start, end = _range(options, media.duration)
    target = boundaries.target_count(options.count, end - start, lo, hi)
    found = _candidates_at(pdir, media, transcript, options, [Candidate(start=r["start"], end=r["end"]) for r in kept], cap=max(15, target))
    return {"found": len(found), "will_make": min(len(found), target), "replaces": len(gone), "keeps": len(kept),
            "min_seconds": round(lo, 1), "max_seconds": round(hi, 1)}


def refind(job: dict, cancel: proc.CancelToken) -> None:
    """Find clips again at a new length from the saved transcript. Clips the person edited stay; the others
    are replaced, but only once new moments are found (if none are, nothing changes)."""
    project = _project(job["project_id"])
    pid = project["id"]
    pdir = storage.project_dir(project)
    media = load_media(pdir)
    transcript = load_transcript(pdir)
    if media is None or transcript is None:
        raise ClipMakerError("source_missing", "project analysis files are missing")
    options = ClipOptions(**db.loads(project["options"], {}))
    settings = db.all_settings()
    rep = Reporter(job["id"], pid, {"select": 0.15, "clips": 0.85}, max(media.duration, 1))
    _set_project(pid, status="working", error=None)
    rep.stage("select")
    kept, gone = _clip_rows(pid)
    exclude = [Candidate(start=r["start"], end=r["end"]) for r in kept]
    candidates = _select(pid, pdir, media, transcript, options, settings, cancel, rep, exclude=exclude, want=None)
    if not candidates:
        _add_notice(pid, "I found no strong moments at this length, so your clips are unchanged.")
    else:
        with db.db() as conn:
            for r in gone:
                conn.execute("DELETE FROM clips WHERE id=?", (r["id"],))
        for r in gone:
            for key in ("output_path", "srt_path"):
                if r.get(key):
                    Path(r[key]).unlink(missing_ok=True)
            if r.get("output_path"):
                Path(r["output_path"]).with_suffix(".jpg").unlink(missing_ok=True)
        _create_clips(pid, candidates, options, transcript, start_rank=len(kept) + len(gone) + 1)
        # Best first again, the edited clips included.
        with db.db() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM clips WHERE project_id=? ORDER BY score DESC, start", (pid,))]
            for rank, cid in enumerate(ids, start=1):
                conn.execute("UPDATE clips SET rank=? WHERE id=?", (rank, cid))
    rep.finish_stage(media_seconds=0)
    rep.stage("clips", step=STEP_LABELS["framing"])
    _render_pending(pid, pdir, media, transcript, cancel, rep)
    rep.finish_stage(media_seconds=0)
    _finish_project(pid)


def _finish_project(pid: int) -> None:
    with db.db() as conn:
        failed = conn.execute("SELECT COUNT(*) FROM clips WHERE project_id=? AND status='failed'", (pid,)).fetchone()[0]
    if failed:
        _add_notice(pid, f"{failed} clip{'s' if failed > 1 else ''} didn't finish. Press Try again on it.")
    _set_project(pid, status="done", stage="done", error=None)


def _range(options: ClipOptions, duration: float) -> tuple[float, float]:
    start = max(0.0, options.range_start or 0.0)
    end = min(duration, options.range_end) if options.range_end else duration
    if end - start < 5:
        start, end = 0.0, duration
    return start, end


def _range_length(options: ClipOptions, duration: float) -> float:
    a, b = _range(options, duration)
    return b - a


LISTEN_SHARE = 0.85  # of the listening stage's bar: the words; the rest is telling the voices apart


def wants_speakers(settings: dict, transcript: Transcript, media: MediaInfo) -> bool:
    return (bool(settings.get("find_speakers", True)) and media.has_audio and not transcript.no_speech
            and bool(transcript.words) and not transcript.speakers_checked)


def find_speakers(pid: int, pdir: Path, transcript: Transcript, media: MediaInfo, options: ClipOptions,
                  cancel: proc.CancelToken, progress: Callable[[float, str], None] = lambda f, msg: None) -> Transcript:
    """Tell the voices apart (pipeline/speakers.py) and save them with the transcript. If it can't be done (no
    internet for the first download, say), the clips are made without it and a notice says why."""
    from backend.pipeline import probe, speakers

    try:
        if not speakers.models_ready():
            progress(0.0, f"Getting the speaker finder ({speakers.SIZE_MB} MB, once)")
            speakers.download_models(cancel, lambda f, msg: progress(0.3 * f, msg))
        start, end = _range(options, media.duration)
        wav = pdir / "audio" / "speech.wav"
        if not wav.exists():
            src = storage.source_file(pdir)
            if src is None:
                raise ClipMakerError("source_missing", "the original video is gone")
            probe.extract_audio(src, wav, start=start, end=end, cancel=cancel)
        progress(0.3, "Telling the speakers apart")
        turns = speakers.find_turns(wav, pdir / "temp" / "speakers", cancel,
                                    lambda f: progress(0.3 + 0.7 * f, "Telling the speakers apart"))
        if start:
            turns = [(round(a + start, 3), round(b + start, 3), k) for a, b, k in turns]
        old = {sp.id: sp.name for sp in transcript.speakers if sp.name}
        transcript = speakers.assign(transcript, turns, old)
    except Cancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - clips matter more than who says what
        log.warning("couldn't tell the speakers apart: %s", exc)
        _add_notice(pid, "I couldn't tell the speakers apart this time, so clips don't use who is speaking. "
                         "You can try again from the project's page.")
        return transcript
    _save(pdir / "transcript.json", transcript)
    if len(transcript.speakers) > 1:
        log.info("found %d speakers", len(transcript.speakers))
    return transcript


def find_speakers_job(job: dict, cancel: proc.CancelToken) -> None:
    """For a project made before ClipMaker told voices apart, or when the person asks again."""
    project = _project(job["project_id"])
    pid = project["id"]
    pdir = storage.project_dir(project)
    media = load_media(pdir)
    transcript = load_transcript(pdir)
    if media is None or transcript is None:
        raise ClipMakerError("source_missing", "project analysis files are missing")
    options = ClipOptions(**db.loads(project["options"], {}))
    rep = Reporter(job["id"], pid, {"transcribe": 1.0}, max(media.duration, 1))
    _set_project(pid, status="working", error=None)
    rep.stage("transcribe", step="Telling the speakers apart")
    transcript = transcript.model_copy(update={"speakers_checked": False})
    find_speakers(pid, pdir, transcript, media, options, cancel, lambda f, msg: rep.update(f, msg))
    rep.finish_stage(media_seconds=0)
    _set_project(pid, status="done", stage="done", error=None)


def _offset_transcript(t: Transcript, offset: float) -> Transcript:
    words = [w.model_copy(update={"start": round(w.start + offset, 3), "end": round(w.end + offset, 3)}) for w in t.words]
    sentences = [s.model_copy(update={"start": round(s.start + offset, 3), "end": round(s.end + offset, 3)}) for s in t.sentences]
    return t.model_copy(update={"words": words, "sentences": sentences})


def _fetch_thumbnail(url: str, pdir: Path) -> None:
    target = pdir / "thumb.jpg"
    if target.exists() or not url.startswith(("https://", "http://")):
        return
    try:
        from backend.pipeline import fetch

        data = fetch.safe_get(url)
        if data[:3] == b"\xff\xd8\xff" or data[:4] == b"RIFF" or data[:8] == b"\x89PNG\r\n\x1a\n":
            raw = pdir / "temp" / "thumb_download"
            raw.write_bytes(data)
            from backend.pipeline import probe

            probe.convert_image(raw, target)
    except Exception as exc:  # a missing thumbnail is cosmetic
        log.info("thumbnail download failed: %s", exc)


def _reuse_source(project: dict, pdir: Path) -> bool:
    """If another project already downloaded this link, reuse its file instead of downloading again."""
    with db.db() as conn:
        rows = conn.execute(
            "SELECT * FROM projects WHERE source_url=? AND id<>? ORDER BY id DESC", (project["source_url"], project["id"])
        ).fetchall()
    for row in rows:
        other = storage.project_dir(dict(row))
        src = storage.source_file(other)
        if src and (other / "media.json").exists():
            dest = pdir / "source" / src.name
            try:
                dest.hardlink_to(src)
            except OSError:
                shutil.copy2(src, dest)
            log.info("reused download from project %s", row["id"])
            return True
    return False


def _reuse_transcript(project: dict, model: str, options: ClipOptions) -> Optional[Transcript]:
    if project["source_type"] != "link":
        return None
    with db.db() as conn:
        rows = conn.execute(
            "SELECT p.*, t.model AS t_model FROM projects p JOIN transcripts t ON t.project_id=p.id "
            "WHERE p.source_url=? AND p.id<>? AND t.model=? ORDER BY p.id DESC",
            (project["source_url"], project["id"], model),
        ).fetchall()
    for row in rows:
        other_opts = ClipOptions(**db.loads(row["options"], {}))
        if (other_opts.range_start, other_opts.range_end, other_opts.language) != (options.range_start, options.range_end, options.language):
            continue
        t = load_transcript(storage.project_dir(dict(row)))
        if t is not None:
            pdir = storage.project_dir(project)
            _save(pdir / "transcript.json", t)
            log.info("reused transcript from project %s", row["id"])
            return t
    return None


# --- picking clips ---------------------------------------------------------------------------

def _select(pid, pdir, media, transcript, options, settings, cancel, rep, exclude, want):
    from backend.pipeline import boundaries, select_free, signals as signals_mod

    sig = load_signals(pdir)
    if sig is None:
        rep.update(0.1, "Measuring loudness and scene changes")
        info = load_info(pdir)
        audio_src = storage.source_file(pdir) if media.has_audio else None
        sig = signals_mod.compute_signals(
            audio_src, pdir / "preview" / "preview.mp4", transcript, media,
            heatmap=info.heatmap if info else [], chapters=info.chapters if info else [], cancel=cancel,
        )
        _save(pdir / "signals.json", sig)
    rep.update(0.5, "Picking the best moments")
    lo, hi = boundaries.length_bounds(options)
    start, end = _range(options, media.duration)
    target = want or boundaries.target_count(options.count, end - start, lo, hi)

    candidates: list[Candidate] = []
    if transcript.no_speech:
        candidates = select_free.select_visual(sig, media.duration, lo, hi, start, end)
    else:
        if settings.get("picking_mode") == "ai":
            candidates = _select_ai(pid, transcript, sig, options, settings, target, exclude, cancel)
        if not candidates:
            candidates = select_free.select_free(transcript, sig, lo, hi, start, end)
        candidates = [boundaries.snap(c, transcript, lo, hi, start, end) for c in candidates]
    candidates = _learned([c for c in candidates if c is not None], transcript)
    chosen = boundaries.choose(candidates, target, existing=exclude, min_score=0 if any(c.source == "ai" for c in candidates) else config.MIN_GOOD_SCORE)
    if len(chosen) < target and options.count != "auto" and chosen:
        _add_notice(pid, f"I found {len(chosen)} strong moment{'s' if len(chosen) != 1 else ''}, not {target}. I didn't add weak ones.")
    return chosen


def _learned(candidates: list[Candidate], transcript: Transcript) -> list[Candidate]:
    """Move the ranking toward what this person usually keeps (brief section 6.4) and what did well when posted
    (section 12.1). Only the ranking: a weak
    moment doesn't become good enough because of it, and a problem here never stops the clips."""
    from backend.pipeline import speakers
    from backend.services import learning

    try:
        shares = (lambda a, b: speakers.shares(transcript, a, b)) if len(transcript.speakers) > 1 else None
        blended = learning.blend(candidates, shares)
    except Exception as exc:  # noqa: BLE001
        log.warning("couldn't use what was learned: %s", exc)
        return candidates
    try:  # ...and toward what did well when posted (brief section 12.1)
        from backend.services.insights import learn

        blended = learn.blend(blended, transcript)
    except Exception as exc:  # noqa: BLE001
        log.warning("couldn't use how posted clips did: %s", exc)
    floor = config.MIN_GOOD_SCORE
    # A moment only lifted over the bar by what was learned stays as it was, below it.
    return [b if (c.score >= floor or b.score < floor) else c for c, b in zip(candidates, blended)]


def _select_ai(pid, transcript, sig, options, settings, target, exclude, cancel) -> list[Candidate]:
    from backend.pipeline import select_ai
    from backend.services import secrets

    key = secrets.get_api_key()
    if not key:
        _add_notice(pid, "AI mode is on, but no key is saved, so I used free mode.")
        return []
    model_key = settings.get("ai_model") or config.AI_DEFAULT_MODEL
    model = config.AI_MODELS.get(model_key, config.AI_MODELS[config.AI_DEFAULT_MODEL])["id"]
    from backend.pipeline import boundaries

    from backend.services import budget

    lo, hi = boundaries.length_bounds(options)
    start, end = _range(options, transcript.duration)
    if budget.paused():
        _add_notice(pid, budget.pause_note())
        return []
    need, left = select_ai.estimate(end - start, model_key), budget.cap() - budget.spent()
    if need > left:
        _add_notice(pid, f"Picking this video with AI would cost about {budget.money(need)}, more than the "
                         f"{budget.money(max(0.0, left))} left in this month's AI budget, so I used free mode. "
                         "You can raise the budget in Settings.")
        return []
    try:
        result = select_ai.select_ai(transcript, sig, lo, hi, target, model=model, api_key=key, start=start, end=end,
                                     cancel=cancel, exclude=exclude)
    except Cancelled:
        raise
    except select_ai.AIError as exc:
        log.warning("AI picking failed, using free mode: %s", exc)
        if exc.key_problem:
            bad = friendly("bad_api_key")
            _add_notice(pid, f"{bad.title.rstrip('.')} ({exc.user_message}), so I used free mode for this video.", bad.action, bad.action_label)
        else:
            _add_notice(pid, f"AI picking didn't work ({exc.user_message}), so I used free mode for this video.")
        return []
    log.info("AI picking with %s cost about $%.4f", result.model, result.cost_usd)
    cost = f"${result.cost_usd:.2f}" if result.cost_usd >= 0.01 else "less than 1 cent"
    _add_notice(pid, f"Picked with AI. That cost about {cost} on your Anthropic account.")
    st = budget.status()
    if st["warn"] and not st["paused"]:
        _add_notice(pid, f"{round(st['share'] * 100)}% of this month's AI budget is used "
                         f"({budget.money(st['spent'])} of {budget.money(st['cap'])}).")
    if not result.candidates:
        _add_notice(pid, "The AI found no clear moments, so I used free mode for this video.")
    return result.candidates


def _create_clips(pid: int, candidates: list[Candidate], options: ClipOptions, transcript: Transcript, start_rank: int = 1) -> None:
    from backend.pipeline.captions import default_style

    style = default_style("none" if transcript.no_speech else options.caption_style)
    hooks_on = bool(db.get_setting("hook_new_clips")) and not transcript.no_speech
    made: list[tuple[int, Candidate]] = []
    with db.db() as conn:
        for i, c in enumerate(candidates):
            why = c.why if c.why is not None else explain_clip(pid, transcript, c.start, c.end, c.score, c.source)
            cur = conn.execute(
                "INSERT INTO clips(project_id, rank, title, reason, category, scores, score, start, end, orig_start, orig_end,"
                " shape, framing_mode, caption_style, status, created_at, updated_at, why) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, start_rank + i, c.title, c.reason, c.category, db.dumps(c.scores), c.score, c.start, c.end,
                 c.start, c.end, options.shape, "auto", style.model_dump_json(), "pending", db.now(), db.now(),
                 why.model_dump_json() if why else None),
            )
            made.append((int(cur.lastrowid), c))
    if hooks_on:
        for clip_id, c in made:
            _add_hook(clip_id, c, transcript)


def explain_clip(pid: int, transcript: Transcript, start: float, end: float, score: float,
                 source: str = "free") -> Optional[Why]:
    """What a clip's score is made of, measured from the transcript and the sound (brief section 6.3). For a clip
    without its own breakdown (picked before there was one, or moved to other sentences), the parts describe the
    clip; its score, worked out then, is left as it was and the total says so."""
    from backend.pipeline import select_free

    if transcript.no_speech or not transcript.sentences:
        return None
    pdir = storage.project_dir({"id": pid, "media_dir": _media_dir(pid)})
    sig = load_signals(pdir) or Signals(step=0.5)
    why = select_free.explain(transcript, sig, start, end)
    if why is None:
        return None
    if source != "free" or abs(why.total - score) > 0.5:
        why = why.model_copy(update={"total": round(score, 1), "source": source if source in ("free", "ai", "visual") else "free",
                                     "measured": True})
    return why


def _media_dir(pid: int) -> Optional[str]:
    with db.db() as conn:
        row = conn.execute("SELECT media_dir FROM projects WHERE id=?", (pid,)).fetchone()
    return row["media_dir"] if row else None


def _add_hook(clip_id: int, candidate: Candidate, transcript: Transcript) -> None:
    """Settings > New clips > Hook title: the new clip starts with one (pipeline/hooks.py). Never stops the clip."""
    from backend.pipeline import hooks
    from backend.timeline import store

    try:
        text = hooks.hook_for(candidate, transcript)
        if not text:
            return
        with db.db() as conn:
            doc, _, _ = store.load(conn, clip_id)
            store.save(conn, clip_id, hooks.with_hook(doc, text), None)
    except Exception:  # noqa: BLE001 - the clip matters more than its hook
        log.exception("couldn't add a hook title to clip %s", clip_id)


# --- making clips -----------------------------------------------------------------------------

def _render_pending(pid, pdir, media, transcript, cancel, rep: Optional[Reporter]) -> None:
    with db.db() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM clips WHERE project_id=? AND status IN ('pending','failed') ORDER BY rank", (pid,))]
    for n, clip_id in enumerate(ids):
        cancel.check()
        with db.db() as conn:
            claimed = conn.execute(
                "UPDATE clips SET status='rendering', error=NULL WHERE id=? AND status IN ('pending','failed')", (clip_id,)
            ).rowcount
        if not claimed:
            continue

        def progress(frac: float, framing: bool, n=n) -> None:
            if rep:
                step = STEP_LABELS["framing"] if framing else STEP_LABELS["render"]
                rep.update((n + frac) / max(len(ids), 1), f"Clip {n + 1} of {len(ids)}", step=step)

        make_clip(clip_id, pdir, media, transcript, cancel, progress)


def noise_floor_of(src: Path, doc, cancel: proc.CancelToken = proc.NEVER) -> float:
    """How loud the background of the video is where the edit uses it, if Clean up voice needs to know."""
    from backend.pipeline import probe
    from backend.timeline import audio

    if doc.voice.clean <= 0:
        return audio.NOISE_FLOOR
    return probe.noise_floor(src, [(it.source_in, it.source_out) for it in doc.main().items if it.asset_id == "src"] or [(0.0, 10.0)],
                             cancel=cancel)


def clean_context(doc, platform: Optional[str] = None) -> dict:
    """The compiler's swear word fields for this document: its own choice or the setting for `platform`."""
    from backend.pipeline import clean

    s = clean.settings()
    choice = clean.choice_for(doc, platform, s)
    if choice.audio == "leave" and not choice.stars:
        return {}
    return {"clean": choice, "clean_words": tuple(s.words)}


@dataclasses.dataclass
class Prepared:
    """What an export of a document needs besides the document: the framing of every piece and the compiler's
    context (files, media, fonts, pictures), and the plain subtitles of what is heard."""
    ctx: "compiler.Context"
    plans: dict[str, CropPlan]
    srt: str


def prepare(doc, project_id: int, pdir: Path, media: MediaInfo, transcript: Transcript, temp: Path,
            cancel: proc.CancelToken = proc.NEVER, progress: Callable[[float, bool], None] = lambda f, framing: None,
            platform: Optional[str] = None) -> Prepared:
    """Frame every piece of `doc` and gather what the compiler needs. `progress` goes from 0 to 1. `platform`:
    who the video is for (None: a download), for the swear word choice."""
    from backend.pipeline import captions, clean, framing, probe, speakers
    from backend.timeline import compiler, migrate

    src = storage.source_file(pdir)
    if src is None:
        raise ClipMakerError("source_missing", "the original video is gone")
    out_w, out_h = doc.canvas.width, doc.canvas.height
    sig = load_signals(pdir)
    items = doc.main().items
    with db.db() as conn:
        found = assets.resolve(conn, doc, project_id)
    files = {"src": src, **found.files}
    # Imported videos (more pieces of the edit, insets) are read here; the project's own video already was.
    medias = {"src": media}
    for key, ref in doc.assets.items():
        if ref.kind == "video" and key != "src" and key in files:
            medias[key] = probe.probe(files[key])
    plans: dict[str, CropPlan] = {}
    for n, it in enumerate(items):
        if it.asset_id not in medias:
            raise ClipMakerError("source_missing", "a video this edit uses has been removed")
        mode, manual = migrate.framing_of(it.layout)
        own = it.asset_id == "src"
        plans[it.id] = framing.plan_crop(
            files[it.asset_id], medias[it.asset_id], it.source_in, it.source_out, out_w, out_h, mode=mode, manual=manual,
            cancel=cancel, preview=pdir / "preview" / "preview.mp4" if own else assets.preview_of(files[it.asset_id]),
            scene_cuts=sig.scene_cuts if sig and own else None,
            turns=speakers.turns_between(transcript, it.source_in, it.source_out) if own else None,
        )
        progress((n + 1) / len(items), n + 1 < len(items))
    ctx = compiler.Context(files=files, media=medias, plans=plans, transcript=transcript,
                           **compiler.ffmpeg_facts(ffmpeg.tools().version), tonemap=probe.tonemap_filter(),
                           has_eq=ffmpeg.has_filter("eq"), fonts=found.fonts, image_sizes=found.sizes,
                           noise_floor=noise_floor_of(src, doc, cancel), fonts_dir=temp / "fonts",
                           **clean_context(doc, platform))
    # Plain subtitles of what is heard, on the clip's own time (also across cuts), starred like the captions.
    if ctx.clean is not None and ctx.clean.stars:
        doc = clean.starred(doc, transcript, clean.found(doc, transcript, list(ctx.clean_words)))
    words, origin = compiler.timeline_words(doc, transcript, "src")
    capt = doc.captions()
    edits = {str(n): capt.word_edits[str(i)] for n, i in origin.items() if capt and str(i) in capt.word_edits}
    return Prepared(ctx=ctx, plans=plans, srt=captions.build_srt(words, 0.0, doc.duration, edits))


def make_clip(clip_id: int, pdir: Path, media: MediaInfo, transcript: Transcript,
              cancel: proc.CancelToken, progress: Callable[[float, bool], None] = lambda f, framing: None) -> None:
    """Frame, caption and render one clip. A failure marks only this clip as failed."""
    from backend.pipeline import render
    from backend.timeline import store

    with db.db() as conn:
        clip = dict(conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone())
        doc, _, _ = store.load(conn, clip_id)  # a clip from before the editor gets its document here
    try:
        progress(0.02, True)
        temp = pdir / "temp" / f"clip{clip_id}"
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True, exist_ok=True)
        prep = prepare(doc, clip["project_id"], pdir, media, transcript, temp, cancel,
                       lambda f, framing: progress(0.02 + 0.23 * f, framing))
        out_name = storage.clip_filename(clip["rank"], clip["title"] or f"Clip {clip['rank']}")
        result = render.render_timeline(doc, prep.ctx, temp, cancel=cancel, on_progress=lambda f: progress(0.25 + 0.75 * f, False))
        plan = prep.plans[doc.main().items[0].id]
        clips_dir = pdir / "clips"
        final = clips_dir / out_name
        old = clip.get("output_path")
        # The old file goes, unless it's an export version (those stay until you delete them).
        if old and Path(old) != final and Path(old).parent == clips_dir:
            for p in (Path(old), Path(old).with_suffix(".srt"), Path(old).with_suffix(".jpg")):
                p.unlink(missing_ok=True)
        result.replace(final)
        srt_path = final.with_suffix(".srt")
        srt_path.write_text(prep.srt, encoding="utf-8", newline="\n")  # the same file on every system
        render.poster(final, final.with_suffix(".jpg"))
        with db.db() as conn:
            conn.execute(
                "UPDATE clips SET status='done', error=NULL, output_path=?, srt_path=?, crop_path=?, version=version+1,"
                " updated_at=? WHERE id=?",
                (str(final), str(srt_path), plan.model_dump_json(), db.now(), clip_id),
            )
    except Cancelled:
        with db.db() as conn:
            conn.execute("UPDATE clips SET status=CASE WHEN output_path IS NULL THEN 'pending' ELSE 'done' END WHERE id=?", (clip_id,))
        raise
    except Exception as exc:
        log.exception("clip %s failed", clip_id)
        if isinstance(exc, ClipMakerError):
            err = exc.friendly
        else:
            err = friendly("render_failed", details="".join(traceback.format_exception(exc)))
        with db.db() as conn:
            conn.execute("UPDATE clips SET status='failed', error=?, updated_at=? WHERE id=?",
                         (err.model_dump_json(), db.now(), clip_id))


def _reset_clip_after_cancel(clip_id: int) -> None:
    with db.db() as conn:
        conn.execute(
            "UPDATE clips SET status=CASE WHEN output_path IS NULL THEN 'pending' ELSE 'done' END WHERE id=? AND status='rendering'",
            (clip_id,),
        )


def render_one(job: dict, cancel: proc.CancelToken) -> None:
    """Re-render a single clip after an edit (or a Try again)."""
    clip_id = job["clip_id"]
    project = _project(job["project_id"])
    pdir = storage.project_dir(project)
    media = load_media(pdir)
    transcript = load_transcript(pdir)
    if media is None or transcript is None:
        raise ClipMakerError("source_missing", "project analysis files are missing")
    # Wait if the main pipeline is rendering this clip right now.
    for _ in range(3600):
        with db.db() as conn:
            row = conn.execute("SELECT status FROM clips WHERE id=?", (clip_id,)).fetchone()
        if row is None:
            return
        if row["status"] != "rendering":
            break
        cancel.check()
        time.sleep(0.5)
    with db.db() as conn:
        conn.execute("UPDATE clips SET status='rendering', error=NULL WHERE id=?", (clip_id,))
    rep = Reporter(job["id"], project["id"], {"clips": 1.0}, 1.0)
    rep.current = "clips"
    rep.step = STEP_LABELS["render"]
    make_clip(clip_id, pdir, media, transcript, cancel, lambda f, framing: rep.update(f))


def _moment(pid: int, transcript: Transcript, options: ClipOptions, duration: float, near: dict,
            existing: list[Candidate]) -> list[Candidate]:
    """A clip that starts at the sentence the user chose (a trend's library match), on whole sentences, at the
    project's clip length. Nothing if a clip already covers most of it."""
    from backend.pipeline import boundaries, select_free

    sentences = transcript.sentences
    if transcript.no_speech or not sentences:
        return []
    at = float(near.get("start") or 0.0)
    idx = min(range(len(sentences)), key=lambda i: abs(sentences[i].start - at))
    lo, hi = boundaries.length_bounds(options)
    c = boundaries.snap(Candidate(start=sentences[idx].start, end=sentences[idx].end, first_sentence=idx,
                                  last_sentence=idx), transcript, lo, hi, 0.0, duration)
    if c is None or any(boundaries.overlap_fraction(c, e) >= 0.5 for e in existing):
        return []
    texts = [s.text for s in sentences[c.first_sentence:c.last_sentence + 1]]
    term = " ".join(str(near.get("term") or "").split())[:60]
    pdir = storage.project_dir({"id": pid, "media_dir": _media_dir(pid)})
    why = select_free.explain(transcript, load_signals(pdir) or Signals(step=0.5), c.start, c.end, lo, hi)
    score = why.total if why else 50.0
    reason = f"Talks about “{term}”, rising in your niche this week." if term else "The moment you chose."
    return [c.model_copy(update={"title": select_free.make_title(texts), "reason": reason, "score": score, "why": why,
                                 "category": select_free.guess_category(" ".join(texts), {})})]


def find_more(job: dict, cancel: proc.CancelToken) -> None:
    """Find extra clips using the saved transcript, avoiding the ones already made."""
    project = _project(job["project_id"])
    pid = project["id"]
    pdir = storage.project_dir(project)
    media = load_media(pdir)
    transcript = load_transcript(pdir)
    if media is None or transcript is None:
        raise ClipMakerError("source_missing", "project analysis files are missing")
    options = ClipOptions(**db.loads(project["options"], {}))
    params = db.loads(job.get("params"), {}) or {}
    want = int(params.get("count") or 5)
    settings = db.all_settings()
    rep = Reporter(job["id"], pid, {"select": 0.15, "clips": 0.85}, max(media.duration, 1))
    _set_project(pid, status="working", error=None)
    rep.stage("select")
    with db.db() as conn:
        rows = conn.execute("SELECT start, end, rank FROM clips WHERE project_id=?", (pid,)).fetchall()
    existing = [Candidate(start=r["start"], end=r["end"]) for r in rows]
    max_rank = max((r["rank"] for r in rows), default=0)
    near = params.get("near") if isinstance(params.get("near"), dict) else None
    if near is not None:  # Trends > Make clips from this: the moment the user chose
        candidates = _moment(pid, transcript, options, media.duration, near, existing)
        if not candidates:
            _add_notice(pid, "There's already a clip of that moment, so no new one was made.")
    else:
        candidates = _select(pid, pdir, media, transcript, options, settings, cancel, rep, exclude=existing, want=want)
        if not candidates:
            _add_notice(pid, "I couldn't find any more strong moments in this video.")
    if candidates:
        _create_clips(pid, candidates, options, transcript, start_rank=max_rank + 1)
    rep.finish_stage(media_seconds=0)
    rep.stage("clips", step=STEP_LABELS["framing"])
    _render_pending(pid, pdir, media, transcript, cancel, rep)
    rep.finish_stage(media_seconds=0)
    _finish_project(pid)
