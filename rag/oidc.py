"""OIDC authorization-code + PKCE client helpers for Step 2 identity work."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class OidcError(ValueError):
    """OIDC authorization-code flow error."""


@dataclass(frozen=True)
class AuthorizationSession:
    state: str
    nonce: str
    code_verifier: str
    code_challenge: str
    authorization_url: str


@dataclass(frozen=True)
class OidcTokens:
    access_token: str
    id_token: str | None
    token_type: str
    expires_in: int | None


def create_authorization_session(
    *,
    authorization_endpoint: str,
    client_id: str,
    redirect_uri: str,
    scope: str = "openid profile email",
) -> AuthorizationSession:
    if not authorization_endpoint.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise OidcError("authorization endpoint must use HTTPS or localhost")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return AuthorizationSession(
        state=state,
        nonce=nonce,
        code_verifier=verifier,
        code_challenge=challenge,
        authorization_url=f"{authorization_endpoint}?{query}",
    )


def exchange_authorization_code(
    *,
    token_endpoint: str,
    code: str,
    redirect_uri: str,
    client_id: str,
    code_verifier: str,
    client_secret: str | None = None,
    timeout: float = 10.0,
) -> OidcTokens:
    if not token_endpoint.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise OidcError("token endpoint must use HTTPS or localhost")
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": code_verifier,
    }
    if client_secret:
        form["client_secret"] = client_secret
    request = urllib.request.Request(
        token_endpoint,
        data=urllib.parse.urlencode(form).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise OidcError("authorization code exchange failed") from exc
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise OidcError("token response missing access_token")
    expires = payload.get("expires_in")
    return OidcTokens(
        access_token=access_token,
        id_token=payload.get("id_token") if isinstance(payload.get("id_token"), str) else None,
        token_type=str(payload.get("token_type") or "Bearer"),
        expires_in=expires if isinstance(expires, int) else None,
    )


def validate_callback_basics(
    *,
    session: AuthorizationSession,
    returned_state: str | None,
    returned_code: str | None,
) -> str:
    if not returned_state or not secrets.compare_digest(session.state, returned_state):
        raise OidcError("OIDC state mismatch")
    if not returned_code:
        raise OidcError("authorization code missing")
    return returned_code


def id_token_nonce_and_time_ok(
    id_token: str, *, expected_nonce: str, now: datetime | None = None
) -> dict[str, object]:
    """Decode id_token claims and check nonce/expiry; signature validation must occur separately."""
    parts = id_token.split(".")
    if len(parts) != 3:
        raise OidcError("malformed id_token")
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except Exception as exc:
        raise OidcError("malformed id_token") from exc
    if payload.get("nonce") != expected_nonce:
        raise OidcError("id_token nonce mismatch")
    current = int((now or datetime.now(UTC)).timestamp())
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp <= current:
        raise OidcError("id_token expired")
    return payload
