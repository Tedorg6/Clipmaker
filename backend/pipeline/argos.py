"""Offline translation with Argos Translate's models (free mode of brief section 5.5).

An Argos package (.argosmodel) is a zip holding a CTranslate2 model and a SentencePiece tokenizer. ClipMaker runs
those two directly: CTranslate2 is already here for listening (faster-whisper), and the argostranslate library
itself would pull in PyTorch and Stanza (over half a gigabyte) only to split text into sentences, which caption
lines already are. Models are downloaded when asked, one language direction at a time, into data/models/translate,
from the official package index. Directions Argos has no model for go through English, as Argos itself does."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from backend import config
from backend.services import proc
from backend.errors import ClipMakerError

log = logging.getLogger(__name__)

INDEX_URL = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
DOWNLOAD_HOSTS = {"argos-net.com"}
MAX_PACKAGE = 600 * 1024 * 1024  # bytes: the largest packages are about 200 MB
MAX_UNPACKED = 1200 * 1024 * 1024
# Sentence splitters bundled in packages (Stanza's are PyTorch pickles): caption lines are already sentences, so
# these are never unpacked, let alone loaded.
SKIPPED = {"stanza", "spacy", "minisbd"}
BUNDLED_INDEX = config.ASSETS_DIR / "argos-index.json"  # a copy of the official index, MIT or CC0 like its source


def _open(url: str, timeout: float):
    """GET with an honest name: the package host's firewall turns away Python's default user agent."""
    req = urllib.request.Request(url, headers={"User-Agent": f"ClipMaker/{config.APP_VERSION}"})
    return urllib.request.urlopen(req, timeout=timeout)


def root() -> Path:
    return config.MODELS_DIR / "translate"


# --- the package index --------------------------------------------------------------------------------------


def _index_file() -> Path:
    return root() / "index.json"


def index(refresh: bool = False) -> list[dict]:
    """The official list of packages. Showing it never goes online: it is the copy saved at the last download, or
    the one that ships with ClipMaker. refresh=True fetches the current list first, which only a download the
    person asked for does (so links that moved still work)."""
    f = _index_file()
    if refresh:
        try:
            with _open(INDEX_URL, 20) as r:
                raw = r.read(5 * 1024 * 1024)
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError("not a list")
            root().mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".part")
            tmp.write_bytes(raw)
            tmp.replace(f)
        except Exception as exc:  # offline, or the index moved: use the saved copy
            log.info("couldn't fetch the translation package index: %s", exc)
    if not f.is_file():
        f = BUNDLED_INDEX
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("type", "translate") == "translate"
            and isinstance(p.get("from_code"), str) and isinstance(p.get("to_code"), str)]


def _package(src: str, dst: str, packages: Optional[list[dict]] = None) -> Optional[dict]:
    for p in packages if packages is not None else index():
        if p["from_code"] == src and p["to_code"] == dst:
            return p
    return None


def route(src: str, dst: str, packages: Optional[list[dict]] = None) -> Optional[list[tuple[str, str]]]:
    """The directions needed for src -> dst: one, or two through English. None if Argos can't do it."""
    packages = packages if packages is not None else index()
    if src == dst:
        return []
    if _package(src, dst, packages):
        return [(src, dst)]
    if src != "en" and dst != "en" and _package(src, "en", packages) and _package("en", dst, packages):
        return [(src, "en"), ("en", dst)]
    return None


# --- installed models ---------------------------------------------------------------------------------------


def _dir(src: str, dst: str) -> Path:
    return root() / f"{src}_{dst}"


def installed(src: str, dst: str) -> bool:
    d = _dir(src, dst)
    return (d / "model" / "model.bin").is_file() and ((d / "sentencepiece.model").is_file() or (d / "bpe.model").is_file())


def installed_pairs() -> list[tuple[str, str]]:
    if not root().is_dir():
        return []
    out = []
    for d in sorted(root().iterdir()):
        if d.is_dir() and "_" in d.name:
            src, dst = d.name.split("_", 1)
            if installed(src, dst):
                out.append((src, dst))
    return out


def license_text(src: str, dst: str) -> str:
    """The package's own README (it names the data the model was trained on and its licenses)."""
    for name in ("README.md", "README", "LICENSE", "LICENSE.md"):
        f = _dir(src, dst) / name
        if f.is_file():
            return f.read_text(encoding="utf-8", errors="replace")[:20000]
    return ""


_LICENSES = [(r"CC[- ]BY[- ]SA[- ]?4\.0", "CC BY-SA 4.0"), (r"CC[- ]BY[- ]NC", "CC BY-NC (no commercial use)"),
             (r"CC[- ]BY[- ]?4\.0", "CC BY 4.0"), (r"\bCC0\b", "CC0"), (r"\bMIT\b", "MIT"), (r"Apache", "Apache 2.0")]


def license_name(src: str, dst: str) -> str:
    """The license the package's README names for the model, or "" when it names none. (The README also credits
    Stanza, whose models ClipMaker never unpacks, so only lines about the model itself count.)"""
    text = license_text(src, dst)
    for line in text.splitlines():
        if "stanza" in line.lower():
            continue
        for pattern, name in _LICENSES:
            if re.search(pattern, line, re.IGNORECASE):
                return name
    return ""


def remove(src: str, dst: str) -> None:
    shutil.rmtree(_dir(src, dst), ignore_errors=True)


# --- downloading --------------------------------------------------------------------------------------------

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def job(src: str, dst: str) -> Optional[dict]:
    with _jobs_lock:
        j = _jobs.get(f"{src}_{dst}")
        return dict(j) if j else None


def _url(p: dict) -> Optional[str]:
    for link in p.get("links") or []:
        u = urlparse(str(link))
        if u.scheme == "https" and u.hostname in DOWNLOAD_HOSTS:
            return str(link)
    return None


def start_install(src: str, dst: str) -> dict:
    """Download and unpack one direction in the background; job() reports progress."""
    key = f"{src}_{dst}"
    with _jobs_lock:
        cur = _jobs.get(key)
        if cur and cur["state"] == "running":
            return dict(cur)
        _jobs[key] = {"state": "running", "done": 0, "total": None, "error": None}
    threading.Thread(target=_install, args=(src, dst), daemon=True, name=f"argos-{key}").start()
    return job(src, dst) or {}


def _set(key: str, **kw) -> None:
    with _jobs_lock:
        _jobs[key].update(kw)


def _install(src: str, dst: str) -> None:
    key = f"{src}_{dst}"
    try:
        p = _package(src, dst, index(refresh=True))
        url = _url(p) if p else None
        if not url:
            raise ClipMakerError("unexpected", f"no Argos package for {src} to {dst}",
                                 message="There's no offline model for that language yet.")
        root().mkdir(parents=True, exist_ok=True)
        part = root() / f"{key}.argosmodel.part"
        with _open(url, 60) as r, part.open("wb") as out:
            total = r.headers.get("Content-Length")
            total_n = int(total) if total and total.isdigit() else None
            if total_n and total_n > MAX_PACKAGE:
                raise ClipMakerError("unexpected", f"package too big: {total_n}", message="That model is bigger than expected, so it wasn't downloaded.")
            _set(key, total=total_n)
            done = 0
            while True:
                chunk = r.read(1024 * 1024)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_PACKAGE:
                    raise ClipMakerError("unexpected", "package too big", message="That model is bigger than expected, so it wasn't downloaded.")
                out.write(chunk)
                _set(key, done=done)
        _unpack(part, _dir(src, dst))
        part.unlink(missing_ok=True)
        if not installed(src, dst):
            remove(src, dst)
            raise ClipMakerError("unexpected", "package has no CTranslate2 model with a SentencePiece or BPE tokenizer",
                                 message="That model came in a form ClipMaker can't use.")
        _set(key, state="done")
        log.info("installed the offline translation model %s", key)
    except Exception as exc:
        msg = exc.friendly.message if isinstance(exc, ClipMakerError) else \
            "The download didn't finish. Check the internet connection and try again."
        log.warning("offline translation model %s failed: %r", key, exc)
        (root() / f"{key}.argosmodel.part").unlink(missing_ok=True)
        _set(key, state="failed", error=msg)


def _unpack(archive: Path, target: Path) -> None:
    """Unzip a package into `target`, refusing anything that would land outside it."""
    tmp = target.with_name(target.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as z:
            names = [i for i in z.infolist() if not i.is_dir()]
            if sum(i.file_size for i in names) > MAX_UNPACKED:
                raise ClipMakerError("unexpected", "package unpacks too big", message="That model is bigger than expected, so it wasn't installed.")
            tops = {i.filename.split("/", 1)[0] for i in names}
            strip = len(tops) == 1 and all("/" in i.filename for i in names)
            for i in names:
                rel = i.filename.split("/", 1)[1] if strip else i.filename
                if rel.split("/", 1)[0] in SKIPPED:
                    continue
                dest = (tmp / rel).resolve()
                if not str(dest).startswith(str(tmp.resolve()) + os.sep):
                    raise ClipMakerError("unexpected", f"unsafe path in package: {i.filename!r}", message="That model file looks wrong, so it wasn't installed.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, dest.open("wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
        shutil.rmtree(target, ignore_errors=True)
        tmp.replace(target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --- translating ----------------------------------------------------------------------------------------------

class _SentencePiece:
    def __init__(self, model: Path):
        import sentencepiece

        self.sp = sentencepiece.SentencePieceProcessor(model_file=str(model))

    def encode(self, text: str) -> list[str]:
        return self.sp.encode(text, out_type=str)

    def decode(self, tokens: list[str]) -> str:
        # As Argos decodes: newer packages' target pieces can keep the SentencePiece space mark after decoding.
        return self.sp.decode_pieces(tokens).replace("\u2581", " ")


class _Bpe:
    """Moses tokenizing and BPE subwords, for the packages converted from OPUS-MT, exactly as Argos does it."""

    def __init__(self, codes: Path, src: str, dst: str):
        from sacremoses import MosesDetokenizer, MosesPunctNormalizer, MosesTokenizer
        from subword_nmt.apply_bpe import BPE

        self.normalizer = MosesPunctNormalizer(src)
        self.tokenizer = MosesTokenizer(src)
        self.detokenizer = MosesDetokenizer(dst)
        with codes.open(encoding="utf-8") as f:
            self.bpe = BPE(f)

    def encode(self, text: str) -> list[str]:
        words = " ".join(self.tokenizer.tokenize(self.normalizer.normalize(text)))
        return self.bpe.segment_tokens(words.strip("\r\n ").split(" "))

    def decode(self, tokens: list[str]) -> str:
        return self.detokenizer.detokenize(" ".join(tokens).replace("@@ ", "").split(" "))


_loaded: dict[str, tuple[object, object, Optional[str]]] = {}
_load_lock = threading.Lock()


def _model(src: str, dst: str):
    key = f"{src}_{dst}"
    with _load_lock:
        if key not in _loaded:
            import ctranslate2

            d = _dir(src, dst)
            meta = {}
            try:
                meta = json.loads((d / "metadata.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            threads = max(1, min(4, (os.cpu_count() or 2) // 2))
            tr = ctranslate2.Translator(str(d / "model"), device="cpu", compute_type="auto", intra_threads=threads)
            tok = _SentencePiece(d / "sentencepiece.model") if (d / "sentencepiece.model").is_file() else _Bpe(d / "bpe.model", src, dst)
            prefix = meta.get("target_prefix") or None
            _loaded[key] = (tr, tok, prefix if isinstance(prefix, str) and prefix else None)
        return _loaded[key]


def _one_step(texts: list[str], src: str, dst: str, cancel: proc.CancelToken) -> list[str]:
    tr, tok, prefix = _model(src, dst)
    out: list[str] = []
    for at in range(0, len(texts), 16):
        cancel.check()
        batch = texts[at:at + 16]
        tokens = [tok.encode(t) for t in batch]
        kw = {"target_prefix": [[prefix]] * len(batch)} if prefix else {}
        res = tr.translate_batch(tokens, beam_size=4, max_decoding_length=200, replace_unknowns=True,
                                 length_penalty=0.2, **kw)
        for r in res:
            hyp = list(r.hypotheses[0])
            if prefix and hyp and hyp[0] == prefix:
                hyp = hyp[1:]
            out.append(" ".join(tok.decode(hyp).split()))
    return out


def translate(texts: list[str], src: str, dst: str, cancel: Optional[proc.CancelToken] = None) -> list[str]:
    cancel = cancel or proc.CancelToken()
    steps = route(src, dst)
    if steps is None:
        raise ClipMakerError("unexpected", f"no Argos route {src}->{dst}", message="There's no offline model for that language yet.")
    missing = [s for s in steps if not installed(*s)]
    if missing:
        raise ClipMakerError("unexpected", f"missing {missing}", message="Download the offline model for that language first.")
    out = list(texts)
    for s, d in steps:
        out = _one_step(out, s, d, cancel)
    return out
