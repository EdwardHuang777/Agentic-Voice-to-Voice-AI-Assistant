"""Token-bucket rate limiting per tool. Owner: B (EdwardHuang777).

Each bucket holds up to `per_minute` tokens and refills continuously at `per_minute / 60` tokens per second, so
short bursts are allowed and the long-run rate is capped. When a bucket is empty the caller gets the number of
seconds until the next token, which the tool returns as `ToolError(error="rate_limited", retry_after_s=...)`.

    web.search: settings.web_rate_limit_per_min, charged only for upstream API calls (cache hits are free),
                because its job is to protect the search provider's quota.
    rag.search: settings.rag_rate_limit_per_min, charged per call (a call can send one embedding request).
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable


class TokenBucket:
    def __init__(self, per_minute: float, clock: Callable[[], float] = time.monotonic):
        if per_minute <= 0:
            raise ValueError("per_minute must be positive")
        self.capacity = float(per_minute)
        self.refill_per_s = per_minute / 60.0
        self._clock = clock
        self._tokens = self.capacity
        self._updated = clock()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self.capacity, self._tokens + (now - self._updated) * self.refill_per_s)
        self._updated = now

    def try_acquire(self) -> tuple[bool, float]:
        """Take one token. Returns (True, 0.0), or (False, seconds until a token is available)."""
        with self._lock:
            self._refill()
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return True, 0.0
            return False, round((1.0 - self._tokens) / self.refill_per_s, 2)
