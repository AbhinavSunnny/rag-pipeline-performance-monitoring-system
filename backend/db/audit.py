"""Append-only per-tenant audit chain, outbox delivery and Ed25519 anchors.

Hash input follows approved data model revision 0.6 §13.1:
- canonical UTF-8 JSON with sorted keys, no insignificant whitespace, explicit nulls;
- domain prefix ``audit-chain-v1\\0`` followed by the previous hash bytes;
- SHA-256 hex digest stored in ``audit_event.event_hash``.

The first event in a tenant chain uses 32 zero bytes (64 hex zeros) as the
previous hash. Sequence allocation is serialized per tenant with a
transaction-scoped advisory lock.
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy import Connection, text

AUDIT_DOMAIN_PREFIX = b"audit-chain-v1\x00"
GENESIS_PREVIOUS_HASH = "0" * 64
HASH_ALG = "sha256"
HASH_FORMAT_VERSION = 1


class AuditError(ValueError):
    """Raised for invalid audit-chain operations."""


def _utc_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_event_bytes(event: dict[str, Any]) -> bytes:
    """Return the canonical JSON bytes for the hash input fields."""

    payload = {
        "event_id": event["event_id"],
        "tenant_id": event["tenant_id"],
        "chain_seq": event["chain_seq"],
        "occurred_at": _utc_timestamp(event["occurred_at"]),
        "actor_id": event.get("actor_id"),
        "action": event["action"],
        "object_type": event["object_type"],
        "object_id": event["object_id"],
        "before_ref": event.get("before_ref"),
        "after_ref": event.get("after_ref"),
        "version_ids": event.get("version_ids") or {},
        "correlation_id": event.get("correlation_id"),
        "approval_id": event.get("approval_id"),
        "outcome": event["outcome"],
        "hash_alg": HASH_ALG,
        "hash_format_version": HASH_FORMAT_VERSION,
        "previous_event_hash": event["previous_event_hash"],
    }
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_event_hash(previous_event_hash: str, event: dict[str, Any]) -> str:
    """Compute SHA-256 over the domain prefix, previous hash bytes and event JSON."""

    if len(previous_event_hash) != 64:
        raise AuditError("previous_event_hash must be 64 hex characters")
    try:
        previous_bytes = bytes.fromhex(previous_event_hash)
    except ValueError as exc:
        raise AuditError("previous_event_hash must be valid hex") from exc
    digest = hashlib.sha256()
    digest.update(AUDIT_DOMAIN_PREFIX)
    digest.update(previous_bytes)
    digest.update(canonical_event_bytes(event))
    return digest.hexdigest()


def _row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row._mapping)


def append_audit_event(
    connection: Connection,
    *,
    tenant_id: str,
    action: str,
    object_type: str,
    object_id: str,
    outcome: str,
    actor_id: str | None = None,
    before_ref: str | None = None,
    after_ref: str | None = None,
    version_ids: dict[str, Any] | None = None,
    correlation_id: str | None = None,
    approval_id: str | None = None,
    occurred_at: datetime | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    """Append one audit event idempotently in the caller's transaction."""

    event_id = event_id or f"evt_{uuid.uuid4().hex}"
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": f"audit:{tenant_id}"},
    )

    existing = (
        connection.execute(
            text("SELECT * FROM audit_event WHERE event_id = :event_id"),
            {"event_id": event_id},
        )
        .mappings()
        .first()
    )
    if existing is not None:
        if existing["tenant_id"] != tenant_id:
            raise AuditError("event_id is already in use")
        return dict(existing)

    last = (
        connection.execute(
            text(
                "SELECT chain_seq, event_hash FROM audit_event "
                "WHERE tenant_id = :tenant_id ORDER BY chain_seq DESC LIMIT 1"
            ),
            {"tenant_id": tenant_id},
        )
        .mappings()
        .first()
    )
    chain_seq = int(last["chain_seq"]) + 1 if last else 1
    previous_hash = str(last["event_hash"]) if last else GENESIS_PREVIOUS_HASH
    occurred_at = occurred_at or datetime.now(UTC)

    event: dict[str, Any] = {
        "event_id": event_id,
        "tenant_id": tenant_id,
        "chain_seq": chain_seq,
        "occurred_at": occurred_at,
        "actor_id": actor_id,
        "action": action,
        "object_type": object_type,
        "object_id": object_id,
        "before_ref": before_ref,
        "after_ref": after_ref,
        "version_ids": version_ids or {},
        "correlation_id": correlation_id,
        "approval_id": approval_id,
        "outcome": outcome,
        "previous_event_hash": previous_hash,
    }
    event_hash = compute_event_hash(previous_hash, event)
    event["event_hash"] = event_hash

    connection.execute(
        text(
            """
            INSERT INTO audit_event (
                event_id, tenant_id, chain_seq, occurred_at, actor_id, action,
                object_type, object_id, before_ref, after_ref, version_ids,
                correlation_id, approval_id, outcome, hash_alg,
                hash_format_version, previous_event_hash, event_hash
            ) VALUES (
                :event_id, :tenant_id, :chain_seq, :occurred_at, :actor_id, :action,
                :object_type, :object_id, :before_ref, :after_ref,
                CAST(:version_ids AS jsonb), :correlation_id, :approval_id,
                :outcome, :hash_alg, :hash_format_version, :previous_event_hash, :event_hash
            )
            """
        ),
        {
            **event,
            "version_ids": json.dumps(event["version_ids"], sort_keys=True),
            "hash_alg": HASH_ALG,
            "hash_format_version": HASH_FORMAT_VERSION,
        },
    )
    return event


def verify_audit_chain(
    connection: Connection,
    tenant_id: str,
    *,
    anchor_id: str | None = None,
    public_key: Ed25519PublicKey | None = None,
) -> dict[str, Any]:
    """Recompute the per-tenant chain and compare it with a trusted anchor when supplied.

    Without an anchor the result is only locally verified (``anchor_status`` is
    ``unanchored``). A signed anchor is comparison evidence: mismatches in the
    anchored prefix, or an anchor beyond the current chain (truncation), fail
    verification. A database-resident signed_checkpoint anchor is reported as
    ``db_anchored``, not as external protection; only an anchor whose recorded
    method is ``external_store`` is reported as externally anchored.
    """

    rows = (
        connection.execute(
            text("SELECT * FROM audit_event WHERE tenant_id = :tenant_id ORDER BY chain_seq"),
            {"tenant_id": tenant_id},
        )
        .mappings()
        .all()
    )
    previous_hash = GENESIS_PREVIOUS_HASH
    checked = 0
    first_mismatch: int | None = None
    expected_seq = 1
    hash_by_seq: dict[int, str] = {}
    for row in rows:
        checked += 1
        event = dict(row)
        computed = compute_event_hash(previous_hash, event)
        if (
            int(row["chain_seq"]) != expected_seq
            or row["previous_event_hash"] != previous_hash
            or computed != row["event_hash"]
        ):
            first_mismatch = int(row["chain_seq"])
            break
        previous_hash = str(row["event_hash"])
        hash_by_seq[expected_seq] = previous_hash
        expected_seq += 1

    result: dict[str, Any] = {
        "checked_count": checked,
        "result": "pass" if first_mismatch is None else "mismatch",
        "first_mismatch_seq": first_mismatch,
        "head_hash": previous_hash if first_mismatch is None else None,
        "head_seq": expected_seq - 1 if first_mismatch is None else None,
        "anchor_status": "unanchored",
        "externally_anchored": False,
    }

    if anchor_id is None:
        return result
    if public_key is None:
        raise AuditError("public_key is required to verify an audit anchor")

    anchor = (
        connection.execute(
            text("SELECT * FROM audit_head_anchor WHERE anchor_id = :anchor_id"),
            {"anchor_id": anchor_id},
        )
        .mappings()
        .first()
    )
    if anchor is None or anchor["tenant_id"] != tenant_id:
        result["result"] = "mismatch"
        result["anchor_status"] = "anchor_missing"
        return result
    if not verify_audit_anchor(connection, anchor_id=anchor_id, public_key=public_key):
        result["result"] = "mismatch"
        result["anchor_status"] = "anchor_signature_invalid"
        return result

    anchor_seq = int(anchor["chain_seq"])
    anchored_hash = hash_by_seq.get(anchor_seq)
    if first_mismatch is not None or anchored_hash is None or anchored_hash != anchor["head_hash"]:
        result["result"] = "mismatch"
        result["anchor_status"] = "anchor_mismatch"
        if anchored_hash is None and first_mismatch is None:
            result["first_mismatch_seq"] = anchor_seq
        result["externally_anchored"] = anchor["anchor_method"] == "external_store"
        return result

    result["anchor_status"] = (
        "anchored_external" if anchor["anchor_method"] == "external_store" else "db_anchored"
    )
    result["externally_anchored"] = anchor["anchor_method"] == "external_store"
    result["anchor_chain_seq"] = anchor_seq
    return result


def enqueue_audit_outbox(
    connection: Connection,
    *,
    tenant_id: str,
    payload: dict[str, Any],
    outbox_id: str | None = None,
) -> str:
    """Enqueue a cross-store audit payload; event_id must be present."""

    if "event_id" not in payload:
        raise AuditError("outbox payload requires event_id")
    if "tenant_id" in payload and payload["tenant_id"] != tenant_id:
        raise AuditError("outbox payload tenant_id does not match outbox tenant_id")
    payload = {**payload, "tenant_id": tenant_id}
    existing = (
        connection.execute(
            text("SELECT outbox_id, tenant_id FROM audit_outbox WHERE event_id = :event_id"),
            {"event_id": payload["event_id"]},
        )
        .mappings()
        .first()
    )
    if existing is not None:
        if existing["tenant_id"] != tenant_id:
            raise AuditError("event_id is already in use by another tenant outbox entry")
        return str(existing["outbox_id"])
    outbox_id = outbox_id or f"outbox_{uuid.uuid4().hex}"
    connection.execute(
        text(
            """
            INSERT INTO audit_outbox (outbox_id, tenant_id, event_id, payload, status, attempts)
            VALUES (:outbox_id, :tenant_id, :event_id, CAST(:payload AS jsonb), 'pending', 0)
            ON CONFLICT (event_id) DO NOTHING
            """
        ),
        {
            "outbox_id": outbox_id,
            "tenant_id": tenant_id,
            "event_id": payload["event_id"],
            "payload": json.dumps(payload, default=str, sort_keys=True),
        },
    )
    return outbox_id


def deliver_audit_outbox(connection: Connection, outbox_id: str) -> dict[str, Any] | None:
    """Deliver one outbox payload into the audit chain idempotently."""

    row = (
        connection.execute(
            text("SELECT * FROM audit_outbox WHERE outbox_id = :outbox_id FOR UPDATE"),
            {"outbox_id": outbox_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AuditError("outbox record not found")
    if row["status"] == "sent":
        existing = (
            connection.execute(
                text(
                    "SELECT * FROM audit_event WHERE event_id = :event_id "
                    "AND tenant_id = :tenant_id"
                ),
                {"event_id": row["event_id"], "tenant_id": row["tenant_id"]},
            )
            .mappings()
            .first()
        )
        return dict(existing) if existing else None

    payload = dict(row["payload"])
    if "tenant_id" in payload and payload["tenant_id"] != row["tenant_id"]:
        raise AuditError("outbox payload tenant_id does not match outbox row tenant_id")
    payload["tenant_id"] = row["tenant_id"]
    occurred = payload.get("occurred_at")
    if isinstance(occurred, str):
        occurred = datetime.fromisoformat(occurred.replace("Z", "+00:00"))
    event = append_audit_event(
        connection,
        tenant_id=payload["tenant_id"],
        event_id=payload["event_id"],
        action=payload["action"],
        object_type=payload["object_type"],
        object_id=payload["object_id"],
        outcome=payload["outcome"],
        actor_id=payload.get("actor_id"),
        before_ref=payload.get("before_ref"),
        after_ref=payload.get("after_ref"),
        version_ids=payload.get("version_ids") or {},
        correlation_id=payload.get("correlation_id"),
        approval_id=payload.get("approval_id"),
        occurred_at=occurred,
    )
    connection.execute(
        text(
            """
            UPDATE audit_outbox
            SET status = 'sent', attempts = attempts + 1,
                published_at = now(), last_error = NULL
            WHERE outbox_id = :outbox_id
            """
        ),
        {"outbox_id": outbox_id},
    )
    return event


def sign_audit_anchor(
    connection: Connection,
    *,
    tenant_id: str,
    private_key: Ed25519PrivateKey,
    anchor_id: str | None = None,
    anchor_ref: str | None = None,
    anchor_method: str = "signed_checkpoint",
) -> dict[str, Any]:
    """Create a signed anchor for the current tenant chain head."""

    head = (
        connection.execute(
            text(
                "SELECT chain_seq, event_hash FROM audit_event "
                "WHERE tenant_id = :tenant_id ORDER BY chain_seq DESC LIMIT 1"
            ),
            {"tenant_id": tenant_id},
        )
        .mappings()
        .first()
    )
    if head is None:
        raise AuditError("cannot anchor an empty audit chain")
    anchor_id = anchor_id or f"anchor_{uuid.uuid4().hex}"
    message = f"{tenant_id}:{head['chain_seq']}:{head['event_hash']}".encode()
    signature = base64.b64encode(private_key.sign(message)).decode("ascii")
    connection.execute(
        text(
            """
            INSERT INTO audit_head_anchor (
                anchor_id, tenant_id, chain_seq, head_hash, anchor_method,
                anchor_ref, signature
            ) VALUES (
                :anchor_id, :tenant_id, :chain_seq, :head_hash, :anchor_method,
                :anchor_ref, :signature
            )
            """
        ),
        {
            "anchor_id": anchor_id,
            "tenant_id": tenant_id,
            "chain_seq": int(head["chain_seq"]),
            "head_hash": str(head["event_hash"]),
            "anchor_method": anchor_method,
            "anchor_ref": anchor_ref or f"local-dev://{tenant_id}/{anchor_id}",
            "signature": signature,
        },
    )
    return {
        "anchor_id": anchor_id,
        "chain_seq": int(head["chain_seq"]),
        "head_hash": head["event_hash"],
    }


def verify_audit_anchor(
    connection: Connection, *, anchor_id: str, public_key: Ed25519PublicKey
) -> bool:
    """Verify an anchor's Ed25519 signature against its recorded head."""

    row = (
        connection.execute(
            text("SELECT * FROM audit_head_anchor WHERE anchor_id = :anchor_id"),
            {"anchor_id": anchor_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        return False
    message = f"{row['tenant_id']}:{row['chain_seq']}:{row['head_hash']}".encode()
    try:
        public_key.verify(base64.b64decode(row["signature"]), message)
    except Exception:
        return False
    return True
