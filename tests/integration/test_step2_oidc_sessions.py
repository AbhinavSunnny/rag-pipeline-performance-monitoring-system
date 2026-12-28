"""Step 2 OIDC login/session security integration tests against PostgreSQL."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import urllib.parse
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from testcontainers.community.postgres import PostgresContainer

from backend.api.app import create_app
from backend.api.auth import DevOidcIssuer, JwtValidator
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
ISSUER = "http://127.0.0.1:8765/dev-issuer"
AUDIENCE = "rag-platform-api"
TEST_SECRET = "test-reauth-hmac-secret-0123456789abcdef"  # noqa: S105 - test-only fixture
pytestmark = pytest.mark.integration


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class MockIdp:
    def __init__(self) -> None:
        self.issuer = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE)
        self.next_id_token: str | None = None
        self.expected_challenge: str | None = None
        self.token_requests: list[str] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def token_endpoint(self) -> str:
        return f"http://127.0.0.1:{self.port}/token"

    @property
    def jwks_uri(self) -> str:
        return f"http://127.0.0.1:{self.port}/jwks"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        idp = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if self.path != "/jwks":
                    self._send(404, {"error": "not_found"})
                    return
                self._send(200, idp.issuer.jwks)

            def do_POST(self) -> None:  # noqa: N802
                if self.path != "/token":
                    self._send(404, {"error": "not_found"})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8")
                idp.token_requests.append(body)
                form = urllib.parse.parse_qs(body)
                if form.get("grant_type") != ["authorization_code"]:
                    self._send(400, {"error": "unsupported_grant_type"})
                    return
                verifier = form.get("code_verifier", [""])[0]
                challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
                if challenge != idp.expected_challenge:
                    self._send(400, {"error": "invalid_grant"})
                    return
                if not idp.next_id_token:
                    self._send(400, {"error": "missing_id_token"})
                    return
                self._send(
                    200,
                    {
                        "access_token": "provider-access-token-secret",
                        "refresh_token": "provider-refresh-token-secret",
                        "id_token": idp.next_id_token,
                        "token_type": "Bearer",
                        "expires_in": 300,
                    },
                )

        return Handler

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture(scope="module")
def engine():
    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        config.set_main_option("script_location", str(ROOT / "backend" / "db" / "migrations"))
        command.upgrade(config, "head")
        db_engine = create_engine(url)
        yield db_engine
        db_engine.dispose()


@pytest.fixture(scope="module")
def idp() -> MockIdp:
    mock = MockIdp()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def validator(idp: MockIdp) -> JwtValidator:
    return JwtValidator(
        keys={idp.issuer.kid: idp.issuer.public_key},
        issuer=ISSUER,
        audience=AUDIENCE,
    )


@pytest.fixture(scope="module", autouse=True)
def seeded_identity(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenant (tenant_id, name) VALUES "
                "('tenant_api', 'API Tenant'), ('tenant_api_b', 'Other Tenant')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (
                    actor_id, tenant_id, actor_type, display_name, status, external_id
                ) VALUES
                    ('actor_api', 'tenant_api', 'person', 'API User', 'active', 'sub-api-1'),
                    ('actor_api_b', 'tenant_api_b', 'person', 'Other User', 'active', 'sub-b-1')
                """
            )
        )
        connection.execute(
            text("INSERT INTO role (role_code, display_name) VALUES ('viewer', 'Viewer')")
        )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) VALUES "
                "('actor_api', 'viewer', 'tenant', 'tenant_api'), "
                "('actor_api_b', 'viewer', 'tenant', 'tenant_api_b')"
            )
        )


def settings_for(engine, idp: MockIdp, **overrides: Any) -> Settings:
    data: dict[str, Any] = {
        "database_url": engine.url.render_as_string(hide_password=False),
        "oidc_issuer": ISSUER,
        "oidc_audience": AUDIENCE,
        "oidc_client_id": "rag-ui",
        "oidc_client_secret": "client-secret-test",
        "oidc_authorization_endpoint": "https://idp.example.test/authorize",
        "oidc_token_endpoint": idp.token_endpoint,
        "oidc_jwks_uri": idp.jwks_uri,
        "oidc_redirect_uri": "http://127.0.0.1:8501/auth/callback",
        "reauth_hmac_secret": SecretStr(TEST_SECRET),
        "reauth_policy_ttl_seconds": 300,
        "session_idle_timeout_seconds": 900,
        "session_warning_before_seconds": 60,
        "max_request_body_bytes": 5000,
        "rate_limit_per_minute": None,
    }
    data.update(overrides)
    return Settings(**data)


def make_client(engine, idp: MockIdp, validator: JwtValidator, **overrides: Any) -> TestClient:
    app = create_app(
        settings_for(engine, idp, **overrides),
        engine=engine,
        jwt_validator=validator,
    )
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


def start_login(client: TestClient, idp: MockIdp) -> tuple[Any, dict[str, list[str]], str]:
    response = client.get("/api/v1/auth/oidc/login", follow_redirects=False)
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    query = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    assert query["response_type"] == ["code"]
    assert query["code_challenge_method"] == ["S256"]
    assert "provider-access-token-secret" not in location
    idp.expected_challenge = query["code_challenge"][0]
    binding = client.cookies.get("rag_oidc_login")
    assert binding
    return response, query, binding


def make_id_token(
    idp: MockIdp,
    *,
    nonce: str,
    subject: str = "sub-api-1",
    tenant_id: str = "tenant_api",
    **overrides: Any,
) -> str:
    values: dict[str, Any] = {
        "subject": subject,
        "tenant_id": tenant_id,
        "nonce": nonce,
        "ttl_seconds": 300,
    }
    values.update(overrides)
    return idp.issuer.issue_id_token(**values)


def complete_login(
    client: TestClient,
    idp: MockIdp,
    *,
    subject: str = "sub-api-1",
    tenant_id: str = "tenant_api",
    code: str = "auth-code-1",
    token_overrides: dict[str, Any] | None = None,
    token_factory: Any = None,
) -> Any:
    _, query, _ = start_login(client, idp)
    nonce = query["nonce"][0]
    if token_factory is not None:
        idp.next_id_token = token_factory(nonce)
    else:
        idp.next_id_token = make_id_token(
            idp,
            nonce=nonce,
            subject=subject,
            tenant_id=tenant_id,
            **(token_overrides or {}),
        )
    return client.get(
        "/api/v1/auth/oidc/callback",
        params={"state": query["state"][0], "code": code},
    )


def fetch_session(engine, session_id: str) -> dict[str, Any]:
    with engine.begin() as connection:
        row = (
            connection.execute(
                text("SELECT * FROM api_session WHERE session_id = :id"),
                {"id": session_id},
            )
            .mappings()
            .one()
        )
    return dict(row)


def test_oidc_login_callback_session_cookie_and_bearer_compatibility(
    engine, idp: MockIdp, validator: JwtValidator
) -> None:
    with make_client(engine, idp, validator) as client:
        login_response, query, binding = start_login(client, idp)
        login_cookie_header = next(
            value
            for value in login_response.headers.get_list("set-cookie")
            if value.startswith("rag_oidc_login=")
        )
        assert "HttpOnly" in login_cookie_header
        assert "Secure" in login_cookie_header
        assert "SameSite=lax" in login_cookie_header
        assert binding != query["state"][0]

        id_token = make_id_token(idp, nonce=query["nonce"][0])
        idp.next_id_token = id_token
        token_requests_before = len(idp.token_requests)
        callback = client.get(
            "/api/v1/auth/oidc/callback",
            params={"state": query["state"][0], "code": "auth-code-1"},
        )
        assert callback.status_code == 200, callback.text
        payload = callback.json()
        assert payload["status"] == "authenticated"
        assert payload["actor_id"] == "actor_api"
        assert payload["tenant_id"] == "tenant_api"
        assert payload["issuer"] == ISSUER
        assert payload["csrf_token"]
        assert payload["expires_at"].endswith("Z")
        assert "access_token" not in payload and "id_token" not in payload
        assert "provider-access-token-secret" not in callback.text
        assert "provider-refresh-token-secret" not in callback.text
        assert id_token not in callback.text

        assert len(idp.token_requests) == token_requests_before + 1
        form = urllib.parse.parse_qs(idp.token_requests[-1])
        assert form["grant_type"] == ["authorization_code"]
        assert form["redirect_uri"] == ["http://127.0.0.1:8501/auth/callback"]
        assert form["code_verifier"][0]

        cookie_headers = callback.headers.get_list("set-cookie")
        session_header = next(value for value in cookie_headers if value.startswith("rag_session="))
        assert "HttpOnly" in session_header
        assert "Secure" in session_header
        assert "SameSite=strict" in session_header
        assert any(
            value.startswith("rag_oidc_login=") and "Max-Age=0" in value for value in cookie_headers
        )
        session_token = client.cookies.get("rag_session")
        assert session_token and session_token != id_token

        row = fetch_session(engine, payload["session_id"])
        assert row["token_hash"] == hashlib.sha256(session_token.encode()).hexdigest()
        assert row["token_hash"] != session_token
        assert row["csrf_token_hash"] == hashlib.sha256(payload["csrf_token"].encode()).hexdigest()
        assert row["issuer"] == ISSUER
        assert row["subject"] == "sub-api-1"
        assert row["actor_id"] == "actor_api"
        assert row["tenant_id"] == "tenant_api"
        assert row["revoked_at"] is None

        me = client.get(
            "/api/v1/me?tenant_id=tenant_api_b",
            headers={"X-Tenant-Id": "tenant_api_b"},
        )
        assert me.status_code == 200, me.text
        data = me.json()
        assert data["actor_id"] == "actor_api"
        assert data["tenant_id"] == "tenant_api"
        assert data["session_id"] == payload["session_id"]
        assert data["roles"] == ["viewer"]
        assert data["session"]["absolute_expires_at"].endswith("Z")
        assert "provider-access-token-secret" not in me.text
        assert id_token not in me.text

        bearer_token = idp.issuer.issue_access_token(
            actor_id="actor_api",
            tenant_id="tenant_api",
            session_id="bearer-session",
            ttl_seconds=300,
        )
        bearer_me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {bearer_token}"})
        assert bearer_me.status_code == 200
        assert bearer_me.json()["session_id"] == "bearer-session"

        invalid_bearer = client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
        assert invalid_bearer.status_code == 401

        with make_client(engine, idp, validator) as bearer_only:
            response = bearer_only.get(
                "/api/v1/me", headers={"Authorization": f"Bearer {bearer_token}"}
            )
            assert response.status_code == 200
            assert response.json()["actor_id"] == "actor_api"


def test_id_token_validation_failures_have_no_session_side_effects(
    engine, idp: MockIdp, validator: JwtValidator
) -> None:
    wrong_key = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE, kid=idp.issuer.kid)
    expired_at = datetime.now(UTC) - timedelta(minutes=10)
    cases = [
        lambda nonce: wrong_key.issue_id_token(
            subject="sub-api-1", tenant_id="tenant_api", nonce=nonce
        ),
        lambda nonce: make_id_token(idp, nonce=nonce, issuer="http://other-issuer.invalid"),
        lambda nonce: make_id_token(idp, nonce=nonce, audience="other-audience"),
        lambda nonce: make_id_token(idp, nonce="wrong-nonce"),
        lambda nonce: make_id_token(idp, nonce=nonce, issued_at=expired_at, ttl_seconds=60),
    ]
    with make_client(engine, idp, validator) as client:
        with engine.begin() as connection:
            before = connection.execute(text("SELECT count(*) FROM api_session")).scalar_one()
        for factory in cases:
            response = complete_login(client, idp, token_factory=factory)
            assert response.status_code == 400, response.text
            assert response.json()["error"]["code"] == "oidc_callback_failed"
        with engine.begin() as connection:
            after = connection.execute(text("SELECT count(*) FROM api_session")).scalar_one()
        assert after == before


def test_state_replay_binding_and_expired_login_state_are_rejected(
    engine, idp: MockIdp, validator: JwtValidator
) -> None:
    with make_client(engine, idp, validator) as client:
        _, query, binding = start_login(client, idp)
        state = query["state"][0]
        idp.next_id_token = make_id_token(idp, nonce=query["nonce"][0])
        first = client.get(
            "/api/v1/auth/oidc/callback",
            params={"state": state, "code": "auth-code-replay"},
        )
        assert first.status_code == 200, first.text

        with engine.begin() as connection:
            consumed = connection.execute(
                text(
                    "SELECT consumed_at FROM oidc_login_transaction WHERE state_hash = :state_hash"
                ),
                {"state_hash": hashlib.sha256(state.encode()).hexdigest()},
            ).scalar_one()
        assert consumed is not None

        replay = client.get(
            "/api/v1/auth/oidc/callback",
            params={"state": state, "code": "auth-code-replay"},
            headers={"Cookie": f"rag_oidc_login={binding}"},
        )
        assert replay.status_code == 400
        assert replay.json()["error"]["code"] == "oidc_state_invalid"

        _, query2, _ = start_login(client, idp)
        state2 = query2["state"][0]
        wrong_binding = client.get(
            "/api/v1/auth/oidc/callback",
            params={"state": state2, "code": "auth-code-2"},
            headers={"Cookie": "rag_oidc_login=wrong-binding"},
        )
        assert wrong_binding.status_code == 400
        assert wrong_binding.json()["error"]["code"] == "oidc_state_invalid"

        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE oidc_login_transaction
                    SET created_at = now() - interval '2 hours',
                        expires_at = now() - interval '1 hour'
                    WHERE state_hash = :state_hash
                    """
                ),
                {"state_hash": hashlib.sha256(state2.encode()).hexdigest()},
            )
        idp.next_id_token = make_id_token(idp, nonce=query2["nonce"][0])
        expired = client.get(
            "/api/v1/auth/oidc/callback",
            params={"state": state2, "code": "auth-code-2"},
        )
        assert expired.status_code == 400
        assert expired.json()["error"]["code"] == "oidc_state_invalid"


def test_no_provisioning_tenant_isolation_and_rls(
    engine, idp: MockIdp, validator: JwtValidator
) -> None:
    with engine.begin() as connection:
        counts_before = (
            connection.execute(text("SELECT count(*) FROM tenant")).scalar_one(),
            connection.execute(text("SELECT count(*) FROM actor")).scalar_one(),
        )
    with make_client(engine, idp, validator) as client:
        for subject, tenant_id in (
            ("sub-unknown", "tenant_api"),
            ("sub-api-1", "tenant_missing"),
            ("sub-api-1", "tenant_api_b"),
        ):
            response = complete_login(client, idp, subject=subject, tenant_id=tenant_id)
            assert response.status_code == 403, response.text
            assert response.json()["error"]["code"] == "identity_not_provisioned"
    with engine.begin() as connection:
        counts_after = (
            connection.execute(text("SELECT count(*) FROM tenant")).scalar_one(),
            connection.execute(text("SELECT count(*) FROM actor")).scalar_one(),
        )
    assert counts_after == counts_before

    with (
        make_client(engine, idp, validator) as client_a,
        make_client(engine, idp, validator) as client_b,
    ):
        response_a = complete_login(client_a, idp, subject="sub-api-1", tenant_id="tenant_api")
        response_b = complete_login(client_b, idp, subject="sub-b-1", tenant_id="tenant_api_b")
        assert response_a.status_code == 200, response_a.text
        assert response_b.status_code == 200, response_b.text
        me_a = client_a.get("/api/v1/me", headers={"X-Tenant-Id": "tenant_api_b"})
        assert me_a.json()["tenant_id"] == "tenant_api"
        me_b = client_b.get("/api/v1/me")
        assert me_b.json()["tenant_id"] == "tenant_api_b"

        session_a = response_a.json()["session_id"]
        session_b = response_b.json()["session_id"]

        client_a.cookies.clear()
        client_a.cookies.set("rag_session", "tampered-session-token")
        assert client_a.get("/api/v1/me").status_code == 401

    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_app"))
        assert connection.execute(text("SELECT count(*) FROM api_session")).scalar_one() == 0
        connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_api', true)"))
        visible = connection.execute(text("SELECT session_id FROM api_session")).scalars().all()
        assert session_a in visible and session_b not in visible
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text("SELECT * FROM oidc_login_transaction"))

    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_app"))
        connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_api_b', true)"))
        visible_b = connection.execute(text("SELECT session_id FROM api_session")).scalars().all()
        assert session_b in visible_b and session_a not in visible_b


def test_csrf_logout_revocation_and_session_expiry(
    engine, idp: MockIdp, validator: JwtValidator
) -> None:
    with make_client(engine, idp, validator) as client:
        login = complete_login(client, idp)
        assert login.status_code == 200, login.text
        payload = login.json()
        csrf = payload["csrf_token"]
        session_id = payload["session_id"]
        old_cookie = client.cookies.get("rag_session")
        assert old_cookie

        body = {"approval_id": "apr_missing", "step_up_assertion": "x"}
        no_csrf = client.post("/api/v1/session/reauthenticate", json=body)
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "csrf_invalid"
        wrong_csrf = client.post(
            "/api/v1/session/reauthenticate",
            json=body,
            headers={"X-CSRF-Token": "wrong-token"},
        )
        assert wrong_csrf.status_code == 403
        assert wrong_csrf.json()["error"]["code"] == "csrf_invalid"
        with_csrf = client.post(
            "/api/v1/session/reauthenticate",
            json=body,
            headers={"X-CSRF-Token": csrf},
        )
        assert with_csrf.status_code == 404
        assert with_csrf.json()["error"]["code"] == "not_found"

        logout_no_csrf = client.post("/api/v1/auth/logout")
        assert logout_no_csrf.status_code == 403
        assert client.get("/api/v1/me").status_code == 200

        logout = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        assert logout.status_code == 200
        assert logout.json() == {"status": "logged_out"}
        row = fetch_session(engine, session_id)
        assert row["revoked_at"] is not None
        assert row["revoked_reason"] == "logout"
        reused = client.get("/api/v1/me", headers={"Cookie": f"rag_session={old_cookie}"})
        assert reused.status_code == 401

    with make_client(engine, idp, validator) as revoked_client:
        login = complete_login(revoked_client, idp)
        assert login.status_code == 200
        session_id = login.json()["session_id"]
        cookie = revoked_client.cookies.get("rag_session")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE api_session SET revoked_at = now(), "
                    "revoked_reason = 'admin_revoked' WHERE session_id = :id"
                ),
                {"id": session_id},
            )
        assert (
            revoked_client.get(
                "/api/v1/me", headers={"Cookie": f"rag_session={cookie}"}
            ).status_code
            == 401
        )

    with make_client(engine, idp, validator) as expired_client:
        login = complete_login(expired_client, idp)
        assert login.status_code == 200
        session_id = login.json()["session_id"]
        cookie = expired_client.cookies.get("rag_session")
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE api_session
                    SET created_at = now() - interval '2 hours',
                        last_seen_at = now() - interval '2 hours',
                        expires_at = now() - interval '1 hour'
                    WHERE session_id = :id
                    """
                ),
                {"id": session_id},
            )
        assert (
            expired_client.get(
                "/api/v1/me", headers={"Cookie": f"rag_session={cookie}"}
            ).status_code
            == 401
        )

    with make_client(engine, idp, validator) as idle_client:
        login = complete_login(idle_client, idp)
        assert login.status_code == 200
        session_id = login.json()["session_id"]
        cookie = idle_client.cookies.get("rag_session")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE api_session SET last_seen_at = now() - interval '2 hours' "
                    "WHERE session_id = :id"
                ),
                {"id": session_id},
            )
        assert (
            idle_client.get("/api/v1/me", headers={"Cookie": f"rag_session={cookie}"}).status_code
            == 401
        )
