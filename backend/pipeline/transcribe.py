"""Stage 4: turn speech into words with timings (faster-whisper), then group words into sentences."""

from __future__ import annotations

import gc
import logging
import re
import shutil
import threading
from pathlib import Path
from typing import Callable, Iterable, Optional

from backend import config
from backend.errors import ClipMakerError
from backend.models import Sentence, Transcript, Word
from backend.services import proc

log = logging.getLogger("clipmaker.transcribe")

NO_SPACE_LANGUAGES = {"zh", "ja", "th", "lo", "km", "my", "yue"}
SENTENCE_END = re.compile(r"[.!?。！？…؟]+[\"'”’)\]]*$")
ABBREVIATIONS = {"mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "vs.", "etc.", "e.g.", "i.e.", "jr.", "sr.", "u.s.", "no."}
REQUIRED_FILES = ("model.bin", "config.json", "tokenizer.json")


def joiner(language: str) -> str:
    return "" if language in NO_SPACE_LANGUAGES else " "


# --- the speech models on disk --------------------------------------------------------

def model_dir(name: str) -> Path:
    return config.MODELS_DIR / f"whisper-{name}"


def model_ready(name: str) -> bool:
    d = model_dir(name)
    return all((d / f).exists() for f in REQUIRED_FILES) and any(d.glob("vocabulary.*"))


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def default_quality() -> str:
    return "best" if cuda_available() else "balanced"


def resolve_quality(setting: Optional[str]) -> str:
    return setting if setting in config.SPEECH_MODELS else default_quality()


def model_name_for(quality: Optional[str]) -> str:
    return config.SPEECH_MODELS[resolve_quality(quality)]["name"]


def download_size_bytes(name: str) -> Optional[int]:
    """Ask Hugging Face how big the model files are (None if offline)."""
    try:
        from huggingface_hub import HfApi

        info = HfApi().model_info(config.SPEECH_REPOS[name], files_metadata=True, timeout=15)
        wanted = [s for s in info.siblings if _wanted(s.rfilename)]
        return sum(int(s.size or 0) for s in wanted) or None
    except Exception:
        return None


def _wanted(filename: str) -> bool:
    return filename in ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json") or filename.startswith("vocabulary.")


def download_model(name: str) -> Path:
    """Download a speech model into data/models. Safe to call again after a failure."""
    from huggingface_hub import snapshot_download

    target = model_dir(name)
    target.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        config.SPEECH_REPOS[name],
        local_dir=str(target),
        allow_patterns=["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"],
    )
    if not model_ready(name):
        raise ClipMakerError("speech_model_missing", f"{name} model files incomplete after download")
    shutil.rmtree(target / ".cache", ignore_errors=True)
    return target


# --- loading -----------------------------------------------------------------------------

_model_lock = threading.Lock()
_model = None
_model_key: tuple[str, str] | None = None


def load_model(name: str, device: str):
    global _model, _model_key
    from faster_whisper import WhisperModel

    with _model_lock:
        if _model is not None and _model_key == (name, device):
            return _model
        release_model()
        if not model_ready(name):
            raise ClipMakerError("speech_model_missing", name)
        compute = "float16" if device == "cuda" else "int8"
        _model = WhisperModel(
            str(model_dir(name)),
            device=device,
            compute_type=compute,
            cpu_threads=config.cpu_threads(),
        )
        _model_key = (name, device)
        return _model


def release_model() -> None:
    global _model, _model_key
    _model = None
    _model_key = None
    gc.collect()


# --- transcribing ------------------------------------------------------------------------

def transcribe(
    audio_path: Path,
    model_name: str,
    *,
    language: Optional[str] = None,
    duration: float = 0.0,
    cancel: proc.CancelToken = proc.NEVER,
    on_progress: Optional[Callable[[float], None]] = None,
) -> Transcript:
    """Transcribe a 16 kHz mono WAV file. Falls back from GPU to CPU if CUDA libraries are missing."""
    lang = None if not language or language == "auto" else language
    devices = ["cuda", "cpu"] if cuda_available() else ["cpu"]
    last_error: Exception | None = None
    for device in devices:
        try:
            model = load_model(model_name, device)
            return _run(model, audio_path, model_name, lang, duration, cancel, on_progress)
        except (RuntimeError, OSError) as exc:
            msg = str(exc).lower()
            if device == "cuda" and any(k in msg for k in ("cuda", "cublas", "cudnn", "libcu", "gpu")):
                log.warning("GPU speech recognition failed, using the CPU instead: %s", exc)
                release_model()
                last_error = exc
                continue
            raise
    raise RuntimeError(f"speech recognition failed: {last_error}")


def _run(model, audio_path, model_name, lang, duration, cancel, on_progress) -> Transcript:
    segments, info = model.transcribe(
        str(audio_path),
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        beam_size=1 if model_name == "base" else 5,
        condition_on_previous_text=False,
    )
    total = duration or float(getattr(info, "duration", 0) or 0)
    words: list[Word] = []
    for seg in segments:
        cancel.check()
        for w in seg.words or []:
            text = (w.word or "").strip()
            if not text:
                continue
            start, end = float(w.start), float(w.end)
            if end <= start:
                end = start + 0.05
            words.append(Word(text=text, start=round(start, 3), end=round(end, 3), prob=round(float(w.probability or 0), 3)))
        if on_progress and total > 0:
            on_progress(min(0.999, float(seg.end) / total))
    language = str(getattr(info, "language", "") or lang or "")
    return build_transcript(words, language=language, model=model_name, duration=total)


def build_transcript(words: list[Word], *, language: str, model: str, duration: float) -> Transcript:
    words = _clean_words(words)
    sentences = group_sentences(words, language)
    minutes = max(duration / 60.0, 0.5)
    no_speech = len(words) < max(8, 4 * minutes)
    return Transcript(language=language, model=model, duration=duration, words=words, sentences=sentences, no_speech=no_speech)


def _clean_words(words: Iterable[Word]) -> list[Word]:
    """Sort, and make sure word timings never overlap (whisper occasionally overlaps them)."""
    out: list[Word] = []
    for w in sorted(words, key=lambda w: w.start):
        if out and w.start < out[-1].end:
            mid = (out[-1].start + w.end) / 2
            boundary = max(out[-1].start + 0.01, min(w.start, mid))
            out[-1] = out[-1].model_copy(update={"end": round(boundary, 3)})
            w = w.model_copy(update={"start": round(max(boundary, w.start), 3)})
            if w.end <= w.start:
                w = w.model_copy(update={"end": round(w.start + 0.05, 3)})
        out.append(w)
    return out


def group_sentences(
    words: list[Word],
    language: str = "en",
    *,
    pause_split: float = 1.0,
    max_words: int = 45,
    max_seconds: float = 16.0,
) -> list[Sentence]:
    """Group words into sentences by punctuation and pauses. Sentence ids are 0, 1, 2... in order."""
    if not words:
        return []
    groups: list[tuple[int, int]] = []
    start = 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        gap = 0.0 if last else words[i + 1].start - w.end
        ends = bool(SENTENCE_END.search(w.text)) and w.text.lower() not in ABBREVIATIONS
        count = i - start + 1
        too_long = count >= max_words or (w.end - words[start].start) >= max_seconds
        if last or ends or gap >= pause_split:
            groups.append((start, i))
            start = i + 1
        elif too_long:
            cut = _best_cut(words, start, i)
            groups.append((start, cut))
            start = cut + 1
    if start < len(words):
        groups.append((start, len(words) - 1))
    sep = joiner(language)
    sentences = []
    for idx, (a, b) in enumerate(groups):
        text = sep.join(w.text for w in words[a:b + 1]).strip()
        sentences.append(Sentence(id=idx, start=words[a].start, end=words[b].end, text=text, first_word=a, last_word=b))
    return sentences


def _best_cut(words: list[Word], a: int, b: int) -> int:
    """Where to split an over-long sentence: after a comma if possible, else at the biggest pause."""
    lo = a + max(3, (b - a) // 3)
    best, best_score = b, -1.0
    for j in range(lo, b):
        gap = words[j + 1].start - words[j].end
        score = gap + (0.6 if words[j].text.endswith((",", ";", ":", "，", "、")) else 0.0)
        if score > best_score:
            best, best_score = j, score
    return best
