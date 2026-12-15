"""In-process rate limits for shared deployments.

Fixed one-window counters per client address, held in memory: right for the single API
process a shared deployment runs (docs/DEPLOYMENT.md). Several processes or hosts would each
count separately and need a shared store instead. The client address is the connection's
peer, which uvicorn replaces with the X-Forwarded-For client only for proxies listed in
FORWARDED_ALLOW_IPS, so a client cannot choose its own address by sending that header.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _Window:
    started: float
    count: int


class RateLimiter:
    def __init__(
        self,
        limit: int,
        window_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 50_000,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._max_keys = max_keys
        self._windows: dict[str, _Window] = {}

    def hit(self, key: str) -> int | None:
        """Count one request. Returns None if allowed, else the seconds until the next window."""
        now = self._clock()
        window = self._windows.get(key)
        if window is None or now - window.started >= self.window_seconds:
            if window is None and len(self._windows) >= self._max_keys:
                self._evict(now)
            self._windows[key] = _Window(started=now, count=1)
            return None
        if window.count >= self.limit:
            return max(1, math.ceil(window.started + self.window_seconds - now))
        window.count += 1
        return None

    def _evict(self, now: float) -> None:
        """Bound memory: drop finished windows, then the oldest half if a flood of distinct
        addresses still fills the table."""
        self._windows = {
            k: w for k, w in self._windows.items() if now - w.started < self.window_seconds
        }
        if len(self._windows) >= self._max_keys:
            keep = sorted(self._windows.items(), key=lambda item: item[1].started)
            self._windows = dict(keep[len(keep) // 2 :])
