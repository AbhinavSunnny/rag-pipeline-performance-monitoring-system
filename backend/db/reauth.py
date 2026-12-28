"""Session-bound, purpose-bound, single-use reauthentication proofs for approvals.

Proofs are HMAC-SHA256 signed tokens bound to tenant, actor, session and a
specific approval decision purpose. They are short-lived using a TTL supplied
by the caller's approved policy (Q-016 remains unresolved: no default TTL is
invented here), stored only as a token hash, and consumed atomically once.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text


class ReauthError(ValueError):
    """Raised when a reauthentication proof is invalid or already used."""


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def approval_purpose(approval_id: str, action_type: str, target_type: str, target_id: str) -> str:
    """Return the exact purpose bound to one approval decision."""

    return f"approval:{approval_id}:{action_type}:{target_type}:{target_id}"


class ReauthProofService:
    """Issue and consume trusted reauthentication proofs."""

    def __init__(self, secret: bytes) -> None:
        if len(secret) < 32:
            raise ValueError("reauthentication proof secret must be at least 32 bytes")
        self._secret = secret

    def _sign(self, encoded_payload: str) -> str:
        digest = hmac.new(self._secret, encoded_payload.encode("ascii"), hashlib.sha256).digest()
        return _b64encode(digest)

    def issue(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        actor_id: str,
        session_id: str,
        purpose: str,
        ttl_seconds: int,
        proof_id: str | None = None,
    ) -> str:
        """Issue a proof after the IdP has actually reauthenticated the session.

        ``ttl_seconds`` is mandatory; no policy default is assumed (Q-016 open).
        """

        token, _, _ = self.issue_with_claims(
            connection,
            tenant_id=tenant_id,
            actor_id=actor_id,
            session_id=session_id,
            purpose=purpose,
            ttl_seconds=ttl_seconds,
            proof_id=proof_id,
        )
        return token

    def issue_with_claims(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        actor_id: str,
        session_id: str,
        purpose: str,
        ttl_seconds: int,
        proof_id: str | None = None,
    ) -> tuple[str, datetime, datetime]:
        """Issue a proof and return ``(token, issued_at, expires_at)``."""

        if not session_id or not purpose:
            raise ReauthError("session_id and purpose are required")
        if ttl_seconds <= 0:
            raise ReauthError("ttl_seconds must be positive and supplied by policy")
        actor = (
            connection.execute(
                text("SELECT tenant_id FROM actor WHERE actor_id = :actor_id"),
                {"actor_id": actor_id},
            )
            .mappings()
            .first()
        )
        if actor is None or actor["tenant_id"] != tenant_id:
            raise ReauthError("actor does not belong to the proof tenant")

        proof_id = proof_id or f"reauth_{uuid.uuid4().hex}"
        issued_at = datetime.now(UTC).replace(microsecond=0)
        expires_at = issued_at + timedelta(seconds=ttl_seconds)
        payload = {
            "v": 1,
            "jti": proof_id,
            "tenant_id": tenant_id,
            "actor_id": actor_id,
            "session_id": session_id,
            "purpose": purpose,
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
        }
        encoded_payload = _b64encode(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        token = f"{encoded_payload}.{self._sign(encoded_payload)}"
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        connection.execute(
            text(
                """
                INSERT INTO reauthentication_proof (
                    proof_id, token_hash, tenant_id, actor_id, session_id,
                    purpose, issued_at, expires_at
                ) VALUES (
                    :proof_id, :token_hash, :tenant_id, :actor_id, :session_id,
                    :purpose, :issued_at, :expires_at
                )
                """
            ),
            {
                "proof_id": proof_id,
                "token_hash": token_hash,
                "tenant_id": tenant_id,
                "actor_id": actor_id,
                "session_id": session_id,
                "purpose": purpose,
                "issued_at": issued_at,
                "expires_at": expires_at,
            },
        )
        return token, issued_at, expires_at

    def consume(
        self,
        connection: Connection,
        *,
        token: str,
        tenant_id: str,
        actor_id: str,
        session_id: str,
        purpose: str,
        decision_id: str,
    ) -> str:
        """Verify and atomically consume a proof for one decision."""

        try:
            encoded_payload, signature = token.split(".", 1)
        except ValueError as exc:
            raise ReauthError("malformed reauthentication proof") from exc
        expected_signature = self._sign(encoded_payload)
        if not hmac.compare_digest(signature, expected_signature):
            raise ReauthError("reauthentication proof signature is invalid")
        try:
            payload: dict[str, Any] = json.loads(_b64decode(encoded_payload))
        except Exception as exc:
            raise ReauthError("reauthentication proof payload is invalid") from exc

        proof_id = str(payload.get("jti", ""))
        if (
            payload.get("v") != 1
            or payload.get("tenant_id") != tenant_id
            or payload.get("actor_id") != actor_id
            or payload.get("session_id") != session_id
            or payload.get("purpose") != purpose
        ):
            raise ReauthError("reauthentication proof does not match tenant/actor/session/purpose")

        now = datetime.now(UTC)
        try:
            issued_at = datetime.fromtimestamp(int(payload["iat"]), tz=UTC)
            expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
        except (KeyError, TypeError, ValueError) as exc:
            raise ReauthError("reauthentication proof timestamps are invalid") from exc
        if issued_at > now or now >= expires_at:
            raise ReauthError("reauthentication proof is expired or not yet valid")

        row = (
            connection.execute(
                text("SELECT * FROM reauthentication_proof WHERE proof_id = :proof_id FOR UPDATE"),
                {"proof_id": proof_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ReauthError("reauthentication proof was not issued")
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        if (
            row["token_hash"] != token_hash
            or row["tenant_id"] != tenant_id
            or row["actor_id"] != actor_id
            or row["session_id"] != session_id
            or row["purpose"] != purpose
        ):
            raise ReauthError("reauthentication proof record does not match")
        if row["used_at"] is not None:
            raise ReauthError("reauthentication proof has already been used")
        row_expires = row["expires_at"]
        if row_expires.tzinfo is None:
            row_expires = row_expires.replace(tzinfo=UTC)
        if now >= row_expires:
            raise ReauthError("reauthentication proof record is expired")

        consumed = connection.execute(
            text(
                """
                UPDATE reauthentication_proof
                SET used_at = :used_at, used_by_decision_id = :decision_id
                WHERE proof_id = :proof_id AND used_at IS NULL AND expires_at > :used_at
                """
            ),
            {"used_at": now, "decision_id": decision_id, "proof_id": proof_id},
        )
        if consumed.rowcount != 1:
            raise ReauthError("reauthentication proof has already been used")
        return proof_id
