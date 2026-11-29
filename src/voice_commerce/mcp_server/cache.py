"""TTL cache for web.search (settings.web_cache_ttl_s, spec: 60–300 s). Owner: B (EdwardHuang777).

Key = (provider, mode, normalized query, max_results), where the query is lowercased and whitespace-collapsed,
so "Crayola  Puzzle" and "crayola puzzle" share one entry. Only successful outputs are stored (errors are never
cached), entries expire after the TTL, and the cache is bounded (least-recently-used entries are evicted first).
Thread-safe: the server runs tool calls on worker threads.
"""
from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Generic, TypeVar

V = TypeVar("V")


def normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query).strip().lower()


class TTLCache(Generic[V]):
    def __init__(self, ttl_s: float, max_entries: int = 512, clock: Callable[[], float] = time.monotonic):
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self._clock = clock
        self._data: OrderedDict[tuple, tuple[float, V]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple) -> V | None:
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            stored_at, value = item
            if self._clock() - stored_at >= self.ttl_s:
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def put(self, key: tuple, value: V) -> None:
        with self._lock:
            self._data[key] = (self._clock(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)
