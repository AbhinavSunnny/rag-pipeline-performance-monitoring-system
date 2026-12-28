"""Authenticated request context and tenant-scoped database connections."""

from __future__ import annotations

import hmac
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Connection, Engine, bindparam, text
from sqlalchemy.exc import SQLAlchemyError

from backend.api.auth import JwtError
from backend.api.errors import ApiError
from backend.db.sessions import hash_token, resolve_api_session, touch_api_session

ALLOWED_DB_ROLES = ("rag_app", "rag_approval_writer", "rag_eval")
SESSION_COOKIE_NAME = "rag_session"
bearer_scheme = HTTPBearer(auto_error=False)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


@dataclass(frozen=True)
class Principal:
    actor_id: str
    tenant_id: str
    session_id: str
    roles: tuple[str, ...]
    capabilities: tuple[str, ...]
    tenant_capabilities: tuple[str, ...]
    authorized_kb_ids: tuple[str, ...]
    token_expires_at: datetime
    token_jti: str | None


@contextmanager
def scoped_connection(engine: Engine, tenant_id: str, role: str) -> Iterator[Connection]:
    """Open a transaction with a least-privilege database role and RLS tenant context.

    Identity/tenant context must come from the authenticated principal; this
    helper validates the role whitelist and uses transaction-local settings so
    pooled connections never leak a tenant or elevated role.
    """

    if role not in ALLOWED_DB_ROLES:
        raise ValueError("database role is not allowed")
    if not tenant_id:
        raise ValueError("tenant_id is required")
    with engine.begin() as connection:
        connection.execute(text(f"SET LOCAL ROLE {role}"))
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": tenant_id},
        )
        yield connection


def _load_identity_rows(
    connection: Connection, actor_id: str, tenant_id: str, roles: tuple[str, ...]
) -> dict[str, Any]:
    actor = (
        connection.execute(
            text(
                """
                SELECT a.actor_id, a.status AS actor_status, t.status AS tenant_status
                FROM actor a
                JOIN tenant t ON t.tenant_id = a.tenant_id
                WHERE a.actor_id = :actor_id AND a.tenant_id = :tenant_id
                """
            ),
            {"actor_id": actor_id, "tenant_id": tenant_id},
        )
        .mappings()
        .first()
    )
    if actor is None or actor["actor_status"] != "active" or actor["tenant_status"] != "active":
        raise ApiError(401, "unauthenticated", "Authenticated actor is not active")

    role_rows = (
        connection.execute(
            text(
                """
                SELECT role_code FROM actor_role
                WHERE actor_id = :actor_id AND revoked_at IS NULL
                  AND scope_type = 'tenant' AND scope_id = :tenant_id
                ORDER BY role_code
                """
            ),
            {"actor_id": actor_id, "tenant_id": tenant_id},
        )
        .scalars()
        .all()
    )
    capabilities = (
        connection.execute(
            text(
                """
                SELECT capability_code FROM actor_capability
                WHERE actor_id = :actor_id AND revoked_at IS NULL
                  AND (expires_at IS NULL OR expires_at > now())
                UNION
                SELECT rc.capability_code
                FROM actor_role ar
                JOIN role_capability rc ON rc.role_code = ar.role_code
                WHERE ar.actor_id = :actor_id AND ar.revoked_at IS NULL
                  AND (rc.expires_at IS NULL OR rc.expires_at > now())
                ORDER BY capability_code
                """
            ),
            {"actor_id": actor_id},
        )
        .scalars()
        .all()
    )
    tenant_capabilities = (
        connection.execute(
            text(
                """
                SELECT capability_code FROM actor_capability
                WHERE actor_id = :actor_id AND revoked_at IS NULL
                  AND scope_type = 'tenant' AND scope_id = :tenant_id
                  AND (expires_at IS NULL OR expires_at > now())
                UNION
                SELECT rc.capability_code
                FROM actor_role ar
                JOIN role_capability rc ON rc.role_code = ar.role_code
                WHERE ar.actor_id = :actor_id AND ar.revoked_at IS NULL
                  AND ar.scope_type = 'tenant' AND ar.scope_id = :tenant_id
                  AND (rc.expires_at IS NULL OR rc.expires_at > now())
                ORDER BY capability_code
                """
            ),
            {"actor_id": actor_id, "tenant_id": tenant_id},
        )
        .scalars()
        .all()
    )
    role_clause = ""
    params: dict[str, Any] = {"actor_id": actor_id, "tenant_id": tenant_id}
    if roles:
        role_clause = " OR (g.subject_type = 'role' AND g.subject_id IN :roles)"
        params["roles"] = list(roles)
    query = text(
        f"""
        SELECT DISTINCT kb.kb_id
        FROM knowledge_base kb
        JOIN kb_access_grant g ON g.kb_id = kb.kb_id
        WHERE kb.tenant_id = :tenant_id
          AND (g.expires_at IS NULL OR g.expires_at > now())
          AND ((g.subject_type = 'actor' AND g.subject_id = :actor_id){role_clause})
        ORDER BY kb.kb_id
        """
    )
    if roles:
        query = query.bindparams(bindparam("roles", expanding=True))
    kb_rows = connection.execute(query, params).scalars().all()
    return {
        "roles": tuple(str(row) for row in role_rows),
        "capabilities": tuple(str(row) for row in capabilities),
        "tenant_capabilities": tuple(str(row) for row in tenant_capabilities),
        "authorized_kb_ids": tuple(str(row) for row in kb_rows),
    }


def _load_identity_context(engine: Engine, actor_id: str, tenant_id: str) -> dict[str, Any]:
    try:
        with scoped_connection(engine, tenant_id, "rag_app") as connection:
            context = _load_identity_rows(connection, actor_id, tenant_id, ())
    except SQLAlchemyError as exc:
        raise ApiError(503, "dependency_degraded", "Identity store unavailable") from exc
    roles = context["roles"]
    if roles:
        try:
            with scoped_connection(engine, tenant_id, "rag_app") as connection:
                context = _load_identity_rows(connection, actor_id, tenant_id, roles)
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Identity store unavailable") from exc
    return context


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _cookie_principal(request: Request) -> Principal:
    settings = request.app.state.settings
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise ApiError(401, "unauthenticated", "Authentication is required")
    engine: Engine = request.app.state.engine
    try:
        session = resolve_api_session(engine, token)
    except SQLAlchemyError as exc:
        raise ApiError(503, "dependency_degraded", "Session store unavailable") from exc
    if session is None or session["issuer"] != getattr(settings, "oidc_issuer", None):
        raise ApiError(401, "unauthenticated", "Session is invalid or expired")
    now = datetime.now(UTC)
    expires_at = _as_utc(session["expires_at"])
    if session["revoked_at"] is not None or expires_at <= now:
        raise ApiError(401, "unauthenticated", "Session is invalid or expired")
    idle_timeout = getattr(settings, "session_idle_timeout_seconds", None)
    if idle_timeout is not None:
        last_seen = _as_utc(session["last_seen_at"])
        if last_seen + timedelta(seconds=idle_timeout) <= now:
            raise ApiError(401, "unauthenticated", "Session is invalid or expired")
    if request.method.upper() not in _SAFE_METHODS:
        csrf = request.headers.get("x-csrf-token")
        if not csrf or not hmac.compare_digest(hash_token(csrf), session["csrf_token_hash"]):
            raise ApiError(403, "csrf_invalid", "CSRF token is missing or invalid")
    context = _load_identity_context(engine, session["actor_id"], session["tenant_id"])
    try:
        touch_api_session(
            engine,
            tenant_id=session["tenant_id"],
            session_id=session["session_id"],
        )
    except SQLAlchemyError as exc:
        raise ApiError(503, "dependency_degraded", "Session store unavailable") from exc
    return Principal(
        actor_id=session["actor_id"],
        tenant_id=session["tenant_id"],
        session_id=session["session_id"],
        roles=context["roles"],
        capabilities=context["capabilities"],
        tenant_capabilities=context["tenant_capabilities"],
        authorized_kb_ids=context["authorized_kb_ids"],
        token_expires_at=expires_at,
        token_jti=None,
    )


def get_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Principal:
    """Resolve identity from a validated bearer token or server-side session cookie."""

    if request.headers.get("authorization") is None:
        return _cookie_principal(request)
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise ApiError(401, "unauthenticated", "Authentication is required")
    token = credentials.credentials
    validator = request.app.state.jwt_validator
    if validator is None:
        raise ApiError(503, "dependency_degraded", "Authentication is not configured")
    try:
        claims = validator.validate(token, expected_token_use="access")
    except JwtError as exc:
        raise ApiError(401, "unauthenticated", "Invalid or expired bearer token") from exc

    engine: Engine = request.app.state.engine
    context = _load_identity_context(engine, claims.actor_id, claims.tenant_id)
    return Principal(
        actor_id=claims.actor_id,
        tenant_id=claims.tenant_id,
        session_id=claims.session_id,
        roles=context["roles"],
        capabilities=context["capabilities"],
        tenant_capabilities=context["tenant_capabilities"],
        authorized_kb_ids=context["authorized_kb_ids"],
        token_expires_at=claims.expires_at,
        token_jti=claims.jti,
    )


def require_tenant_capability(principal: Principal, capability: str) -> None:
    if capability not in principal.tenant_capabilities:
        raise ApiError(403, "insufficient_capability", "Required capability is not held")
