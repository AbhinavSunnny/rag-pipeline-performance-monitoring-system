"""OIDC authorization-code login, persistent cookie sessions and logout."""

from __future__ import annotations

import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError

from backend.api.auth import JwtError
from backend.api.context import SESSION_COOKIE_NAME
from backend.api.errors import ApiError
from backend.db.sessions import (
    consume_login_transaction,
    create_api_session,
    create_login_transaction,
    hash_token,
    resolve_actor_for_subject,
    resolve_api_session,
    revoke_api_session,
)
from rag.oidc import (
    AuthorizationSession,
    OidcError,
    create_authorization_session,
    exchange_authorization_code,
    validate_callback_basics,
)

LOGIN_COOKIE_NAME = "rag_oidc_login"
_LOGIN_STATE_TTL_SECONDS = 600


def _iso_z(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _require_config(settings: Any) -> tuple[str, str, str, str]:
    client_id = getattr(settings, "oidc_client_id", None)
    auth_endpoint = getattr(settings, "oidc_authorization_endpoint", None)
    token_endpoint = getattr(settings, "oidc_token_endpoint", None)
    jwks_uri = getattr(settings, "oidc_jwks_uri", None)
    if not client_id or not auth_endpoint or not token_endpoint or not jwks_uri:
        raise ApiError(
            503,
            "oidc_not_configured",
            "OIDC client_id, authorization/token/JWKS endpoints must be configured",
        )
    return str(client_id), str(auth_endpoint), str(token_endpoint), str(jwks_uri)


def register_oidc_routes(app: FastAPI) -> None:
    @app.get("/api/v1/auth/oidc/login")
    def oidc_login(request: Request) -> RedirectResponse:
        settings = request.app.state.settings
        client_id, auth_endpoint, _, _ = _require_config(settings)
        try:
            session = create_authorization_session(
                authorization_endpoint=auth_endpoint,
                client_id=client_id,
                redirect_uri=str(settings.oidc_redirect_uri),
            )
        except OidcError as exc:
            raise ApiError(503, "oidc_not_configured", str(exc)) from exc
        binding = secrets.token_urlsafe(32)
        expires_at = datetime.now(UTC) + timedelta(seconds=_LOGIN_STATE_TTL_SECONDS)
        try:
            create_login_transaction(
                request.app.state.engine,
                state=session.state,
                binding=binding,
                nonce=session.nonce,
                code_verifier=session.code_verifier,
                redirect_uri=str(settings.oidc_redirect_uri),
                expires_at=expires_at,
            )
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Authentication store unavailable") from exc
        response = RedirectResponse(session.authorization_url, status_code=302)
        response.set_cookie(
            key=LOGIN_COOKIE_NAME,
            value=binding,
            max_age=_LOGIN_STATE_TTL_SECONDS,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/v1/auth/oidc/callback")
    def oidc_callback(
        request: Request,
        state: str | None = Query(default=None),
        code: str | None = Query(default=None),
        error: str | None = Query(default=None),
    ) -> JSONResponse:
        settings = request.app.state.settings
        client_id, _, token_endpoint, _ = _require_config(settings)
        binding = request.cookies.get(LOGIN_COOKIE_NAME)
        if not state or not binding:
            raise ApiError(400, "oidc_state_invalid", "OIDC state or binding is missing")
        engine = request.app.state.engine
        try:
            transaction = consume_login_transaction(engine, state=state, binding=binding)
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Authentication store unavailable") from exc
        if transaction is None:
            raise ApiError(400, "oidc_state_invalid", "OIDC state is expired, replayed or unknown")
        if error:
            raise ApiError(400, "oidc_error", "Identity provider returned an error")
        session = AuthorizationSession(
            state=state,
            nonce=str(transaction["nonce"]),
            code_verifier=str(transaction["code_verifier"]),
            code_challenge="",
            authorization_url="",
        )
        try:
            auth_code = validate_callback_basics(
                session=session, returned_state=state, returned_code=code
            )
            if str(transaction["redirect_uri"]) != str(settings.oidc_redirect_uri):
                raise OidcError("callback redirect_uri does not match login request")
            tokens = exchange_authorization_code(
                token_endpoint=token_endpoint,
                code=auth_code,
                redirect_uri=str(settings.oidc_redirect_uri),
                client_id=client_id,
                code_verifier=session.code_verifier,
                client_secret=getattr(settings, "oidc_client_secret", None),
            )
            if not tokens.id_token:
                raise OidcError("id_token is missing from token response")
        except OidcError as exc:
            raise ApiError(400, "oidc_callback_failed", str(exc)) from exc
        validator = request.app.state.oidc_token_validator
        if validator is None:
            raise ApiError(503, "dependency_degraded", "OIDC token validation is not configured")
        try:
            claims = validator.validate_id_token(tokens.id_token, expected_nonce=session.nonce)
        except JwtError as exc:
            raise ApiError(400, "oidc_callback_failed", "OIDC token validation failed") from exc
        try:
            actor_id = resolve_actor_for_subject(
                engine, tenant_id=claims.tenant_id, subject=claims.subject
            )
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Authentication store unavailable") from exc
        if actor_id is None:
            raise ApiError(
                403,
                "identity_not_provisioned",
                "No active actor mapping exists for this identity",
            )
        session_id = f"sess_{secrets.token_hex(16)}"
        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        try:
            create_api_session(
                engine,
                session_id=session_id,
                token=session_token,
                csrf_token=csrf_token,
                issuer=claims.issuer,
                subject=claims.subject,
                actor_id=actor_id,
                tenant_id=claims.tenant_id,
                expires_at=claims.expires_at,
            )
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Authentication store unavailable") from exc
        remaining = max(1, int((claims.expires_at - datetime.now(UTC)).total_seconds()))
        response = JSONResponse(
            {
                "status": "authenticated",
                "session_id": session_id,
                "actor_id": actor_id,
                "tenant_id": claims.tenant_id,
                "issuer": claims.issuer,
                "expires_at": _iso_z(claims.expires_at),
                "csrf_token": csrf_token,
            }
        )
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=session_token,
            max_age=remaining,
            path="/",
            secure=True,
            httponly=True,
            samesite="strict",
        )
        response.delete_cookie(
            key=LOGIN_COOKIE_NAME,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        return response

    @app.post("/api/v1/auth/logout")
    def oidc_logout(request: Request) -> JSONResponse:
        settings = request.app.state.settings
        engine = request.app.state.engine
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if token:
            try:
                session = resolve_api_session(engine, token)
            except SQLAlchemyError as exc:
                raise ApiError(503, "dependency_degraded", "Session store unavailable") from exc
            if (
                session is not None
                and session["issuer"] == getattr(settings, "oidc_issuer", None)
                and session["revoked_at"] is None
                and session["expires_at"] > datetime.now(UTC)
            ):
                csrf = request.headers.get("x-csrf-token")
                if not csrf or not hmac.compare_digest(
                    hash_token(csrf), session["csrf_token_hash"]
                ):
                    raise ApiError(403, "csrf_invalid", "CSRF token is missing or invalid")
                try:
                    revoke_api_session(
                        engine,
                        tenant_id=session["tenant_id"],
                        session_id=session["session_id"],
                        reason="logout",
                    )
                except SQLAlchemyError as exc:
                    raise ApiError(503, "dependency_degraded", "Session store unavailable") from exc
        response = JSONResponse({"status": "logged_out"})
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path="/",
            secure=True,
            httponly=True,
            samesite="strict",
        )
        response.headers["Cache-Control"] = "no-store"
        return response
