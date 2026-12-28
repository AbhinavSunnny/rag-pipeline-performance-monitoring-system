"""Secure provisioning of the reauthentication proof secret.

The secret is never defaulted or stored in the repository. It must be supplied
either through a protected secret file or an environment-backed SecretStr;
both configured at once is rejected to avoid ambiguity. Secret material is not
included in error messages or logs.
"""

from __future__ import annotations

import stat
from pathlib import Path

from backend.db.reauth import ReauthProofService
from rag.config import Settings


class ReauthSecretConfigError(RuntimeError):
    """Raised when reauthentication secret/policy configuration is unusable."""


def _read_secret_file(path: Path) -> bytes:
    try:
        info = path.stat()
    except OSError as exc:
        raise ReauthSecretConfigError("reauthentication secret file is unavailable") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ReauthSecretConfigError("reauthentication secret file must be a regular file")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise ReauthSecretConfigError(
            "reauthentication secret file must not be accessible by group or other"
        )
    try:
        data = path.read_bytes().rstrip(b"\r\n")
    except OSError as exc:
        raise ReauthSecretConfigError("reauthentication secret file could not be read") from exc
    if not data:
        raise ReauthSecretConfigError("reauthentication secret file is empty")
    return data


def load_reauth_service(settings: Settings) -> ReauthProofService:
    """Load the HMAC secret fail-closed and return the proof service."""

    env_secret = settings.reauth_hmac_secret
    file_path = settings.reauth_hmac_secret_file
    if env_secret is not None and file_path is not None:
        raise ReauthSecretConfigError(
            "configure either reauth_hmac_secret or reauth_hmac_secret_file, not both"
        )
    if file_path is not None:
        secret_bytes = _read_secret_file(file_path)
    elif env_secret is not None:
        secret_bytes = env_secret.get_secret_value().encode("utf-8")
    else:
        raise ReauthSecretConfigError("reauthentication secret is not configured")
    if len(secret_bytes) < 32:
        raise ReauthSecretConfigError("reauthentication secret must be at least 32 bytes")
    try:
        return ReauthProofService(secret_bytes)
    except ValueError as exc:
        raise ReauthSecretConfigError("reauthentication secret is invalid") from exc


def resolve_reauth_ttl(settings: Settings) -> int:
    """Return the explicitly configured reauthentication TTL (Q-016 open: no default)."""

    ttl = settings.reauth_policy_ttl_seconds
    if ttl is None or ttl <= 0:
        raise ReauthSecretConfigError(
            "reauthentication policy TTL is not configured (Q-016 remains open)"
        )
    return int(ttl)
