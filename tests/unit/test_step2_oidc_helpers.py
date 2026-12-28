"""Step 2 OIDC authorization-code/PKCE helper unit checks."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rag.oidc import (
    OidcError,
    create_authorization_session,
    exchange_authorization_code,
    id_token_nonce_and_time_ok,
    validate_callback_basics,
)


def test_pkce_session_url_and_state_validation() -> None:
    session = create_authorization_session(
        authorization_endpoint="https://idp.example.test/authorize",
        client_id="rag-ui",
        redirect_uri="http://127.0.0.1:8501/callback",
    )
    assert "code_challenge_method=S256" in session.authorization_url
    assert "state=" in session.authorization_url and "nonce=" in session.authorization_url
    assert (
        validate_callback_basics(session=session, returned_state=session.state, returned_code="abc")
        == "abc"
    )
    with pytest.raises(OidcError):
        validate_callback_basics(session=session, returned_state="wrong", returned_code="abc")
    with pytest.raises(OidcError):
        validate_callback_basics(session=session, returned_state=session.state, returned_code=None)


def test_code_exchange_and_id_token_nonce_expiry() -> None:
    captured: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            captured["body"] = self.rfile.read(length).decode("utf-8")
            payload = json.dumps(
                {
                    "access_token": "tok",
                    "id_token": make_id_token(),
                    "token_type": "Bearer",
                    "expires_in": 300,
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    def make_id_token() -> str:
        import time

        header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').rstrip(b"=").decode()
        payload = (
            base64.urlsafe_b64encode(
                json.dumps({"nonce": "n1", "exp": int(time.time()) + 60}).encode()
            )
            .rstrip(b"=")
            .decode()
        )
        return f"{header}.{payload}.sig"

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        tokens = exchange_authorization_code(
            token_endpoint=f"http://127.0.0.1:{port}/token",
            code="abc",
            redirect_uri="http://127.0.0.1:8501/callback",
            client_id="rag-ui",
            code_verifier="verifier",
        )
    finally:
        server.shutdown()
        server.server_close()
    assert tokens.access_token == "tok"
    assert "grant_type=authorization_code" in captured["body"]
    assert "code_verifier=verifier" in captured["body"]
    assert tokens.id_token
    claims = id_token_nonce_and_time_ok(tokens.id_token, expected_nonce="n1")
    assert claims["nonce"] == "n1"
    with pytest.raises(OidcError):
        id_token_nonce_and_time_ok(tokens.id_token, expected_nonce="wrong")
