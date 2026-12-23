"""Log to data/logs so problems can be investigated. Never logs the API key."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from backend import config

_KEY = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}")


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "sk-ant-" in msg:
            record.msg = _KEY.sub("sk-ant-…(hidden)", msg)
            record.args = ()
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
