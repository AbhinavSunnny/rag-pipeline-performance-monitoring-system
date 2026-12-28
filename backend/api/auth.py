"""Local development OIDC test issuer and JWT validation for Step 3.

The development issuer signs EdDSA (Ed25519) JWTs from an in-process test key.
The validator accepts EdDSA/RS256 tokens with a configured trusted key, and
enforces issuer, audience, token-use, expiry and required identity claims. No
token, signature or key material is included in error messages.
"""

from __future__ import annotations

import base64
import hmac
import json
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey, RSAPublicNumbers
from cryptography.hazmat.primitives.hashes import SHA256

PublicKey = Ed25519PublicKey | RSAPublicKey


class JwtError(ValueError):
    """Raised when a bearer token or step-up assertion is invalid."""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _as_utc_timestamp(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return int(value.astimezone(UTC).timestamp())


@dataclass(frozen=True)
class JwtClaims:
    token_use: str
    actor_id: str
    tenant_id: str
    session_id: str
    issuer: str
    audience: str
    issued_at: datetime
    expires_at: datetime
    purpose: str | None = None
    jti: str | None = None


@dataclass(frozen=True)
class IdTokenClaims:
    subject: str
    issuer: str
    audience: str
    tenant_id: str
    nonce: str
    issued_at: datetime
    expires_at: datetime


class DevOidcIssuer:
    """Development-only OIDC test issuer for local API tests and dev runs."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        private_key: Ed25519PrivateKey | None = None,
        kid: str = "dev-key-1",
    ) -> None:
        self.issuer = issuer
        self.audience = audience
        self.kid = kid
        self._private_key = private_key or Ed25519PrivateKey.generate()

    @property
    def public_key(self) -> Ed25519PublicKey:
        return self._private_key.public_key()

    def _sign(self, signing_input: bytes) -> bytes:
        return self._private_key.sign(signing_input)

    def _encode(self, claims: dict[str, Any]) -> str:
        header = {"alg": "EdDSA", "typ": "JWT", "kid": self.kid}
        header_part = _b64url_encode(
            json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        payload_part = _b64url_encode(
            json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        signing_input = f"{header_part}.{payload_part}".encode("ascii")
        signature = _b64url_encode(self._sign(signing_input))
        return f"{header_part}.{payload_part}.{signature}"

    def _base_claims(
        self,
        *,
        actor_id: str,
        tenant_id: str,
        session_id: str,
        token_use: str,
        ttl_seconds: int,
        issued_at: datetime | None,
        jti: str | None,
        purpose: str | None = None,
    ) -> dict[str, Any]:
        if not actor_id or not tenant_id or not session_id:
            raise JwtError("identity claims are required")
        if ttl_seconds <= 0:
            raise JwtError("token ttl_seconds must be positive")
        issued = (issued_at or datetime.now(UTC)).replace(microsecond=0)
        expires = issued + timedelta(seconds=ttl_seconds)
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.audience,
            "sub": actor_id,
            "tenant_id": tenant_id,
            "session_id": session_id,
            "token_use": token_use,
            "iat": _as_utc_timestamp(issued),
            "exp": _as_utc_timestamp(expires),
            "jti": jti or f"jti_{uuid.uuid4().hex}",
        }
        if purpose is not None:
            claims["purpose"] = purpose
        return claims

    def issue_access_token(
        self,
        *,
        actor_id: str,
        tenant_id: str,
        session_id: str,
        ttl_seconds: int,
        issued_at: datetime | None = None,
        jti: str | None = None,
    ) -> str:
        claims = self._base_claims(
            actor_id=actor_id,
            tenant_id=tenant_id,
            session_id=session_id,
            token_use="access",
            ttl_seconds=ttl_seconds,
            issued_at=issued_at,
            jti=jti,
        )
        return self._encode(claims)

    def issue_step_up_assertion(
        self,
        *,
        actor_id: str,
        tenant_id: str,
        session_id: str,
        purpose: str,
        ttl_seconds: int,
        issued_at: datetime | None = None,
        jti: str | None = None,
    ) -> str:
        if not purpose:
            raise JwtError("step-up purpose is required")
        claims = self._base_claims(
            actor_id=actor_id,
            tenant_id=tenant_id,
            session_id=session_id,
            token_use="step_up",
            ttl_seconds=ttl_seconds,
            issued_at=issued_at,
            jti=jti,
            purpose=purpose,
        )
        return self._encode(claims)

    def issue_id_token(
        self,
        *,
        subject: str,
        tenant_id: str,
        nonce: str,
        ttl_seconds: int = 300,
        issued_at: datetime | None = None,
        issuer: str | None = None,
        audience: str | None = None,
    ) -> str:
        if not subject or not tenant_id or not nonce:
            raise JwtError("id_token identity claims and nonce are required")
        if ttl_seconds <= 0:
            raise JwtError("token ttl_seconds must be positive")
        issued = (issued_at or datetime.now(UTC)).replace(microsecond=0)
        expires = issued + timedelta(seconds=ttl_seconds)
        claims = {
            "iss": issuer if issuer is not None else self.issuer,
            "aud": audience if audience is not None else self.audience,
            "sub": subject,
            "tenant_id": tenant_id,
            "nonce": nonce,
            "iat": _as_utc_timestamp(issued),
            "exp": _as_utc_timestamp(expires),
            "jti": f"jti_{uuid.uuid4().hex}",
        }
        return self._encode(claims)

    @property
    def jwks(self) -> dict[str, Any]:
        raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return {
            "keys": [
                {
                    "kty": "OKP",
                    "crv": "Ed25519",
                    "kid": self.kid,
                    "use": "sig",
                    "alg": "EdDSA",
                    "x": _b64url_encode(raw),
                }
            ]
        }


class JwtValidator:
    """Validate bearer/step-up JWTs against explicitly trusted public keys."""

    def __init__(
        self,
        *,
        keys: dict[str, PublicKey],
        issuer: str,
        audience: str,
    ) -> None:
        if not keys:
            raise JwtError("at least one trusted JWT key is required")
        self._keys = dict(keys)
        self.issuer = issuer
        self.audience = audience

    @classmethod
    def from_public_key_file(
        cls, path: Path, *, kid: str, issuer: str, audience: str
    ) -> JwtValidator:
        data = path.read_bytes()
        key = serialization.load_pem_public_key(data)
        if not isinstance(key, (Ed25519PublicKey, RSAPublicKey)):
            raise JwtError("unsupported OIDC public key type")
        return cls(keys={kid: key}, issuer=issuer, audience=audience)

    def _verify_signature(
        self, alg: str, key: PublicKey, signing_input: bytes, signature: bytes
    ) -> None:
        try:
            if alg == "EdDSA" and isinstance(key, Ed25519PublicKey):
                key.verify(signature, signing_input)
                return
            if alg == "RS256" and isinstance(key, RSAPublicKey):
                key.verify(signature, signing_input, PKCS1v15(), SHA256())
                return
        except InvalidSignature as exc:
            raise JwtError("token signature is invalid") from exc
        raise JwtError("token algorithm does not match trusted key")

    def validate(
        self,
        token: str,
        *,
        expected_token_use: str = "access",
        now: datetime | None = None,
    ) -> JwtClaims:
        parts = token.split(".")
        if len(parts) != 3:
            raise JwtError("malformed token")
        header_part, payload_part, signature_part = parts
        try:
            header = json.loads(_b64url_decode(header_part))
            payload = json.loads(_b64url_decode(payload_part))
            signature = _b64url_decode(signature_part)
        except Exception as exc:
            raise JwtError("malformed token") from exc
        if not isinstance(header, dict) or not isinstance(payload, dict):
            raise JwtError("malformed token")
        alg = header.get("alg")
        kid = header.get("kid")
        if alg not in ("EdDSA", "RS256") or not isinstance(kid, str):
            raise JwtError("unsupported token algorithm")
        key = self._keys.get(kid)
        if key is None:
            raise JwtError("token signing key is not trusted")
        signing_input = f"{header_part}.{payload_part}".encode("ascii")
        self._verify_signature(alg, key, signing_input, signature)

        if payload.get("iss") != self.issuer or payload.get("aud") != self.audience:
            raise JwtError("token issuer or audience is invalid")
        if payload.get("token_use") != expected_token_use:
            raise JwtError("token use is invalid")
        actor_id = payload.get("sub")
        tenant_id = payload.get("tenant_id")
        session_id = payload.get("session_id")
        if not all(isinstance(value, str) and value for value in (actor_id, tenant_id, session_id)):
            raise JwtError("required identity claims are missing")
        try:
            iat = int(payload["iat"])
            exp = int(payload["exp"])
        except (KeyError, TypeError, ValueError) as exc:
            raise JwtError("token timestamps are invalid") from exc
        if exp <= iat:
            raise JwtError("token lifetime is invalid")
        current = (now or datetime.now(UTC)).astimezone(UTC)
        now_epoch = int(current.timestamp())
        if iat > now_epoch:
            raise JwtError("token is not yet valid")
        if exp <= now_epoch:
            raise JwtError("token is expired")
        purpose = payload.get("purpose")
        if expected_token_use == "step_up" and (not isinstance(purpose, str) or not purpose):
            raise JwtError("step-up purpose is missing")
        if purpose is not None and not isinstance(purpose, str):
            raise JwtError("token purpose is invalid")
        return JwtClaims(
            token_use=expected_token_use,
            actor_id=str(actor_id),
            tenant_id=str(tenant_id),
            session_id=str(session_id),
            issuer=str(payload["iss"]),
            audience=str(payload["aud"]),
            issued_at=datetime.fromtimestamp(iat, tz=UTC),
            expires_at=datetime.fromtimestamp(exp, tz=UTC),
            purpose=str(purpose) if purpose is not None else None,
            jti=str(payload["jti"]) if payload.get("jti") is not None else None,
        )


def _jwk_to_public_key(jwk: dict[str, Any]) -> PublicKey | None:
    kty = jwk.get("kty")
    try:
        if kty == "RSA":
            n = int.from_bytes(_b64url_decode(str(jwk["n"])), "big")
            e = int.from_bytes(_b64url_decode(str(jwk["e"])), "big")
            return RSAPublicNumbers(e, n).public_key()
        if kty == "OKP" and jwk.get("crv") == "Ed25519":
            raw = _b64url_decode(str(jwk["x"]))
            if len(raw) != 32:
                raise JwtError("invalid Ed25519 JWK")
            return Ed25519PublicKey.from_public_bytes(raw)
    except (KeyError, TypeError, ValueError) as exc:
        raise JwtError("invalid JWKS key") from exc
    return None


def _audience_matches(audience: Any, expected: str) -> bool:
    if isinstance(audience, str):
        return hmac.compare_digest(audience.encode("utf-8"), expected.encode("utf-8"))
    if isinstance(audience, list) and all(isinstance(item, str) for item in audience):
        return any(
            hmac.compare_digest(item.encode("utf-8"), expected.encode("utf-8")) for item in audience
        )
    return False


class OidcIdTokenValidator:
    """Validate OIDC id_tokens against a cached JWKS with strict algorithm checks."""

    allowed_algorithms = ("RS256", "EdDSA")

    def __init__(
        self,
        *,
        jwks_uri: str,
        issuer: str,
        audience: str,
        tenant_claim: str = "tenant_id",
        cache_ttl_seconds: int = 300,
        timeout: float = 10.0,
    ) -> None:
        if not jwks_uri.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise JwtError("JWKS endpoint must use HTTPS or localhost")
        if not issuer or not audience or not tenant_claim:
            raise JwtError("OIDC issuer, audience and tenant claim are required")
        self.jwks_uri = jwks_uri
        self.issuer = issuer
        self.audience = audience
        self.tenant_claim = tenant_claim
        self.cache_ttl_seconds = cache_ttl_seconds
        self.timeout = timeout
        self._keys: dict[str, PublicKey] = {}
        self._fetched_at: float | None = None
        self._lock = threading.Lock()

    def _fetch_jwks(self) -> dict[str, PublicKey]:
        request = urllib.request.Request(
            self.jwks_uri,
            headers={"Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(1_000_001)
        except Exception as exc:
            raise JwtError("JWKS endpoint is unavailable") from exc
        if len(raw) > 1_000_000:
            raise JwtError("JWKS response is too large")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise JwtError("JWKS response is invalid") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
            raise JwtError("JWKS response is invalid")
        keys: dict[str, PublicKey] = {}
        for entry in payload["keys"]:
            if not isinstance(entry, dict):
                continue
            kid = entry.get("kid")
            if not isinstance(kid, str) or not kid:
                continue
            key = _jwk_to_public_key(entry)
            if key is not None:
                keys[kid] = key
        if not keys:
            raise JwtError("JWKS contains no supported signing keys")
        return keys

    def _signing_key(self, kid: str) -> PublicKey:
        with self._lock:
            now = time.monotonic()
            refreshed = False
            if (
                not self._keys
                or self._fetched_at is None
                or now - self._fetched_at >= self.cache_ttl_seconds
            ):
                self._keys = self._fetch_jwks()
                self._fetched_at = time.monotonic()
                refreshed = True
            key = self._keys.get(kid)
            if key is None and not refreshed:
                self._keys = self._fetch_jwks()
                self._fetched_at = time.monotonic()
                key = self._keys.get(kid)
        if key is None:
            raise JwtError("token signing key is not trusted")
        return key

    def _verify_signature(
        self, alg: str, key: PublicKey, signing_input: bytes, signature: bytes
    ) -> None:
        try:
            if alg == "EdDSA" and isinstance(key, Ed25519PublicKey):
                key.verify(signature, signing_input)
                return
            if alg == "RS256" and isinstance(key, RSAPublicKey):
                key.verify(signature, signing_input, PKCS1v15(), SHA256())
                return
        except InvalidSignature as exc:
            raise JwtError("token signature is invalid") from exc
        raise JwtError("token algorithm does not match signing key")

    def validate_id_token(
        self,
        token: str,
        *,
        expected_nonce: str,
        now: datetime | None = None,
    ) -> IdTokenClaims:
        parts = token.split(".")
        if len(parts) != 3:
            raise JwtError("malformed token")
        header_part, payload_part, signature_part = parts
        try:
            header = json.loads(_b64url_decode(header_part))
            payload = json.loads(_b64url_decode(payload_part))
            signature = _b64url_decode(signature_part)
        except Exception as exc:
            raise JwtError("malformed token") from exc
        if not isinstance(header, dict) or not isinstance(payload, dict):
            raise JwtError("malformed token")
        alg = header.get("alg")
        kid = header.get("kid")
        if alg not in self.allowed_algorithms or not isinstance(kid, str) or not kid:
            raise JwtError("unsupported token algorithm")
        key = self._signing_key(kid)
        signing_input = f"{header_part}.{payload_part}".encode("ascii")
        self._verify_signature(alg, key, signing_input, signature)

        if not isinstance(payload.get("iss"), str) or not hmac.compare_digest(
            payload["iss"].encode("utf-8"), self.issuer.encode("utf-8")
        ):
            raise JwtError("token issuer is invalid")
        if not _audience_matches(payload.get("aud"), self.audience):
            raise JwtError("token audience is invalid")
        try:
            iat = int(payload["iat"])
            exp = int(payload["exp"])
        except (KeyError, TypeError, ValueError) as exc:
            raise JwtError("token timestamps are invalid") from exc
        if exp <= iat:
            raise JwtError("token lifetime is invalid")
        current = (now or datetime.now(UTC)).astimezone(UTC)
        now_epoch = int(current.timestamp())
        if iat > now_epoch:
            raise JwtError("token is not yet valid")
        nbf = payload.get("nbf")
        if nbf is not None:
            try:
                nbf_epoch = int(nbf)
            except (TypeError, ValueError) as exc:
                raise JwtError("token timestamps are invalid") from exc
            if nbf_epoch > now_epoch:
                raise JwtError("token is not yet valid")
        if exp <= now_epoch:
            raise JwtError("token is expired")
        nonce = payload.get("nonce")
        if not isinstance(nonce, str) or not hmac.compare_digest(
            nonce.encode("utf-8"), expected_nonce.encode("utf-8")
        ):
            raise JwtError("id_token nonce mismatch")
        subject = payload.get("sub")
        tenant_id = payload.get(self.tenant_claim)
        if not isinstance(subject, str) or not subject:
            raise JwtError("required identity claim is missing")
        if not isinstance(tenant_id, str) or not tenant_id:
            raise JwtError("required tenant claim is missing")
        return IdTokenClaims(
            subject=subject,
            issuer=self.issuer,
            audience=self.audience,
            tenant_id=tenant_id,
            nonce=nonce,
            issued_at=datetime.fromtimestamp(iat, tz=UTC),
            expires_at=datetime.fromtimestamp(exp, tz=UTC),
        )
