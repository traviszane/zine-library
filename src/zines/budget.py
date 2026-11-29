"""Daily Gemini request cap. Every provider attempt (retries included) calls Budget.take()."""

from __future__ import annotations

import json
import time
from pathlib import Path


class CapReached(Exception):
    """The daily request cap is used up. Work stops and resumes on the next run."""


class Budget:
    def __init__(self, cap: int, used: int = 0, min_interval: float = 0.0, *, sleep=time.sleep, clock=time.monotonic):
        self.cap = cap
        self.used_before = used
        self.used = used
        self.min_interval = min_interval
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None

    @property
    def remaining(self) -> int:
        return max(self.cap - self.used, 0)

    @property
    def used_this_run(self) -> int:
        return self.used - self.used_before

    def take(self) -> None:
        if self.used >= self.cap:
            raise CapReached(f"daily cap of {self.cap} Gemini requests reached")
        if self.min_interval and self._last is not None:
            wait = self.min_interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()
        self.used += 1


class Ledger:
    """Requests used per UTC day, persisted in data/usage/requests.json."""

    def __init__(self, path: Path):
        self.path = path
        self.days: dict[str, int] = json.loads(path.read_text()) if path.is_file() else {}

    def used(self, day: str) -> int:
        return int(self.days.get(day, 0))

    def record(self, day: str, used: int) -> None:
        self.days[day] = used
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(dict(sorted(self.days.items())), indent=2) + "\n")
