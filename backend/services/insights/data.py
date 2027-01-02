"""The posts ClipMaker reads numbers for, their readings and their fair scores, loaded once (for the Insights
endpoints and the learning model)."""

from __future__ import annotations

from backend import db
from backend.services import insights
from backend.services.insights import maths
from backend.services.plan import clock, rules, slots


class Data:
    def __init__(self) -> None:
        self.now = clock.now()
        self.tz = rules.tz()
        self.h12 = rules.clock_12h()
        with db.db() as conn:
            self.posts = insights.tracked(conn)
            self.snaps = insights._snapshots(conn, [p["id"] for p in self.posts])
            self.load(conn)
        self.base = maths.baselines(self.posts, self.snaps)
        self.scores = {p["id"]: s for p in self.posts if (s := maths.score(p, self.snaps[p["id"]], self.base))}

    def load(self, conn) -> None:
        """More to read in the same connection (the API adds the clips)."""

    def local(self, p: dict) -> tuple[int, int]:
        when = slots.local(p["posted_at"], self.tz)
        return when.hour, when.weekday()
