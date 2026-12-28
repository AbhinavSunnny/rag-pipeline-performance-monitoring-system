"""ObjectStore interface and local filesystem driver for Step 4."""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import Protocol


class ObjectStoreError(RuntimeError):
    """Raised when an object cannot be stored or resolved."""


class ObjectStore(Protocol):
    def put_bytes(self, key: str, data: bytes) -> str: ...

    def get_bytes(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> None: ...


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalFilesystemObjectStore:
    """Local filesystem driver behind the ObjectStore interface.

    Keys are relative, slash-separated object keys. Parent traversal and
    absolute paths are rejected so tenant/KB-generated keys cannot escape the
    configured local root.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        if not isinstance(key, str) or not key or key.startswith("/") or "\\" in key:
            raise ObjectStoreError("invalid object key")
        parts = key.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ObjectStoreError("invalid object key")
        target = (self.root / Path(*parts)).resolve()
        root_resolved = self.root.resolve()
        if target != root_resolved and root_resolved not in target.parents:
            raise ObjectStoreError("object key escapes store root")
        return target

    def put_bytes(self, key: str, data: bytes) -> str:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, target)
        except OSError as exc:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            raise ObjectStoreError("object write failed") from exc
        return sha256_hex(data)

    def get_bytes(self, key: str) -> bytes:
        target = self._resolve(key)
        try:
            return target.read_bytes()
        except OSError as exc:
            raise ObjectStoreError("object not found") from exc

    def exists(self, key: str) -> bool:
        try:
            return self._resolve(key).is_file()
        except ObjectStoreError:
            return False

    def delete(self, key: str) -> None:
        target = self._resolve(key)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise ObjectStoreError("object delete failed") from exc
