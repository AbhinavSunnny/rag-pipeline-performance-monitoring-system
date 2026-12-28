"""Step 2 OIDC id_token JWKS/claims security unit tests."""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.api.auth import DevOidcIssuer, JwtError, OidcIdTokenValidator

ISSUER = "http://127.0.0.1:8765/dev-issuer"
AUDIENCE = "rag-platform-api"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


@contextmanager
def _jwks_server(issuer: DevOidcIssuer) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path != "/jwks":
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(issuer.jwks).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}/jwks"
    finally:
        server.shutdown()
        server.server_close()


def _validator(jwks_uri: str) -> OidcIdTokenValidator:
    return OidcIdTokenValidator(
        jwks_uri=jwks_uri,
        issuer=ISSUER,
        audience=AUDIENCE,
        tenant_claim="tenant_id",
    )


def test_id_token_validates_signature_issuer_audience_nonce_and_expiry() -> None:
    issuer = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE)
    with _jwks_server(issuer) as jwks_uri:
        validator = _validator(jwks_uri)
        token = issuer.issue_id_token(
            subject="sub-1",
            tenant_id="tenant_api",
            nonce="nonce-1",
            ttl_seconds=300,
        )
        claims = validator.validate_id_token(token, expected_nonce="nonce-1")
        assert claims.subject == "sub-1"
        assert claims.tenant_id == "tenant_api"
        assert claims.issuer == ISSUER
        assert claims.audience == AUDIENCE

        wrong_key = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE, kid=issuer.kid)
        for token_value, match in (
            (
                wrong_key.issue_id_token(subject="sub-1", tenant_id="tenant_api", nonce="nonce-1"),
                "signature",
            ),
            (
                issuer.issue_id_token(
                    subject="sub-1",
                    tenant_id="tenant_api",
                    nonce="nonce-1",
                    issuer="http://other-issuer.test",
                ),
                "issuer",
            ),
            (
                issuer.issue_id_token(
                    subject="sub-1",
                    tenant_id="tenant_api",
                    nonce="nonce-1",
                    audience="other-audience",
                ),
                "audience",
            ),
            (
                issuer.issue_id_token(subject="sub-1", tenant_id="tenant_api", nonce="other-nonce"),
                "nonce",
            ),
            (
                issuer.issue_id_token(
                    subject="sub-1",
                    tenant_id="tenant_api",
                    nonce="nonce-1",
                    issued_at=datetime.now(UTC) - timedelta(minutes=10),
                    ttl_seconds=60,
                ),
                "expired",
            ),
        ):
            with pytest.raises(JwtError, match=match):
                validator.validate_id_token(token_value, expected_nonce="nonce-1")

        header = _b64(json.dumps({"alg": "HS256", "kid": issuer.kid}).encode("utf-8"))
        unsigned = token.split(".")
        unsupported_alg = f"{header}.{unsigned[1]}.{unsigned[2]}"
        with pytest.raises(JwtError, match="algorithm"):
            validator.validate_id_token(unsupported_alg, expected_nonce="nonce-1")

        untrusted = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE, kid="unknown-kid")
        with pytest.raises(JwtError, match="not trusted"):
            validator.validate_id_token(
                untrusted.issue_id_token(subject="sub-1", tenant_id="tenant_api", nonce="nonce-1"),
                expected_nonce="nonce-1",
            )
        assert "d" not in issuer.jwks["keys"][0]
