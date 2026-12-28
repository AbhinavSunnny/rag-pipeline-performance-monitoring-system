"""Cursor pagination primitives (APIC-03: default 50, max 200)."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from fastapi import Query

from backend.api.errors import ApiError

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def encode_cursor(offset: int) -> str:
    payload = json.dumps({"v": 1, "offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        padding = "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(cursor + padding))
    except Exception as exc:
        raise ApiError(
            422,
            "validation_error",
            "Invalid pagination cursor",
            details=[{"field": "cursor", "reason": "invalid cursor"}],
        ) from exc
    if not isinstance(data, dict) or data.get("v") != 1:
        raise ApiError(
            422,
            "validation_error",
            "Invalid pagination cursor",
            details=[{"field": "cursor", "reason": "invalid cursor"}],
        )
    offset = data.get("offset")
    if not isinstance(offset, int) or offset < 0:
        raise ApiError(
            422,
            "validation_error",
            "Invalid pagination cursor",
            details=[{"field": "cursor", "reason": "invalid cursor"}],
        )
    return offset


@dataclass(frozen=True)
class PageRequest:
    limit: int
    offset: int


def page_request(
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    cursor: str | None = Query(default=None),
) -> PageRequest:
    return PageRequest(limit=limit, offset=decode_cursor(cursor))
