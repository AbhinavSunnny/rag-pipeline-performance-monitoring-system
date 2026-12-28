"""Server-side OIDC login helpers for the Streamlit thin client.

Pending login bindings are kept in server-side memory only and are keyed by the
opaque OIDC state. Nothing here exposes provider tokens, session cookies or
CSRF tokens to the browser.
"""

from __future__ import annotations

import html
import threading
import time
import urllib.parse
from collections.abc import Callable, Mapping
from typing import Any


class OidcRedirectError(ValueError):
    """Raised when an OIDC redirect target is not a safe HTTPS/localhost URL."""


def parse_oidc_callback(params: Mapping[str, Any]) -> dict[str, str | None]:
    """Extract state/code/error from Streamlit query parameters safely."""

    def _value(name: str) -> str | None:
        raw = params.get(name)
        if isinstance(raw, (list, tuple)):
            raw = raw[0] if raw else None
        if not isinstance(raw, str):
            return None
        value = raw.strip()
        return value or None

    return {
        "state": _value("state"),
        "code": _value("code"),
        "error": _value("error"),
    }


def state_from_authorization_url(url: str) -> str | None:
    parsed = urllib.parse.urlparse(url)
    values = urllib.parse.parse_qs(parsed.query).get("state")
    if not values:
        return None
    state = values[0].strip()
    return state or None


def authorization_redirect_html(url: str) -> str:
    """Return a safe meta-refresh and fallback link for an OIDC redirect."""

    parsed = urllib.parse.urlparse(url)
    allowed_host = parsed.hostname in ("127.0.0.1", "localhost")
    if (
        not (parsed.scheme == "https" or (parsed.scheme == "http" and allowed_host))
        or not parsed.netloc
    ):
        raise OidcRedirectError("OIDC authorization URL must use HTTPS or localhost")
    escaped = html.escape(url, quote=True)
    return (
        f'<meta http-equiv="refresh" content="0; url={escaped}">'
        f'<p><a href="{escaped}" target="_self">Continue sign-in</a></p>'
    )


class PendingLoginStore:
    """Single-process server-side store for OIDC browser-binding cookies."""

    def __init__(
        self, ttl_seconds: float = 600.0, clock: Callable[[], float] | None = None
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock or time.monotonic
        self._entries: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        for key, (_, expires_at) in list(self._entries.items()):
            if expires_at <= now:
                self._entries.pop(key, None)

    def put(self, state: str, binding_cookie: str) -> None:
        if not state or not binding_cookie:
            raise ValueError("OIDC state and binding cookie are required")
        now = self._clock()
        with self._lock:
            self._prune(now)
            self._entries[state] = (binding_cookie, now + self._ttl_seconds)

    def pop(self, state: str) -> str | None:
        if not state:
            return None
        now = self._clock()
        with self._lock:
            self._prune(now)
            entry = self._entries.pop(state, None)
        if entry is None:
            return None
        binding_cookie, expires_at = entry
        if expires_at <= now:
            return None
        return binding_cookie

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


DEFAULT_PENDING_LOGINS = PendingLoginStore()
