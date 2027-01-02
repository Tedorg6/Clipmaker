"""The plan's clock: wall-clock time in UTC seconds (brief section 15.2).

The browser tests can move it forward: with CLIPMAKER_TEST_CLOCK=1 (set only by tests/e2e_serve.py) the number of
seconds in `test-clock.json` in the data folder is added, so a test can reach a post's time without waiting.
"""

from __future__ import annotations

import json
import os
import time

from backend import config

TEST_ENV = "CLIPMAKER_TEST_CLOCK"
TEST_FILE = "test-clock.json"


def testing() -> bool:
    return os.environ.get(TEST_ENV) == "1"


def now() -> float:
    t = time.time()
    if testing():
        try:
            t += float(json.loads((config.DATA_DIR / TEST_FILE).read_text(encoding="utf-8"))["offset"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return t


# How often the worker runs the scheduler. The brief asks for every minute; every 15 seconds costs nothing and
# keeps "Approve" and the catch-up rule prompt.
TICK = 2.0 if testing() else 15.0
