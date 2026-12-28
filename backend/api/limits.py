"""Optional per-identity rate-limit hook (in-memory single-process implementation)."""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import Request

from backend.api.context import Principal
from backend.api.errors import ApiError


class RateLimiter:
    def __init__(self, limit_per_minute: int | None) -> None:
        self.limit_per_minute = limit_per_minute
        self._entries: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        if self.limit_per_minute is None:
            return True, 0
        now = time.monotonic()
        with self._lock:
            bucket = self._entries.setdefault(key, deque())
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= self.limit_per_minute:
                retry_after = max(1, int(60 - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
        return True, 0


def enforce_rate_limit(request: Request, principal: Principal) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    allowed, retry_after = limiter.check(f"{principal.tenant_id}:{principal.actor_id}")
    if not allowed:
        raise ApiError(
            429,
            "rate_limited",
            "Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
