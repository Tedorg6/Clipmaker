"""Stage 4: turn speech into words with timings (faster-whisper), then group words into sentences."""

from __future__ import annotations

import gc
import logging
import re
import shutil
import threading
import wave
from pathlib import Path
from typing import Callable, Iterable, Optional

import numpy as np

from backend import config
from backend.errors import ClipMakerError
from backend.models import Sentence, Transcript, Word
from backend.services import proc

log = logging.getLogger("clipmaker.transcribe")

NO_SPACE_LANGUAGES = {"zh", "ja", "th", "lo", "km", "my", "yue"}
SENTENCE_END = re.compile(r"[.!?。！？…؟]+[\"'”’)\]]*$")
ABBREVIATIONS = {"mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "vs.", "etc.", "e.g.", "i.e.", "jr.", "sr.", "u.s.", "no."}
SAMPLE_RATE = 16000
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


CHUNK_SECONDS = 20 * 60  # long recordings are listened to in pieces, cut at a quiet moment
# Whisper leaves out "um" and "uh" unless the text before shows them. Given this as what came before, it keeps
# them, so the editor's Remove filler words has something to find. English only: in another language an
# English prompt can steer the words toward English.
FILLER_PROMPT = "Umm, let me think, like, hmm... Okay, uh, here's what I'm, um, thinking."
CUT_SEARCH_SECONDS = 60


def read_wav(path: Path) -> tuple[wave.Wave_read, int]:
    """Open the 16 kHz mono 16-bit WAV that the prepare step made."""
    wav = wave.open(str(path), "rb")
    if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != SAMPLE_RATE:
        wav.close()
        raise ValueError(f"unexpected audio format in {path.name}")
    return wav, wav.getnframes()


def _quietest_cut(samples: np.ndarray, search_from: int) -> int:
    """Index of the quietest 0.2 s in samples[search_from:], so a cut never splits a word."""
    win = SAMPLE_RATE // 5
    tail = samples[search_from:]
    n = tail.size // win
    if n < 2:
        return samples.size
    frames = tail[: n * win].astype(np.float32).reshape(n, win)
    energy = (frames * frames).mean(axis=1)
    return search_from + int(np.argmin(energy)) * win + win // 2


def _run(model, audio_path, model_name, lang, duration, cancel, on_progress) -> Transcript:
    """Listen to the WAV in pieces of about 20 minutes (keeps memory low on long videos)."""
    wav, total_frames = read_wav(Path(audio_path))
    total = total_frames / SAMPLE_RATE
    words: list[Word] = []
    detected = lang
    offset_frames = 0
    pending = np.zeros(0, dtype=np.int16)
    try:
        while offset_frames < total_frames:
            cancel.check()
            want = CHUNK_SECONDS * SAMPLE_RATE + CUT_SEARCH_SECONDS * SAMPLE_RATE - pending.size
            data = np.frombuffer(wav.readframes(max(0, want)), dtype="<i2")
            samples = np.concatenate([pending, data]) if pending.size else data
            if samples.size == 0:
                break
            is_last = offset_frames + samples.size >= total_frames
            cut = samples.size if is_last else _quietest_cut(samples, CHUNK_SECONDS * SAMPLE_RATE)
            piece, pending = samples[:cut], samples[cut:]
            chunk_start = offset_frames / SAMPLE_RATE
            audio = piece.astype(np.float32) / 32768.0
            if detected is None:
                detected = str(model.detect_language(audio, vad_filter=True)[0] or "") or None
            segments, info = model.transcribe(
                audio,
                language=detected,
                word_timestamps=True,
                vad_filter=True,
                beam_size=1 if model_name == "base" else 5,
                condition_on_previous_text=False,
                initial_prompt=FILLER_PROMPT if detected == "en" else None,
            )
            if detected is None:
                detected = str(getattr(info, "language", "") or "") or None
            for seg in segments:
                cancel.check()
                for w in seg.words or []:
                    text = (w.word or "").strip()
                    if not text:
                        continue
                    start, end = float(w.start) + chunk_start, float(w.end) + chunk_start
                    if end <= start:
                        end = start + 0.05
                    words.append(Word(text=text, start=round(start, 3), end=round(end, 3),
                                      prob=round(float(w.probability or 0), 3)))
                if on_progress and total > 0:
                    on_progress(min(0.999, (chunk_start + float(seg.end)) / total))
            offset_frames += cut
    finally:
        wav.close()
    return build_transcript(words, language=detected or lang or "", model=model_name, duration=duration or total)


def build_transcript(words: list[Word], *, language: str, model: str, duration: float) -> Transcript:
    words = _clean_words(words)
    sentences = group_sentences(words, language)
    minutes = max(duration / 60.0, 0.5)
    no_speech = len(words) < max(8, 4 * minutes)
    return Transcript(language=language, model=model, duration=duration, words=words, sentences=sentences, no_speech=no_speech)


ATTACH_TO_PREVIOUS = re.compile(r"^(-\w|'(s|t|re|ve|ll|d|m)\b|n't\b|[,.!?;:%)\]}…])", re.I)


def _clean_words(words: Iterable[Word]) -> list[Word]:
    """Sort, join split pieces ("flour" + "-fattened", "don" + "'t"), and make sure timings never overlap."""
    out: list[Word] = []
    for w in sorted(words, key=lambda w: w.start):
        if out and ATTACH_TO_PREVIOUS.match(w.text) and w.start - out[-1].end < 0.3:
            prev = out[-1]
            out[-1] = prev.model_copy(update={"text": prev.text + w.text, "end": max(prev.end, w.end),
                                              "prob": min(prev.prob, w.prob)})
            continue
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
        # Another voice takes over: a new sentence, even without a full stop.
        handover = not last and w.speaker is not None and words[i + 1].speaker is not None and words[i + 1].speaker != w.speaker
        if last or ends or gap >= pause_split or handover:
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
        voices = [w.speaker for w in words[a:b + 1] if w.speaker is not None]
        speaker = max(set(voices), key=voices.count) if voices else None
        sentences.append(Sentence(id=idx, start=words[a].start, end=words[b].end, text=text, first_word=a, last_word=b,
                                  speaker=speaker))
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
