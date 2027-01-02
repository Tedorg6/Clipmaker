"""Who is speaking (brief section 6.1): tell the voices in a video apart, offline.

sherpa-onnx runs two small models, downloaded once, the first time they are needed:
- speaker segmentation: pyannote segmentation 3.0 (MIT, CNRS), converted to ONNX by the sherpa-onnx project;
- speaker embeddings: 3D-Speaker CAM++ trained on VoxCeleb (Apache 2.0; the VoxCeleb data is CC BY 4.0).
Only those two downloads leave the computer; the sound never does.

The work runs in a program of its own (`diarize_file`, started by `find_turns`): sherpa-onnx holds Python's
lock while it works and can't be stopped half way, and a separate program can be stopped at once on Cancel.
Its answer is a list of turns (start, end, speaker); `assign` gives every word and sentence its speaker.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("clipmaker.speakers")


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    size: int


HF = "https://huggingface.co/csukuangfj"
SEGMENTATION = ModelFile("speaker-segmentation-3.0-int8.onnx",
                         f"{HF}/sherpa-onnx-pyannote-segmentation-3-0/resolve/main/model.int8.onnx",
                         "d582f4b4c6b48205de7e0643c57df0df5615a3c176189be3fc461e9d18827b5d", 1_540_506)
EMBEDDING = ModelFile("speaker-embedding-campplus-en-voxceleb-16k.onnx",
                      f"{HF}/speaker-embedding-models/resolve/main/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx",
                      "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5", 29_596_979)
MODELS = (SEGMENTATION, EMBEDDING)
SIZE_MB = round(sum(m.size for m in MODELS) / 1e6)

COLORS = ["#F59E0B", "#38BDF8", "#F472B6", "#4ADE80", "#A78BFA", "#FB923C", "#2DD4BF", "#F87171"]
MERGE_GAP = 0.5  # seconds: the same voice again after a shorter pause is one turn
MIN_SHARE = 0.02  # a "voice" with less of the talking than this (and under MIN_SECONDS) is a mistake
MIN_SECONDS = 3.0
WORD_REACH = 1.0  # a word outside every turn takes the nearest turn's speaker if it is this close


# --- models -------------------------------------------------------------------------------------------------

def models_dir() -> Path:
    from backend import config

    return config.MODELS_DIR / "speakers"


def model_path(m: ModelFile) -> Path:
    return models_dir() / m.name


def models_ready() -> bool:
    return all(model_path(m).is_file() and model_path(m).stat().st_size == m.size for m in MODELS)


def download_models(cancel=None, on_progress: Callable[[float, str], None] = lambda f, msg: None) -> None:
    """Fetch the two models (checked against their known size and checksum). Raises on any problem."""
    from backend.errors import Cancelled

    models_dir().mkdir(parents=True, exist_ok=True)
    total = sum(m.size for m in MODELS)
    done = 0
    for m in MODELS:
        dest = model_path(m)
        if dest.is_file() and dest.stat().st_size == m.size:
            done += m.size
            continue
        tmp = dest.with_suffix(".part")
        digest = hashlib.sha256()
        with urllib.request.urlopen(m.url, timeout=60) as resp, open(tmp, "wb") as f:
            while chunk := resp.read(1 << 16):
                if cancel is not None and cancel.cancelled:
                    f.close()
                    tmp.unlink(missing_ok=True)
                    raise Cancelled()
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                on_progress(min(0.99, done / total), f"Getting the speaker finder ({done / 1e6:.0f} of {total / 1e6:.0f} MB)")
        if tmp.stat().st_size != m.size or digest.hexdigest() != m.sha256:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"the download of {m.name} was incomplete or changed")
        tmp.replace(dest)


# --- the separate program -------------------------------------------------------------------------------------

def command(wav: Path, out: Path) -> list[str]:
    """How to start the separate program: the desktop app's own program with the "speakers" part, or Python."""
    from backend import config

    args = [str(wav), str(out), str(model_path(SEGMENTATION)), str(model_path(EMBEDDING))]
    if config.FROZEN:
        return [sys.executable, "speakers", *args]
    return [sys.executable, "-m", "backend.pipeline.speakers", *args]


def find_turns(wav: Path, temp: Path, cancel, on_progress: Callable[[float], None] = lambda f: None) -> list[tuple[float, float, int]]:
    """Run the separate program on a 16 kHz mono WAV file. Stops it at once when cancelled."""
    from backend import config
    from backend.services import proc

    temp.mkdir(parents=True, exist_ok=True)
    out = temp / "turns.json"
    out.unlink(missing_ok=True)

    def line(text: str) -> None:
        if text.startswith("PROGRESS "):
            try:
                a, b = text.split()[1:3]
                on_progress(int(a) / max(int(b), 1))
            except ValueError:
                pass

    env = dict(os.environ)
    if not config.FROZEN:
        env["PYTHONPATH"] = str(config.ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    result = proc.run(command(wav, out), cwd=config.ROOT if not config.FROZEN else None, cancel=cancel,
                      on_stdout_line=line, env=env)
    if result.returncode != 0 or not out.exists():
        raise RuntimeError(f"telling the speakers apart failed: {result.stderr[-500:]}")
    raw = json.loads(out.read_text(encoding="utf-8"))
    return [(float(s), float(e), int(k)) for s, e, k in raw]


def diarize_file(wav: str, out: str, segmentation: str, embedding: str) -> None:
    """The separate program: read the WAV, find the turns, write them as JSON. Progress lines on stdout."""
    import wave

    import numpy as np
    import sherpa_onnx

    threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=segmentation), num_threads=threads),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=embedding, num_threads=threads),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=0.5),
        min_duration_on=0.3, min_duration_off=0.5)
    if not cfg.validate():
        raise SystemExit("the speaker models are missing or damaged")
    sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)
    with wave.open(wav) as w:
        if w.getframerate() != sd.sample_rate or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit("expected 16 kHz mono 16-bit sound")
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

    def progress(done: int, total: int) -> int:
        print(f"PROGRESS {done} {total}", flush=True)
        return 0

    turns = [(round(r.start, 3), round(r.end, 3), int(r.speaker)) for r in sd.process(samples, callback=progress).sort_by_start_time()]
    tmp = out + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(turns, f)
    os.replace(tmp, out)


# --- turns to speakers -------------------------------------------------------------------------------------------

def tidy(turns: list[tuple[float, float, int]]) -> list[tuple[float, float, int]]:
    """Voices numbered in the order they first speak, tiny "voices" folded into their neighbours, and the same
    voice after a short pause joined into one turn."""
    turns = sorted((float(s), float(e), int(k)) for s, e, k in turns if e > s)
    if not turns:
        return []
    talk: dict[int, float] = {}
    for s, e, k in turns:
        talk[k] = talk.get(k, 0.0) + e - s
    total = sum(talk.values())
    real = {k for k, v in talk.items() if v >= MIN_SECONDS or v >= MIN_SHARE * total}
    if not real:
        real = {max(talk, key=lambda k: talk[k])}
    fixed: list[tuple[float, float, int]] = []
    for n, (s, e, k) in enumerate(turns):
        if k not in real:  # the nearest turn of a real voice takes it
            before = next((t for t in reversed(turns[:n]) if t[2] in real), None)
            after = next((t for t in turns[n + 1:] if t[2] in real), None)
            pick = min((t for t in (before, after) if t is not None), key=lambda t: min(abs(t[1] - s), abs(t[0] - e)))
            k = pick[2]
        fixed.append((s, e, k))
    order: dict[int, int] = {}
    for _, _, k in fixed:
        order.setdefault(k, len(order))
    merged: list[tuple[float, float, int]] = []
    for s, e, k in fixed:
        k = order[k]
        if merged and merged[-1][2] == k and s - merged[-1][1] < MERGE_GAP:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e), k)
        else:
            merged.append((s, e, k))
    return [(round(s, 3), round(e, 3), k) for s, e, k in merged]


def speaker_near(turns: list[tuple[float, float, int]], start: float, end: float, first: int = 0) -> Optional[int]:
    """The speaker of the turn that overlaps start..end most, else the nearest turn within WORD_REACH. `first`:
    where to start looking in the (sorted) turns."""
    best, best_overlap = None, 0.0
    nearest, nearest_d = None, WORD_REACH
    for n in range(first, len(turns)):
        s, e, k = turns[n]
        if s > end + WORD_REACH:
            break
        overlap = min(e, end) - max(s, start)
        if overlap > best_overlap:
            best, best_overlap = k, overlap
        d = max(s - end, start - e, 0.0)
        if d < nearest_d:
            nearest, nearest_d = k, d
    return best if best is not None else nearest


def assign(transcript, turns: list[tuple[float, float, int]], old_names: Optional[dict[int, str]] = None):
    """A copy of `transcript` with each word's and sentence's speaker, the speakers and their turns. Sentences are
    grouped again, so a new voice starts a new sentence."""
    from backend.models import Speaker
    from backend.pipeline.transcribe import group_sentences

    turns = tidy(turns)
    words = []
    lo = 0
    for w in transcript.words:
        while lo < len(turns) and turns[lo][1] < w.start - WORD_REACH:
            lo += 1
        words.append(w.model_copy(update={"speaker": speaker_near(turns, w.start, w.end, lo)}))
    talk: dict[int, float] = {}
    for s, e, k in turns:
        talk[k] = talk.get(k, 0.0) + e - s
    names = old_names or {}
    speakers = [Speaker(id=k, name=names.get(k, ""), color=COLORS[k % len(COLORS)], seconds=round(talk[k], 1))
                for k in sorted(talk)]
    sentences = group_sentences(words, transcript.language) if words else []
    return transcript.model_copy(update={"words": words, "sentences": sentences, "speakers": speakers,
                                         "turns": turns, "speakers_checked": True})


def shares(transcript, start: float, end: float) -> list[tuple[int, float]]:
    """Who talks in start..end, as (speaker id, share of the words), most first."""
    counts: dict[int, int] = {}
    n = 0
    for w in transcript.words:
        if w.end <= start or w.start >= end:
            continue
        n += 1
        if w.speaker is not None:
            counts[w.speaker] = counts.get(w.speaker, 0) + 1
    return sorted(((k, round(v / n, 3)) for k, v in counts.items()), key=lambda kv: -kv[1]) if n else []


def turns_between(transcript, start: float, end: float) -> list[tuple[float, float, int]]:
    """The turns inside start..end, in seconds from `start` (what framing follows)."""
    return [(round(max(s, start) - start, 3), round(min(e, end) - start, 3), k)
            for s, e, k in transcript.turns if e > start and s < end]


def label(transcript, speaker: Optional[int]) -> str:
    for sp in transcript.speakers:
        if sp.id == speaker:
            return sp.label
    return ""


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.stderr.write("usage: speakers <wav> <out.json> <segmentation.onnx> <embedding.onnx>\n")
        sys.exit(2)
    diarize_file(*sys.argv[1:5])
