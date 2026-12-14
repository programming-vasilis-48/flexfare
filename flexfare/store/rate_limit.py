"""Polite rate limiter: at most one request per random interval in [min, max] seconds."""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self,
        min_interval: float = 2.0,
        max_interval: float = 4.0,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        if min_interval < 0 or max_interval < min_interval:
            raise ValueError("need 0 <= min_interval <= max_interval")
        self.min_interval = min_interval
        self.max_interval = max_interval
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._lock = threading.Lock()
        self._next_allowed: float | None = None
        self.calls = 0
        self.total_wait = 0.0

    def wait(self) -> float:
        """Block until the next request may go out. Returns seconds waited."""
        with self._lock:
            now = self._clock()
            waited = 0.0
            if self._next_allowed is not None and now < self._next_allowed:
                waited = self._next_allowed - now
                self._sleep(waited)
                now = self._next_allowed
            gap = self._rng.uniform(self.min_interval, self.max_interval)
            self._next_allowed = now + gap
            self.calls += 1
            self.total_wait += waited
            return waited
