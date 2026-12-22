from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter for auth, upload, and chat routes."""

    def __init__(self, max_requests: int = 30, window_sec: float = 60.0, max_keys: int = 4096) -> None:
        self.max_requests = max(1, max_requests)
        self.window_sec = max(1.0, window_sec)
        self.max_keys = max(128, max_keys)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def _evict_stale(self, cutoff: float) -> None:
        stale = [k for k, dq in self._hits.items() if not dq or dq[-1] <= cutoff]
        for k in stale:
            del self._hits[k]
        while len(self._hits) >= self.max_keys:
            oldest = next(iter(self._hits))
            del self._hits[oldest]

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_sec
        with self._lock:
            if key not in self._hits and len(self._hits) >= self.max_keys:
                self._evict_stale(cutoff)
            dq = self._hits.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                retry_after = max(1, int(dq[0] + self.window_sec - now) + 1)
                return False, retry_after
            dq.append(now)
            return True, 0
