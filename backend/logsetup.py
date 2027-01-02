"""Log to data/logs so problems can be investigated. Never logs the API key or account tokens: nothing logs them
on purpose, and this filter hides anything that looks like one anyway (brief section 7.2)."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from backend import config

_KEY = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}")
_SECRETS = (
    (re.compile(r"([?&](?:access_token|refresh_token|client_secret|code|code_verifier|fb_exchange_token|input_token|token)=)[^&\s\"']+"), r"\1(hidden)"),
    (re.compile(r"\b(Bearer|OAuth)\s+[A-Za-z0-9._~+/=|-]{8,}"), r"\1 (hidden)"),
    (re.compile(r"(\"(?:access_token|refresh_token|client_secret|id_token)\"\s*:\s*\")[^\"]+"), r"\1(hidden)"),
)


def redact(msg: str) -> str:
    """The text with the API key and anything that looks like a token hidden."""
    if "sk-ant-" in msg:
        msg = _KEY.sub("sk-ant-…(hidden)", msg)
    for pattern, replacement in _SECRETS:
        msg = pattern.sub(replacement, msg)
    return msg


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        hidden = redact(msg)
        if hidden != msg:
            record.msg = hidden
            record.args = ()
        if record.exc_info and record.exc_info[1] is not None:  # an error's own text can quote a request address
            text = logging.Formatter().formatException(record.exc_info)
            hidden = redact(text)
            if hidden != text:
                record.exc_text = hidden
                record.exc_info = None
        return True


def setup(name: str, level: int = logging.INFO) -> None:
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(getattr(h, "_clipmaker", False) for h in root.handlers):
        return
    handler = RotatingFileHandler(config.LOGS_DIR / f"{name}.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(_Redact())
    handler._clipmaker = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)
    for noisy in ("httpx", "httpx2", "httpcore", "urllib3", "huggingface_hub", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
