"""Independent dependency health registry for ITER-004 Step 1.

Health checks are callable probes with explicit healthy/degraded/unhealthy/
unknown states and last-success timestamps. Checks run off the request path;
exceptions become unhealthy states with safe error class names only.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class DependencyHealth:
    dependency: str
    state: str = "unknown"
    last_checked_at: str | None = None
    last_success_at: str | None = None
    last_failure_at: str | None = None
    last_error: str | None = None
    consecutive_failures: int = 0
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "dependency": self.dependency,
            "state": self.state,
            "last_checked_at": self.last_checked_at,
            "last_success_at": self.last_success_at,
            "last_failure_at": self.last_failure_at,
            "last_error": self.last_error,
            "consecutive_failures": self.consecutive_failures,
            "detail": self.detail,
        }


class DependencyHealthRegistry:
    """Tracks dependency state without depending on the serving path."""

    def __init__(self) -> None:
        self._checks: dict[str, Callable[[], bool | str]] = {}
        self._states: dict[str, DependencyHealth] = {}
        self._lock = threading.Lock()

    def register(self, dependency: str, check: Callable[[], bool | str]) -> None:
        with self._lock:
            self._checks[dependency] = check
            self._states.setdefault(dependency, DependencyHealth(dependency=dependency))

    def check(self, dependency: str) -> DependencyHealth:
        with self._lock:
            probe = self._checks.get(dependency)
            state = self._states[dependency]
        now = _now()
        state.last_checked_at = now
        if probe is None:
            state.state = "unknown"
            state.detail = "check_not_registered"
            return state
        try:
            result = probe()
        except Exception as exc:
            state.state = "unhealthy"
            state.last_failure_at = now
            state.last_error = exc.__class__.__name__
            state.consecutive_failures += 1
            state.detail = None
            return state
        if result is True or result == "healthy":
            state.state = "healthy"
            state.last_success_at = now
            state.consecutive_failures = 0
            state.last_error = None
            state.detail = None
        elif result == "degraded":
            state.state = "degraded"
            state.consecutive_failures += 1
        elif result == "unknown":
            state.state = "unknown"
        else:
            state.state = "unhealthy"
            state.last_failure_at = now
            state.consecutive_failures += 1
            state.detail = "check_returned_false"
        return state

    def check_all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            names = list(self._checks)
            states = dict(self._states)
        for name in names:
            states[name] = self.check(name)
        return {name: state.as_dict() for name, state in sorted(states.items())}

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {name: state.as_dict() for name, state in sorted(self._states.items())}
