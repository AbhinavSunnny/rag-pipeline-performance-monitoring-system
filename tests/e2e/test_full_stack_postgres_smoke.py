"""Full-stack PostgreSQL + real API + Streamlit + local OIDC browser smoke."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from playwright.sync_api import sync_playwright
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

from backend.api.app import create_app
from backend.api.auth import DevOidcIssuer, JwtValidator
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
AUDIENCE = "rag-platform-api"
pytestmark = pytest.mark.integration


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_http(url: str, timeout: float = 45.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return
        except Exception:
            time.sleep(0.5)
    raise AssertionError(f"server did not start: {url}")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _poll_db(
    engine, query: str, params: dict[str, Any], expected: Any, timeout: float = 20.0
) -> Any:
    deadline = time.monotonic() + timeout
    last: Any = None
    while time.monotonic() < deadline:
        with engine.begin() as connection:
            last = connection.execute(text(query), params).scalar()
        if last == expected:
            return last
        time.sleep(0.25)
    raise AssertionError(f"database condition not met: {query} last={last!r} expected={expected!r}")


def _seed_identity(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO tenant (tenant_id, name) VALUES ('tenant_smoke', 'Smoke Tenant')")
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (
                    actor_id, tenant_id, actor_type, display_name, status, external_id
                ) VALUES (
                    'actor_smoke', 'tenant_smoke', 'person', 'Smoke User', 'active',
                    'sub-fullstack-1'
                )
                """
            )
        )
        connection.execute(
            text("INSERT INTO role (role_code, display_name) VALUES ('kb_admin', 'KB Admin')")
        )
        connection.execute(
            text(
                "INSERT INTO capability (capability_code, category) VALUES ('manage_kb', 'access')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO role_capability (role_code, capability_code) "
                "VALUES ('kb_admin', 'manage_kb')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
                "VALUES ('actor_smoke', 'kb_admin', 'tenant', 'tenant_smoke')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO knowledge_base (
                    kb_id, tenant_id, name, data_classification, created_by
                ) VALUES (
                    'kb_smoke', 'tenant_smoke', 'Full Stack KB', 'production', 'actor_smoke'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO kb_access_grant (
                    grant_id, kb_id, subject_type, subject_id, permission
                ) VALUES (
                    'grant_smoke', 'kb_smoke', 'actor', 'actor_smoke', 'read'
                )
                """
            )
        )


class _IdpState:
    def __init__(self) -> None:
        self.issuer: DevOidcIssuer | None = None
        self.codes: dict[str, dict[str, str]] = {}
        self.last_id_token: str | None = None


def _make_idp_handler(state: _IdpState) -> type[BaseHTTPRequestHandler]:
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
            parsed = urllib.parse.urlparse(self.path)
            assert state.issuer is not None
            if parsed.path == "/jwks":
                self._send(200, state.issuer.jwks)
                return
            if parsed.path == "/authorize":
                query = urllib.parse.parse_qs(parsed.query)
                code = f"idp-code-{uuid.uuid4().hex}"
                state.codes[code] = {
                    "nonce": query.get("nonce", [""])[0],
                    "code_challenge": query.get("code_challenge", [""])[0],
                    "redirect_uri": query.get("redirect_uri", [""])[0],
                }
                redirect_uri = query.get("redirect_uri", [""])[0]
                callback_state = query.get("state", [""])[0]
                parsed_redirect = urllib.parse.urlparse(redirect_uri)
                callback_query = urllib.parse.parse_qsl(
                    parsed_redirect.query, keep_blank_values=True
                )
                callback_query.extend([("code", code), ("state", callback_state)])
                location = urllib.parse.urlunparse(
                    parsed_redirect._replace(query=urllib.parse.urlencode(callback_query))
                )
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/token":
                self._send(404, {"error": "not_found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
            code = form.get("code", [""])[0]
            record = state.codes.pop(code, None)
            assert state.issuer is not None
            if record is None:
                self._send(400, {"error": "invalid_grant"})
                return
            verifier = form.get("code_verifier", [""])[0]
            challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
            if challenge != record["code_challenge"]:
                self._send(400, {"error": "invalid_grant"})
                return
            id_token = state.issuer.issue_id_token(
                subject="sub-fullstack-1",
                tenant_id="tenant_smoke",
                nonce=record["nonce"],
                ttl_seconds=3600,
            )
            state.last_id_token = id_token
            self._send(
                200,
                {
                    "access_token": "provider-access-token-secret",
                    "refresh_token": "provider-refresh-token-secret",
                    "id_token": id_token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                },
            )

    return Handler


def _browser_storage(page: Any) -> str:
    data = page.evaluate(
        """() => ({
            local: Object.fromEntries(Object.entries(localStorage)),
            session: Object.fromEntries(Object.entries(sessionStorage)),
            cookie: document.cookie,
        })"""
    )
    return json.dumps(data)


def test_full_stack_postgres_oidc_streamlit_browser_smoke(tmp_path: Path) -> None:
    ui_port = _free_port()
    api_port = _free_port()
    idp_state = _IdpState()
    idp_server = ThreadingHTTPServer(("127.0.0.1", 0), _make_idp_handler(idp_state))
    idp_port = idp_server.server_address[1]
    idp_base = f"http://127.0.0.1:{idp_port}"
    idp_state.issuer = DevOidcIssuer(issuer=f"{idp_base}/dev-issuer", audience=AUDIENCE)
    idp_thread = threading.Thread(target=idp_server.serve_forever, daemon=True)
    idp_thread.start()

    ui: subprocess.Popen[str] | None = None
    backend_server: uvicorn.Server | None = None
    backend_thread: threading.Thread | None = None
    engine = None
    try:
        with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
            url = postgres.get_connection_url()
            config = Config(str(ROOT / "alembic.ini"))
            config.set_main_option("sqlalchemy.url", url)
            config.set_main_option("script_location", str(ROOT / "backend" / "db" / "migrations"))
            command.upgrade(config, "head")
            engine = create_engine(url)
            _seed_identity(engine)

            issuer = idp_state.issuer
            settings = Settings(
                database_url=url,
                oidc_issuer=issuer.issuer,
                oidc_audience=issuer.audience,
                oidc_client_id="rag-ui",
                oidc_client_secret="client-secret-test",
                oidc_authorization_endpoint=f"{idp_base}/authorize",
                oidc_token_endpoint=f"{idp_base}/token",
                oidc_jwks_uri=f"{idp_base}/jwks",
                oidc_redirect_uri=f"http://127.0.0.1:{ui_port}/?oidc_callback=1",
                session_idle_timeout_seconds=1800,
                session_warning_before_seconds=300,
                max_request_body_bytes=1_000_000,
                rate_limit_per_minute=None,
                object_store_path=tmp_path / "objects",
            )
            validator = JwtValidator(
                keys={issuer.kid: issuer.public_key},
                issuer=issuer.issuer,
                audience=issuer.audience,
            )
            backend_app = create_app(settings, engine=engine, jwt_validator=validator)
            backend_config = uvicorn.Config(
                backend_app,
                host="127.0.0.1",
                port=api_port,
                log_level="warning",
                access_log=False,
            )
            backend_server = uvicorn.Server(backend_config)
            backend_thread = threading.Thread(target=backend_server.run, daemon=True)
            backend_thread.start()
            _wait_http(f"http://127.0.0.1:{api_port}/health")

            env = {
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "RAG_API_URL": f"http://127.0.0.1:{api_port}",
                "RAG_UI_ACCESS_TOKEN": "",
                "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
            }
            ui = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "streamlit",
                    "run",
                    "frontend/streamlit_app/app.py",
                    "--server.port",
                    str(ui_port),
                    "--server.headless",
                    "true",
                    "--server.address",
                    "127.0.0.1",
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            _wait_http(f"http://127.0.0.1:{ui_port}/_stcore/health")

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                context = browser.new_context()
                page = context.new_page()
                page.goto(f"http://127.0.0.1:{ui_port}", wait_until="networkidle")
                sign_in = page.get_by_role("button", name="Sign in with OIDC")
                sign_in.wait_for(timeout=20000)
                sign_in.click()
                for _ in range(40):
                    if page.get_by_text("Actor: actor_smoke").count():
                        break
                    link = page.get_by_role("link", name="Continue sign-in")
                    if link.count():
                        link.first.click()
                        break
                    page.wait_for_timeout(500)
                page.get_by_text("Actor: actor_smoke").wait_for(timeout=30000)
                page.get_by_text("Tenant: tenant_smoke").wait_for(timeout=20000)
                page.get_by_text("Roles: kb_admin").wait_for(timeout=20000)
                page.get_by_text("Session active for", exact=False).wait_for(timeout=20000)
                page.wait_for_function(
                    "() => !window.location.search.includes('code=') "
                    "&& !window.location.search.includes('state=')",
                    timeout=15000,
                )

                session_id = None
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and session_id is None:
                    with engine.begin() as connection:
                        session_id = connection.execute(
                            text(
                                "SELECT session_id FROM api_session WHERE actor_id = "
                                "'actor_smoke' AND tenant_id = 'tenant_smoke' "
                                "AND revoked_at IS NULL"
                            )
                        ).scalar_one_or_none()
                    if session_id is None:
                        time.sleep(0.25)
                assert session_id is not None
                with engine.begin() as connection:
                    session_row = (
                        connection.execute(
                            text("SELECT * FROM api_session WHERE session_id = :id"),
                            {"id": session_id},
                        )
                        .mappings()
                        .one()
                    )
                assert session_row["issuer"] == issuer.issuer
                assert session_row["subject"] == "sub-fullstack-1"
                assert session_row["actor_id"] == "actor_smoke"
                assert session_row["tenant_id"] == "tenant_smoke"
                with engine.begin() as connection:
                    consumed = connection.execute(
                        text(
                            "SELECT count(*) FROM oidc_login_transaction "
                            "WHERE consumed_at IS NOT NULL"
                        )
                    ).scalar_one()
                assert consumed >= 1

                cookie_names = {cookie["name"] for cookie in context.cookies()}
                assert "rag_session" not in cookie_names
                assert "rag_oidc_login" not in cookie_names
                provider_tokens = [
                    "provider-access-token-secret",
                    "provider-refresh-token-secret",
                    idp_state.last_id_token or "",
                ]
                html = page.content()
                storage = _browser_storage(page)
                for secret in provider_tokens:
                    assert secret not in html
                    assert secret not in storage
                    assert secret not in page.url
                assert "rag_session" not in storage

                overview_text = page.locator("body").inner_text()
                assert "kb_smoke" in overview_text

                page.get_by_text("Knowledge Bases", exact=True).first.click()
                page.get_by_role("heading", name="Knowledge Bases").wait_for(timeout=20000)
                page.get_by_label("Name").fill("Browser Created KB")
                page.get_by_role("button", name="Create knowledge base").click()
                _poll_db(
                    engine,
                    "SELECT count(*) FROM knowledge_base WHERE name = :name "
                    "AND tenant_id = 'tenant_smoke' AND created_by = 'actor_smoke'",
                    {"name": "Browser Created KB"},
                    1,
                )
                page.get_by_text("Browser Created KB").first.wait_for(timeout=20000)

                page.get_by_role("button", name="Sign out").click()
                page.get_by_role("button", name="Sign in with OIDC").wait_for(timeout=20000)
                _poll_db(
                    engine,
                    "SELECT count(*) FROM api_session WHERE session_id = :id "
                    "AND revoked_at IS NOT NULL AND revoked_reason = 'logout'",
                    {"id": session_id},
                    1,
                )
                browser.close()
            assert ui.poll() is None
    finally:
        if ui is not None:
            ui.terminate()
            try:
                ui.wait(timeout=10)
            except subprocess.TimeoutExpired:
                ui.kill()
                ui.wait(timeout=5)
        if backend_server is not None:
            backend_server.should_exit = True
        if backend_thread is not None:
            backend_thread.join(timeout=10)
        if engine is not None:
            engine.dispose()
        idp_server.shutdown()
        idp_server.server_close()
