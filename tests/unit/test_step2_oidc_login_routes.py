"""Step 2 OIDC route fail-closed checks (full flow covered by integration tests)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api.app import create_app
from rag.config import Settings


def test_oidc_routes_fail_closed_when_oidc_configuration_is_missing() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))
    login = client.get("/api/v1/auth/oidc/login", follow_redirects=False)
    assert login.status_code == 503
    assert login.json()["error"]["code"] == "oidc_not_configured"
    callback = client.get("/api/v1/auth/oidc/callback", params={"state": "s", "code": "c"})
    assert callback.status_code == 503
    assert callback.json()["error"]["code"] == "oidc_not_configured"


def test_oidc_callback_rejects_missing_state_and_binding_cookie() -> None:
    settings = Settings(
        oidc_client_id="rag-ui",
        oidc_authorization_endpoint="https://idp.example.test/authorize",
        oidc_token_endpoint="https://idp.example.test/token",
        oidc_jwks_uri="https://idp.example.test/jwks",
        oidc_redirect_uri="http://127.0.0.1:8501/auth/callback",
    )
    client = TestClient(create_app(settings))
    callback = client.get(
        "/api/v1/auth/oidc/callback",
        params={"state": "unknown-state", "code": "auth-code"},
    )
    assert callback.status_code == 400
    assert callback.json()["error"]["code"] == "oidc_state_invalid"
