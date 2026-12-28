"""Persistent OIDC login transactions and server-side API sessions.

Opaque cookie tokens are stored only as SHA-256 hashes. Pre-authentication login
state is accessed only through tenant-free security-definer functions keyed by
the hashed state and browser-binding values, so it never relies on a
browser-supplied tenant.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, text


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@contextmanager
def _app_connection(engine: Engine, tenant_id: str | None = None) -> Iterator[Any]:
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_app"))
        if tenant_id is not None:
            connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": tenant_id},
            )
        yield connection


def create_login_transaction(
    engine: Engine,
    *,
    state: str,
    binding: str,
    nonce: str,
    code_verifier: str,
    redirect_uri: str,
    expires_at: datetime,
) -> None:
    with _app_connection(engine) as connection:
        connection.execute(
            text(
                """
                SELECT app_create_oidc_login_transaction(
                    :state_hash, :binding_hash, :nonce, :code_verifier,
                    :redirect_uri, :expires_at
                )
                """
            ),
            {
                "state_hash": hash_token(state),
                "binding_hash": hash_token(binding),
                "nonce": nonce,
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
                "expires_at": expires_at,
            },
        )


def consume_login_transaction(engine: Engine, *, state: str, binding: str) -> dict[str, Any] | None:
    with _app_connection(engine) as connection:
        row = (
            connection.execute(
                text(
                    """
                    SELECT * FROM app_consume_oidc_login_transaction(
                        :state_hash, :binding_hash
                    )
                    """
                ),
                {
                    "state_hash": hash_token(state),
                    "binding_hash": hash_token(binding),
                },
            )
            .mappings()
            .first()
        )
    return dict(row) if row is not None else None


def resolve_actor_for_subject(engine: Engine, *, tenant_id: str, subject: str) -> str | None:
    """Map a verified OIDC subject to an existing active actor; never provisions."""

    with _app_connection(engine, tenant_id) as connection:
        row = connection.execute(
            text(
                """
                    SELECT a.actor_id
                    FROM actor a
                    JOIN tenant t ON t.tenant_id = a.tenant_id
                    WHERE a.tenant_id = :tenant_id
                      AND a.status = 'active'
                      AND t.status = 'active'
                      AND (
                          a.external_id = :subject
                          OR (a.actor_id = :subject AND a.external_id IS NULL)
                      )
                    ORDER BY CASE WHEN a.external_id = :subject THEN 0 ELSE 1 END
                    LIMIT 1
                    """
            ),
            {"tenant_id": tenant_id, "subject": subject},
        ).scalar_one_or_none()
    return str(row) if row is not None else None


def create_api_session(
    engine: Engine,
    *,
    session_id: str,
    token: str,
    csrf_token: str,
    issuer: str,
    subject: str,
    actor_id: str,
    tenant_id: str,
    expires_at: datetime,
) -> None:
    with _app_connection(engine, tenant_id) as connection:
        connection.execute(
            text(
                """
                INSERT INTO api_session (
                    session_id, token_hash, csrf_token_hash, issuer, subject,
                    actor_id, tenant_id, expires_at
                ) VALUES (
                    :session_id, :token_hash, :csrf_token_hash, :issuer, :subject,
                    :actor_id, :tenant_id, :expires_at
                )
                """
            ),
            {
                "session_id": session_id,
                "token_hash": hash_token(token),
                "csrf_token_hash": hash_token(csrf_token),
                "issuer": issuer,
                "subject": subject,
                "actor_id": actor_id,
                "tenant_id": tenant_id,
                "expires_at": expires_at,
            },
        )


def resolve_api_session(engine: Engine, token: str) -> dict[str, Any] | None:
    if not token:
        return None
    with _app_connection(engine) as connection:
        row = (
            connection.execute(
                text("SELECT * FROM app_resolve_api_session(:token_hash)"),
                {"token_hash": hash_token(token)},
            )
            .mappings()
            .first()
        )
    return dict(row) if row is not None else None


def touch_api_session(engine: Engine, *, tenant_id: str, session_id: str) -> None:
    with _app_connection(engine, tenant_id) as connection:
        connection.execute(
            text(
                """
                UPDATE api_session
                SET last_seen_at = now()
                WHERE session_id = :session_id
                  AND tenant_id = :tenant_id
                  AND revoked_at IS NULL
                """
            ),
            {"session_id": session_id, "tenant_id": tenant_id},
        )


def revoke_api_session(engine: Engine, *, tenant_id: str, session_id: str, reason: str) -> None:
    with _app_connection(engine, tenant_id) as connection:
        connection.execute(
            text(
                """
                UPDATE api_session
                SET revoked_at = now(), revoked_reason = :reason
                WHERE session_id = :session_id
                  AND tenant_id = :tenant_id
                  AND revoked_at IS NULL
                """
            ),
            {"session_id": session_id, "tenant_id": tenant_id, "reason": reason},
        )
