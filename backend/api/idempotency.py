"""Idempotency-Key helper backed by the tenant-scoped idempotency_record table."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from backend.api.errors import ApiError


def request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_key(key: str | None) -> str | None:
    if key is None:
        return None
    if not key.strip() or len(key) > 200:
        raise ApiError(400, "malformed_request", "Idempotency-Key header is invalid")
    return key


def lookup_idempotent(
    connection: Connection, *, tenant_id: str, key: str, payload_hash: str
) -> dict[str, Any] | None:
    row = (
        connection.execute(
            text(
                """
                SELECT * FROM idempotency_record
                WHERE tenant_id = :tenant_id AND scope = 'api_request'
                  AND idempotency_key = :idempotency_key
                FOR UPDATE
                """
            ),
            {"tenant_id": tenant_id, "idempotency_key": key},
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    if row["request_hash"] != payload_hash:
        raise ApiError(409, "idempotency_conflict", "Idempotency-Key payload mismatch")
    if row["state"] != "completed" or not row["result_ref"]:
        raise ApiError(409, "idempotency_conflict", "Request is already in progress")
    try:
        stored = json.loads(row["result_ref"])
    except Exception as exc:
        raise ApiError(409, "idempotency_conflict", "Stored idempotent result is invalid") from exc
    if not isinstance(stored, dict):
        raise ApiError(409, "idempotency_conflict", "Stored idempotent result is invalid")
    return stored


def save_idempotent(
    connection: Connection,
    *,
    tenant_id: str,
    key: str,
    payload_hash: str,
    result: dict[str, Any],
) -> None:
    connection.execute(
        text(
            """
            INSERT INTO idempotency_record (
                idempotency_id, tenant_id, scope, idempotency_key, request_hash,
                state, result_ref
            ) VALUES (
                :idempotency_id, :tenant_id, 'api_request', :idempotency_key,
                :request_hash, 'completed', :result_ref
            )
            ON CONFLICT (tenant_id, scope, idempotency_key) DO NOTHING
            """
        ),
        {
            "idempotency_id": f"idem_{uuid.uuid4().hex}",
            "tenant_id": tenant_id,
            "idempotency_key": key,
            "request_hash": payload_hash,
            "result_ref": json.dumps(result, sort_keys=True, default=str),
        },
    )
