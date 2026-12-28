"""Unit tests for server-side Streamlit OIDC login wiring."""

from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from frontend.streamlit_app import app as streamlit_app
from frontend.streamlit_app.api_client import ApiClient, ApiError
from frontend.streamlit_app.oidc_auth import (
    OidcRedirectError,
    PendingLoginStore,
    authorization_redirect_html,
    parse_oidc_callback,
)


class _FakeSidebar:
    def __init__(self, *, click_login: bool = False) -> None:
        self.click_login = click_login
        self.calls: list[tuple[str, Any]] = []

    def header(self, value: str) -> None:
        self.calls.append(("header", value))

    def caption(self, value: str) -> None:
        self.calls.append(("caption", value))

    def write(self, value: Any) -> None:
        self.calls.append(("write", value))

    def warning(self, value: str) -> None:
        self.calls.append(("warning", value))

    def error(self, value: str) -> None:
        self.calls.append(("error", value))

    def button(self, label: str, **kwargs: Any) -> bool:
        self.calls.append(("button", label))
        return self.click_login and label == "Sign in with OIDC"


class _FakeQueryParams(dict[str, Any]):
    def clear(self) -> None:
        super().clear()


class _FakeStreamlit:
    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.query_params = _FakeQueryParams(params or {})
        self.sidebar = _FakeSidebar(click_login=True)
        self.session_state: dict[str, Any] = {}
        self.messages: list[tuple[str, str]] = []
        self.markdowns: list[tuple[str, bool]] = []
        self.stopped = False

    def markdown(self, value: str, *, unsafe_allow_html: bool = False) -> None:
        self.markdowns.append((value, unsafe_allow_html))

    def caption(self, value: str) -> None:
        self.messages.append(("caption", value))

    def info(self, value: str) -> None:
        self.messages.append(("info", value))

    def error(self, value: str) -> None:
        self.messages.append(("error", value))

    def success(self, value: str) -> None:
        self.messages.append(("success", value))

    def stop(self) -> None:
        self.stopped = True


class _FakeLoginClient:
    def __init__(self) -> None:
        self.has_token = False
        self.calls: list[tuple[str, Any]] = []

    def start_oidc_login(self) -> str:
        self.calls.append(("start_oidc_login", None))
        return "https://idp.example.test/authorize?state=s1&nonce=n1"


def test_pending_login_store_expiry_and_callback_helpers() -> None:
    now = [100.0]
    store = PendingLoginStore(ttl_seconds=10, clock=lambda: now[0])
    store.put("state-1", "binding-1")
    assert store.pop("state-1") == "binding-1"
    assert store.pop("state-1") is None

    store.put("state-2", "binding-2")
    now[0] = 111.0
    assert store.pop("state-2") is None

    params = parse_oidc_callback({"state": [" state-9 "], "code": "code-9", "error": ""})
    assert params == {"state": "state-9", "code": "code-9", "error": None}

    markup = authorization_redirect_html("https://idp.example.test/auth?a=1&b=2")
    assert 'http-equiv="refresh"' in markup
    assert "https://idp.example.test/auth?a=1&amp;b=2" in markup
    assert authorization_redirect_html("http://127.0.0.1:8765/auth")
    with pytest.raises(OidcRedirectError):
        authorization_redirect_html("http://idp.example.test/auth")
    with pytest.raises(OidcRedirectError):
        authorization_redirect_html("javascript:alert(1)")


def test_streamlit_api_client_oidc_flow_is_server_side_and_csrf_protected() -> None:
    captured: list[dict[str, Any]] = []
    state: dict[str, Any] = {"revoked": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def _send(
            self,
            status: int,
            payload: dict[str, Any] | None = None,
            *,
            headers: list[tuple[str, str]] | None = None,
        ) -> None:
            body = json.dumps(payload or {}).encode("utf-8")
            self.send_response(status)
            for key, value in headers or []:
                self.send_header(key, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            captured.append(
                {
                    "method": "GET",
                    "path": parsed.path,
                    "query": urllib.parse.parse_qs(parsed.query),
                    "cookie": self.headers.get("cookie"),
                    "csrf": self.headers.get("x-csrf-token"),
                }
            )
            if parsed.path == "/api/v1/auth/oidc/login":
                location = (
                    "https://idp.example.test/authorize?state=state-1&nonce=n1"
                    "&code_challenge=challenge&code_challenge_method=S256"
                )
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header(
                    "Set-Cookie",
                    "rag_oidc_login=binding-secret; Path=/; HttpOnly; Secure; SameSite=lax",
                )
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if parsed.path == "/api/v1/auth/oidc/callback":
                query = urllib.parse.parse_qs(parsed.query)
                if (
                    query.get("state") != ["state-1"]
                    or query.get("code") != ["code-1"]
                    or self.headers.get("cookie") != "rag_oidc_login=binding-secret"
                ):
                    self._send(
                        400,
                        {"error": {"code": "oidc_state_invalid", "message": "bad state"}},
                    )
                    return
                self._send(
                    200,
                    {
                        "status": "authenticated",
                        "session_id": "sess_1",
                        "actor_id": "actor_api",
                        "tenant_id": "tenant_api",
                        "issuer": "http://issuer.test",
                        "expires_at": "2026-12-28T00:00:00Z",
                        "csrf_token": "csrf-secret",
                    },
                    headers=[
                        (
                            "Set-Cookie",
                            "rag_session=session-secret; Path=/; HttpOnly; Secure; SameSite=strict",
                        )
                    ],
                )
                return
            if parsed.path == "/api/v1/me":
                if state["revoked"] or self.headers.get("cookie") != "rag_session=session-secret":
                    self._send(
                        401,
                        {"error": {"code": "unauthenticated", "message": "expired"}},
                    )
                    return
                self._send(
                    200,
                    {
                        "actor_id": "actor_api",
                        "tenant_id": "tenant_api",
                        "session_id": "sess_1",
                    },
                )
                return
            self._send(404, {"error": {"code": "not_found", "message": "missing"}})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            captured.append(
                {
                    "method": "POST",
                    "path": self.path,
                    "cookie": self.headers.get("cookie"),
                    "csrf": self.headers.get("x-csrf-token"),
                    "body": body,
                }
            )
            if self.path == "/api/v1/knowledge-bases":
                if (
                    self.headers.get("cookie") != "rag_session=session-secret"
                    or self.headers.get("x-csrf-token") != "csrf-secret"
                ):
                    self._send(403, {"error": {"code": "csrf_invalid", "message": "bad"}})
                    return
                self._send(200, {"kb_id": "kb_1", "name": "KB"})
                return
            if self.path == "/api/v1/auth/logout":
                if (
                    self.headers.get("cookie") != "rag_session=session-secret"
                    or self.headers.get("x-csrf-token") != "csrf-secret"
                ):
                    self._send(403, {"error": {"code": "csrf_invalid", "message": "bad"}})
                    return
                state["revoked"] = True
                self._send(200, {"status": "logged_out"})
                return
            self._send(404, {"error": {"code": "not_found", "message": "missing"}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = ApiClient(
            f"http://127.0.0.1:{port}",
            pending_logins=PendingLoginStore(),
        )
        assert client.has_token is False
        location = client.start_oidc_login()
        assert "state=state-1" in location
        assert "binding-secret" not in repr(client)
        metadata = client.complete_oidc_login(state="state-1", code="code-1")
        assert metadata["actor_id"] == "actor_api"
        assert metadata["tenant_id"] == "tenant_api"
        assert "csrf_token" not in metadata
        assert "provider" not in json.dumps(metadata).lower()
        assert client.has_token is True
        assert client.uses_session_cookie is True
        assert "session-secret" not in repr(client)
        assert "csrf-secret" not in repr(client)

        assert client.me()["actor_id"] == "actor_api"
        assert client.create_knowledge_base("KB", "test")["kb_id"] == "kb_1"
        mutation = next(item for item in captured if item.get("path") == "/api/v1/knowledge-bases")
        assert mutation["csrf"] == "csrf-secret"
        me_request = next(item for item in captured if item.get("path") == "/api/v1/me")
        assert me_request["csrf"] is None

        assert client.logout() == {"status": "logged_out"}
        assert client.has_token is False
        assert "session-secret" not in repr(client)
        with pytest.raises(ApiError) as exc_info:
            client.me()
        assert exc_info.value.status_code == 401
        with pytest.raises(ApiError) as replay:
            client.complete_oidc_login(state="state-1", code="code-1")
        assert replay.value.code == "oidc_state_invalid"
    finally:
        server.shutdown()
        server.server_close()


def test_streamlit_app_oidc_login_button_and_callback_clear_query_params(monkeypatch) -> None:
    fake_ui = _FakeStreamlit()
    fake_client = _FakeLoginClient()
    fake_ui.session_state["api_client"] = fake_client
    monkeypatch.setattr(streamlit_app, "st", fake_ui)
    assert streamlit_app._session_sidebar() is None
    assert fake_client.calls == [("start_oidc_login", None)]
    assert fake_ui.markdowns
    markup, unsafe = fake_ui.markdowns[-1]
    assert unsafe is True
    assert "idp.example.test/authorize" in markup
    assert fake_ui.stopped is True

    callback_ui = _FakeStreamlit({"state": "state-2", "code": "code-2"})
    monkeypatch.setattr(streamlit_app, "st", callback_ui)
    callback_client = ApiClient(
        "http://127.0.0.1:1",
        pending_logins=PendingLoginStore(),
    )
    callback_client.start_oidc_login = lambda: (_ for _ in ()).throw(  # type: ignore[method-assign]
        AssertionError("not called")
    )
    captured_callback: dict[str, str] = {}

    def complete(**kwargs: str) -> dict[str, str]:
        captured_callback.update(kwargs)
        return {"status": "authenticated"}

    callback_client.complete_oidc_login = complete  # type: ignore[method-assign]
    assert streamlit_app._handle_oidc_callback(callback_client) is True
    assert captured_callback == {"state": "state-2", "code": "code-2"}
    assert callback_ui.query_params == {}
    assert ("success", "Signed in with OIDC.") in callback_ui.messages

    error_ui = _FakeStreamlit({"error": "access_denied", "state": "s"})
    monkeypatch.setattr(streamlit_app, "st", error_ui)
    assert streamlit_app._handle_oidc_callback(callback_client) is False
    assert error_ui.query_params == {}
    assert any(kind == "error" for kind, _ in error_ui.messages)
