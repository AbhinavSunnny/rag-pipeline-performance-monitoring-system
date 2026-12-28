"""ITER-006 Step 1 — end-to-end Streamlit document upload, versioning and citation evidence.

Real PostgreSQL/pgvector + real FastAPI API + local OIDC test IdP + real Streamlit UI +
headless Chromium (Playwright). No read-only mock API is used for the evidenced path.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import docx
import pypdf
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from playwright.sync_api import sync_playwright
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

from backend.api.app import create_app
from backend.api.auth import DevOidcIssuer, JwtValidator
from backend.services.answering import AnsweringService, DeterministicTestProvider
from backend.services.crypto import RawContentCipher
from backend.services.retrieval import HybridRetriever, RetrievalConfig
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
AUDIENCE = "rag-platform-api"
pytestmark = pytest.mark.integration

TENANT = "tenant_smoke"
ACTOR = "actor_smoke"
ACTOR_NOCAP = "actor_nocap"
KB = "kb_smoke"
KB_LABEL = "Full Stack KB (kb_smoke)"
SUBJECT = "sub-fullstack-1"
CONFIG_ID = "cfg_retrieval_iter006"
RAW_KEY = b"iter006-step1-raw-content-key-0123456789abcdef"
QUESTION = "What is the retention period for backups?"
TERMINAL_STATES = {"indexed", "duplicate", "quarantined", "failed"}

TXT_V1 = (
    b"Backup Policy: The retention period for backups is 30 days. "
    b"Backups are encrypted at rest using AES-256. Offsite copies are kept "
    b"for disaster recovery."
)
TXT_V2 = (
    b"Backup Policy: The retention period for backups is 45 days. "
    b"Backups are encrypted at rest using AES-256. Offsite copies are kept "
    b"for disaster recovery."
)
MD_CONTENT = (
    b"# Monitoring Runbook\n\nRestart the gateway service after confirming the "
    b"alert was acknowledged.\n\n- Check dashboards\n- Review alert rules\n"
)
HTML_CONTENT = (
    "<html><head><title>Guide</title></head><body>"
    "<nav>Menu home about contacts</nav>"
    "<article><h1>Reliability</h1><p>"
    + ("Reliability evidence paragraph with meaningful monitoring content. " * 8)
    + "</p></article><script>stealTokens()</script><footer>Copyright footer</footer>"
    "</body></html>"
).encode()
CSV_CONTENT = b"service,tier,owner\napi,1,platform\nworker,2,platform\n"
JSON_CONTENT = b'{"policy": "retention", "days": 30, "owner": "platform"}'


def _retrieval_config() -> RetrievalConfig:
    return RetrievalConfig(
        config_version_id=CONFIG_ID,
        top_k=5,
        min_vector_score=0.3,
        min_lexical_score=0.01,
        fusion_alpha=0.5,
        min_coverage_score=0.6,
        sufficiency_threshold=0.25,
        out_of_scope_threshold=0.1,
        min_question_tokens=2,
        claim_support_min_overlap=0.6,
    )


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


def _docx_bytes() -> bytes:
    document = docx.Document()
    document.add_heading("Reliability", level=2)
    document.add_paragraph("Operational evidence paragraph about monitoring.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pdf_bytes(text: str) -> bytes:
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = writer._add_object(
        pypdf.generic.DictionaryObject(
            {
                pypdf.generic.NameObject("/Type"): pypdf.generic.NameObject("/Font"),
                pypdf.generic.NameObject("/Subtype"): pypdf.generic.NameObject("/Type1"),
                pypdf.generic.NameObject("/BaseFont"): pypdf.generic.NameObject("/Helvetica"),
            }
        )
    )
    page[pypdf.generic.NameObject("/Resources")] = pypdf.generic.DictionaryObject(
        {
            pypdf.generic.NameObject("/Font"): pypdf.generic.DictionaryObject(
                {pypdf.generic.NameObject("/F1"): font}
            )
        }
    )
    stream = pypdf.generic.DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 10 20 Td ({text}) Tj ET".encode())
    page[pypdf.generic.NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _seed_identity(engine, retrieval_config: RetrievalConfig) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO tenant (tenant_id, name) VALUES (:tenant, 'Step1 Tenant')"),
            {"tenant": TENANT},
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (
                    actor_id, tenant_id, actor_type, display_name, status, external_id
                ) VALUES
                    (:actor, :tenant, 'person', 'Step1 User', 'active', :subject),
                    (:nocap, :tenant, 'person', 'No Capability User', 'active', NULL)
                """
            ),
            {"actor": ACTOR, "tenant": TENANT, "subject": SUBJECT, "nocap": ACTOR_NOCAP},
        )
        connection.execute(
            text("INSERT INTO role (role_code, display_name) VALUES ('kb_admin', 'KB Admin')")
        )
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('manage_kb', 'access'),
                    ('upload_document', 'access'),
                    ('manage_document', 'access'),
                    ('manage_quarantine', 'access'),
                    ('ask_question', 'access')
                """
            )
        )
        for capability in (
            "manage_kb",
            "upload_document",
            "manage_document",
            "manage_quarantine",
            "ask_question",
        ):
            connection.execute(
                text(
                    "INSERT INTO role_capability (role_code, capability_code) "
                    "VALUES ('kb_admin', :capability)"
                ),
                {"capability": capability},
            )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
                "VALUES (:actor, 'kb_admin', 'tenant', :tenant)"
            ),
            {"actor": ACTOR, "tenant": TENANT},
        )
        connection.execute(
            text(
                """
                INSERT INTO knowledge_base (
                    kb_id, tenant_id, name, data_classification, created_by
                ) VALUES (:kb, :tenant, 'Full Stack KB', 'production', :actor)
                """
            ),
            {"kb": KB, "tenant": TENANT, "actor": ACTOR},
        )
        connection.execute(
            text(
                """
                INSERT INTO kb_access_grant (
                    grant_id, kb_id, subject_type, subject_id, permission
                ) VALUES
                    ('grant_step1', :kb, 'actor', :actor, 'read'),
                    ('grant_step1_nocap', :kb, 'actor', :nocap, 'read')
                """
            ),
            {"kb": KB, "actor": ACTOR, "nocap": ACTOR_NOCAP},
        )
        parameters = json.dumps(retrieval_config.thresholds_snapshot(), sort_keys=True)
        connection.execute(
            text(
                """
                INSERT INTO config_version (
                    config_version_id, tenant_id, config_type, version_no,
                    parameters, digest, created_by, approved_by, approved_at, effective_at
                ) VALUES (
                    :cfg_id, :tenant, 'retrieval', 1,
                    CAST(:parameters AS jsonb), :digest, :actor, :actor, now(), now()
                )
                """
            ),
            {
                "cfg_id": CONFIG_ID,
                "tenant": TENANT,
                "parameters": parameters,
                "digest": hashlib.sha256(parameters.encode()).hexdigest(),
                "actor": ACTOR,
            },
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
                subject=SUBJECT,
                tenant_id=TENANT,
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


def _item_count(engine) -> int:
    with engine.begin() as connection:
        return int(
            connection.execute(
                text(
                    "SELECT count(*) FROM job_item ji JOIN job_run jr "
                    "ON jr.job_id = ji.job_id WHERE jr.tenant_id = :tenant AND jr.kb_id = :kb"
                ),
                {"tenant": TENANT, "kb": KB},
            ).scalar_one()
        )


def _latest_item(engine) -> dict[str, Any] | None:
    with engine.begin() as connection:
        row = (
            connection.execute(
                text(
                    """
                    SELECT ji.item_id, ji.state, ji.error_code, ji.doc_id,
                           ji.doc_version_id, ji.job_id
                    FROM job_item ji
                    JOIN job_run jr ON jr.job_id = ji.job_id
                    WHERE jr.tenant_id = :tenant AND jr.kb_id = :kb
                    ORDER BY jr.created_at DESC, ji.created_at DESC, ji.item_id DESC
                    LIMIT 1
                    """
                ),
                {"tenant": TENANT, "kb": KB},
            )
            .mappings()
            .first()
        )
    return dict(row) if row is not None else None


def _wait_item(engine, before_count: int, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        if _item_count(engine) > before_count:
            last = _latest_item(engine)
            if last is not None and last["state"] in TERMINAL_STATES:
                return last
        time.sleep(0.25)
    raise AssertionError(f"job item did not reach a terminal state; last={last!r}")


def _version_row(engine, doc_version_id: str) -> dict[str, Any]:
    with engine.begin() as connection:
        row = (
            connection.execute(
                text(
                    """
                    SELECT d.doc_id, d.title, d.lifecycle_state, d.current_version_id,
                           dv.doc_version_id, dv.version_no, dv.parser_name,
                           dv.extraction_status, dv.char_count,
                           (SELECT count(*) FROM chunk c
                            WHERE c.doc_version_id = dv.doc_version_id) AS chunks,
                           (SELECT iv.state FROM index_version iv
                            WHERE iv.doc_id = d.doc_id AND iv.version_no = dv.version_no
                            ORDER BY iv.created_at DESC LIMIT 1) AS index_state
                    FROM document d
                    JOIN document_version dv ON dv.doc_id = d.doc_id
                    WHERE dv.doc_version_id = :id
                    """
                ),
                {"id": doc_version_id},
            )
            .mappings()
            .first()
        )
    assert row is not None
    return dict(row)


def _doc_versions(engine, doc_id: str) -> list[dict[str, Any]]:
    with engine.begin() as connection:
        rows = (
            connection.execute(
                text(
                    """
                    SELECT doc_version_id, version_no, parser_name, extraction_status
                    FROM document_version WHERE doc_id = :doc
                    ORDER BY version_no
                    """
                ),
                {"doc": doc_id},
            )
            .mappings()
            .all()
        )
    return [dict(row) for row in rows]


def _quarantine_row(engine, item_id: str) -> dict[str, Any] | None:
    with engine.begin() as connection:
        row = (
            connection.execute(
                text(
                    """
                    SELECT quarantine_id, reason_code, state, doc_id, doc_version_id
                    FROM quarantine_record WHERE item_id = :item
                    """
                ),
                {"item": item_id},
            )
            .mappings()
            .first()
        )
    return dict(row) if row is not None else None


def _question_count(engine) -> int:
    with engine.begin() as connection:
        return int(
            connection.execute(
                text(
                    "SELECT count(*) FROM question WHERE tenant_id = :tenant "
                    "AND actor_id = :actor AND question_text = :question"
                ),
                {"tenant": TENANT, "actor": ACTOR, "question": QUESTION},
            ).scalar_one()
        )


def _latest_answer(engine) -> dict[str, Any] | None:
    with engine.begin() as connection:
        question = (
            connection.execute(
                text(
                    """
                    SELECT request_id FROM question
                    WHERE tenant_id = :tenant AND actor_id = :actor
                      AND question_text = :question
                    ORDER BY created_at DESC, request_id DESC LIMIT 1
                    """
                ),
                {"tenant": TENANT, "actor": ACTOR, "question": QUESTION},
            )
            .mappings()
            .first()
        )
        if question is None:
            return None
        answer = (
            connection.execute(
                text(
                    "SELECT answer_id, status, answer_text FROM answer WHERE request_id = :request"
                ),
                {"request": question["request_id"]},
            )
            .mappings()
            .first()
        )
        if answer is None:
            return None
        citations = (
            connection.execute(
                text(
                    """
                    SELECT citation_id, doc_id, doc_version_id, chunk_id,
                           validation_status, snippet
                    FROM citation WHERE answer_id = :answer
                    ORDER BY citation_id
                    """
                ),
                {"answer": answer["answer_id"]},
            )
            .mappings()
            .all()
        )
    return {"answer": dict(answer), "citations": [dict(row) for row in citations]}


def _wait_answer(engine, minimum_questions: int, timeout: float = 45.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        if _question_count(engine) >= minimum_questions:
            last = _latest_answer(engine)
            if last is not None:
                return last
        time.sleep(0.25)
    raise AssertionError(f"answer was not persisted; last={last!r}")


def _goto_view(page: Any, name: str) -> None:
    sidebar = page.locator('[data-testid="stSidebar"]')
    sidebar.get_by_text(name, exact=True).first.click()
    page.get_by_role("heading", name=name).wait_for(timeout=20000)


def _select_document(page: Any, doc_id: str) -> None:
    field = page.get_by_label("Document id", exact=True)
    if field.input_value() != doc_id:
        field.fill(doc_id)
        field.press("Enter")
    page.get_by_text("Versions and lifecycle").wait_for(timeout=20000)


def _open_document_detail(page: Any, doc_id: str) -> None:
    _goto_view(page, "Document detail")
    _select_document(page, doc_id)


def _select_question_kb(page: Any) -> None:
    multiselect = page.locator('[data-testid="stMultiSelect"]')
    if KB_LABEL in multiselect.inner_text():
        return
    page.get_by_label("KB scope").click()
    page.get_by_text(KB_LABEL, exact=True).last.click()


def _upload_via_ui(
    page: Any,
    engine: Any,
    *,
    title: str,
    doc_type: str,
    filename: str,
    mime_type: str,
    data: bytes,
) -> dict[str, Any]:
    before = _item_count(engine)
    page.get_by_label("Title", exact=True).fill(title)
    page.get_by_label("Document type", exact=True).fill(doc_type)
    page.locator('input[type="file"]').first.set_input_files(
        {"name": filename, "mimeType": mime_type, "buffer": data}
    )
    page.get_by_text(filename[:7], exact=False).first.wait_for(timeout=20000)
    page.get_by_role("button", name="Upload", exact=True).click()
    item = _wait_item(engine, before)
    page.get_by_text(str(item["job_id"]), exact=False).first.wait_for(timeout=30000)
    return item


def _upload_version_via_ui(
    page: Any,
    engine: Any,
    *,
    title: str,
    doc_type: str,
    filename: str,
    mime_type: str,
    data: bytes,
    expect_error: bool = False,
) -> dict[str, Any] | None:
    before = _item_count(engine)
    page.get_by_label("Title", exact=True).fill(title)
    page.get_by_label("Document type", exact=True).fill(doc_type)
    page.locator('input[type="file"]').first.set_input_files(
        {"name": filename, "mimeType": mime_type, "buffer": data}
    )
    page.get_by_text(filename[:7], exact=False).first.wait_for(timeout=20000)
    page.get_by_role("button", name="Upload new version", exact=True).click()
    if expect_error:
        page.get_by_text("Document detail request failed.", exact=False).first.wait_for(
            timeout=30000
        )
        return None
    item = _wait_item(engine, before)
    page.get_by_text(str(item["job_id"]), exact=False).first.wait_for(timeout=30000)
    return item


def _ask_via_ui(page: Any, engine: Any, minimum_questions: int, expect_text: str) -> dict[str, Any]:
    _select_question_kb(page)
    page.get_by_label("Question", exact=True).fill(QUESTION)
    page.get_by_role("button", name="Ask", exact=True).click()
    result = _wait_answer(engine, minimum_questions)
    page.get_by_text(expect_text, exact=False).first.wait_for(timeout=30000)
    return result


def _api_get_citation(api_port: int, citation_id: str, token: str) -> dict[str, Any]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{api_port}/api/v1/citations/{citation_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
        payload = json.loads(response.read().decode("utf-8"))
    return payload["citation"] if isinstance(payload.get("citation"), dict) else payload


def _api_post_multipart(
    api_port: int, token: str | None, *, title: str, filename: str, content: bytes
) -> tuple[int, str]:
    boundary = f"----step1{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for name, value in (("title", title), ("doc_type", "text")):
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
            "Content-Type: text/plain\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"http://127.0.0.1:{api_port}/api/v1/knowledge-bases/{KB}/documents",
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_step1_streamlit_document_upload_end_to_end(tmp_path: Path) -> None:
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
            retrieval_config = _retrieval_config()
            _seed_identity(engine, retrieval_config)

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
                ingestion_eager=True,
            )
            validator = JwtValidator(
                keys={issuer.kid: issuer.public_key},
                issuer=issuer.issuer,
                audience=issuer.audience,
            )
            answering = AnsweringService(
                engine,
                retriever=HybridRetriever(),
                provider=DeterministicTestProvider(),
                config=retrieval_config,
                cipher=RawContentCipher(RAW_KEY),
            )
            backend_app = create_app(
                settings,
                engine=engine,
                jwt_validator=validator,
                answering_service=answering,
            )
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
                page.get_by_role("button", name="Sign in with OIDC").click()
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
                deadline = time.monotonic() + 15
                session_id: str | None = None
                while time.monotonic() < deadline and session_id is None:
                    with engine.begin() as connection:
                        session_id = connection.execute(
                            text(
                                "SELECT session_id FROM api_session WHERE actor_id = :actor "
                                "AND tenant_id = :tenant AND revoked_at IS NULL"
                            ),
                            {"actor": ACTOR, "tenant": TENANT},
                        ).scalar_one_or_none()
                    if session_id is None:
                        time.sleep(0.25)
                assert session_id is not None
                cookie_names = {cookie["name"] for cookie in context.cookies()}
                assert "rag_session" not in cookie_names
                assert "rag_oidc_login" not in cookie_names

                def assert_no_browser_secrets() -> None:
                    tokens = [
                        "provider-access-token-secret",
                        "provider-refresh-token-secret",
                        idp_state.last_id_token or "",
                    ]
                    html = page.content()
                    storage = _browser_storage(page)
                    for secret in tokens:
                        assert secret not in html
                        assert secret not in storage
                        assert secret not in page.url
                    assert "rag_session" not in storage

                assert_no_browser_secrets()

                # Documents & Upload: empty state, then positive parser matrix.
                _goto_view(page, "Documents & Upload")
                page.get_by_text("No documents in the selected knowledge base.").wait_for(
                    timeout=20000
                )
                positives = [
                    (
                        "Step1 Backup Policy",
                        "text",
                        "step1-policy.txt",
                        "text/plain",
                        TXT_V1,
                        "stdlib_text",
                    ),
                    (
                        "Step1 Markdown Runbook",
                        "guide",
                        "step1-runbook.md",
                        "text/markdown",
                        MD_CONTENT,
                        "markdown_it",
                    ),
                    (
                        "Step1 HTML Guide",
                        "guide",
                        "step1-guide.html",
                        "text/html",
                        HTML_CONTENT,
                        "trafilatura_lxml",
                    ),
                    (
                        "Step1 CSV Inventory",
                        "guide",
                        "step1-inventory.csv",
                        "text/csv",
                        CSV_CONTENT,
                        "stdlib_csv",
                    ),
                    (
                        "Step1 JSON Config",
                        "guide",
                        "step1-config.json",
                        "application/json",
                        JSON_CONTENT,
                        "stdlib_json",
                    ),
                    (
                        "Step1 DOCX Report",
                        "guide",
                        "step1-report.docx",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        _docx_bytes(),
                        "python_docx",
                    ),
                    (
                        "Step1 PDF Report",
                        "guide",
                        "step1-report.pdf",
                        "application/pdf",
                        _pdf_bytes("Operational backup policy monitoring evidence page."),
                        "pypdf",
                    ),
                ]
                backup_doc_id = ""
                backup_v1_id = ""
                for title, doc_type, filename, mime, data, parser_name in positives:
                    item = _upload_via_ui(
                        page,
                        engine,
                        title=title,
                        doc_type=doc_type,
                        filename=filename,
                        mime_type=mime,
                        data=data,
                    )
                    assert item["state"] == "indexed", (title, item)
                    assert item["doc_id"] and item["doc_version_id"]
                    row = _version_row(engine, str(item["doc_version_id"]))
                    assert row["lifecycle_state"] == "indexed", (title, row)
                    assert row["index_state"] == "active", (title, row)
                    assert row["parser_name"] == parser_name, (title, row)
                    assert row["extraction_status"] == "extracted", (title, row)
                    assert int(row["chunks"]) >= 1, (title, row)
                    if title == "Step1 Backup Policy":
                        backup_doc_id = str(item["doc_id"])
                        backup_v1_id = str(item["doc_version_id"])
                assert backup_doc_id and backup_v1_id
                page.get_by_text(
                    "Documents, upload form and job progress are visible."
                ).first.wait_for(timeout=20000)

                # Negative matrix: corrupt/empty/unsupported quarantine reasons.
                negatives = [
                    ("Step1 Corrupt PDF", "corrupt.pdf", "application/pdf", b"%PDF-1.4 truncated"),
                    (
                        "Step1 Corrupt DOCX",
                        "corrupt.docx",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        b"not a docx package",
                    ),
                    ("Step1 Corrupt JSON", "corrupt.json", "application/json", b"{not-json"),
                    ("Step1 Empty File", "empty.txt", "text/plain", b""),
                    ("Step1 Unsupported", "payload.exe", "application/octet-stream", b"MZ\x90\x00"),
                ]
                corrupt_doc_id = ""
                for title, filename, mime, data in negatives:
                    item = _upload_via_ui(
                        page,
                        engine,
                        title=title,
                        doc_type="guide",
                        filename=filename,
                        mime_type=mime,
                        data=data,
                    )
                    assert item["state"] == "quarantined", (title, item)
                    expected_code = (
                        "unsupported_format"
                        if filename.endswith(".exe")
                        else "empty_file"
                        if filename == "empty.txt"
                        else "corrupt_document"
                    )
                    assert item["error_code"] == expected_code, (title, item)
                    quarantine = _quarantine_row(engine, str(item["item_id"]))
                    assert quarantine is not None, (title, item)
                    assert quarantine["reason_code"] == expected_code, (title, quarantine)
                    assert quarantine["state"] == "open", (title, quarantine)
                    if expected_code == "corrupt_document":
                        assert item["doc_id"] is not None, (title, item)
                        corrupt_row = _version_row(engine, str(item["doc_version_id"]))
                        assert corrupt_row["lifecycle_state"] == "quarantined", corrupt_row
                        assert corrupt_row["extraction_status"] == "failed", corrupt_row
                        if title == "Step1 Corrupt PDF":
                            corrupt_doc_id = str(item["doc_id"])
                assert corrupt_doc_id

                # Duplicate upload: no new document/chunks, no-op terminal state.
                doc_count_before = _scalar(engine, "SELECT count(*) FROM document")
                chunk_count_before = _scalar(engine, "SELECT count(*) FROM chunk")
                duplicate_item = _upload_via_ui(
                    page,
                    engine,
                    title="Step1 Duplicate Policy",
                    doc_type="text",
                    filename="step1-duplicate.txt",
                    mime_type="text/plain",
                    data=TXT_V1,
                )
                assert duplicate_item["state"] == "duplicate", duplicate_item
                assert duplicate_item["error_code"] == "duplicate_document", duplicate_item
                assert str(duplicate_item["doc_id"]) == backup_doc_id, duplicate_item
                assert str(duplicate_item["doc_version_id"]) == backup_v1_id, duplicate_item
                assert _scalar(engine, "SELECT count(*) FROM document") == doc_count_before
                assert _scalar(engine, "SELECT count(*) FROM chunk") == chunk_count_before

                # Document detail: quarantined document JSON and quarantine section.
                _open_document_detail(page, corrupt_doc_id)
                page.get_by_text(corrupt_doc_id, exact=False).first.wait_for(timeout=20000)
                body = page.locator("body").inner_text()
                assert '"lifecycle_state":"quarantined"' in body, body[:1500]
                assert '"reason_code":"corrupt_document"' in body, body[:1500]
                page.get_by_text("Quarantine", exact=True).wait_for(timeout=20000)

                # Document detail: backup doc v1 visible.
                _select_document(page, backup_doc_id)
                page.get_by_text(backup_v1_id, exact=False).first.wait_for(timeout=20000)

                # Ask & Answer (v1): grounded answer and valid upload citation.
                _goto_view(page, "Ask & Answer")
                first = _ask_via_ui(page, engine, 1, "30 days")
                assert first["answer"]["status"] == "answered", first
                assert "30 days" in first["answer"]["answer_text"], first
                citations = first["citations"]
                assert citations, first
                v1_citations = [c for c in citations if str(c["doc_version_id"]) == backup_v1_id]
                assert v1_citations, citations
                v1_citation = v1_citations[0]
                assert str(v1_citation["doc_id"]) == backup_doc_id
                assert v1_citation["validation_status"] == "valid", v1_citation
                page.get_by_text(str(v1_citation["citation_id"]), exact=False).first.wait_for(
                    timeout=20000
                )
                expander = (
                    page.locator('[data-testid="stExpander"]')
                    .filter(has_text=str(v1_citation["citation_id"]))
                    .first
                )
                expander.locator("summary").click()
                page.get_by_text(backup_v1_id, exact=False).first.wait_for(timeout=20000)
                assert_no_browser_secrets()

                # Document detail: error state on an invalid version submission (empty title).
                _open_document_detail(page, backup_doc_id)
                _upload_version_via_ui(
                    page,
                    engine,
                    title="",
                    doc_type="text",
                    filename="step1-invalid-version.txt",
                    mime_type="text/plain",
                    data=b"Invalid version submission with no title.",
                    expect_error=True,
                )
                assert len(_doc_versions(engine, backup_doc_id)) == 1

                # Document detail: version history replacement (v1 retained, v2 active).
                old_chunks = int(_version_row(engine, backup_v1_id)["chunks"])
                version_item = _upload_version_via_ui(
                    page,
                    engine,
                    title="Step1 Backup Policy",
                    doc_type="text",
                    filename="step1-policy-v2.txt",
                    mime_type="text/plain",
                    data=TXT_V2,
                )
                assert version_item is not None
                assert version_item["state"] == "indexed", version_item
                versions = _doc_versions(engine, backup_doc_id)
                assert [int(row["version_no"]) for row in versions] == [1, 2], versions
                assert any(str(row["doc_version_id"]) == backup_v1_id for row in versions)
                backup_v2_id = str(version_item["doc_version_id"])
                assert any(str(row["doc_version_id"]) == backup_v2_id for row in versions)
                current_version = _scalar(
                    engine,
                    "SELECT current_version_id FROM document WHERE doc_id = :doc",
                    doc=backup_doc_id,
                )
                assert str(current_version) == backup_v2_id
                assert int(_version_row(engine, backup_v1_id)["chunks"]) == old_chunks
                assert _version_row(engine, backup_v1_id)["index_state"] == "superseded"
                v2_row = _version_row(engine, backup_v2_id)
                assert v2_row["index_state"] == "active", v2_row
                assert v2_row["parser_name"] == "stdlib_text", v2_row

                # Old citation still resolves through the real API after re-index.
                token = issuer.issue_access_token(
                    actor_id=ACTOR,
                    tenant_id=TENANT,
                    session_id=str(session_id),
                    ttl_seconds=600,
                )
                old_citation = _api_get_citation(api_port, str(v1_citation["citation_id"]), token)
                assert str(old_citation["doc_version_id"]) == backup_v1_id, old_citation
                assert str(old_citation["citation_id"]) == str(v1_citation["citation_id"])

                # Real API document list reflects uploads, duplicates and quarantine states.
                list_request = urllib.request.Request(
                    f"http://127.0.0.1:{api_port}/api/v1/knowledge-bases/{KB}/documents?limit=50",
                    headers={"Authorization": f"Bearer {token}"},
                )
                with urllib.request.urlopen(list_request, timeout=10) as list_response:
                    assert list_response.status == 200
                    listed = json.loads(list_response.read().decode("utf-8"))["items"]
                lifecycles = {item["title"]: item["lifecycle_state"] for item in listed}
                assert lifecycles.get("Step1 Backup Policy") == "indexed", lifecycles
                for title, _doc_type, _filename, _mime, _data, _parser in positives:
                    assert lifecycles.get(title) == "indexed", (title, lifecycles.get(title))
                for title in ("Step1 Corrupt PDF", "Step1 Corrupt DOCX", "Step1 Corrupt JSON"):
                    assert lifecycles.get(title) == "quarantined", (title, lifecycles.get(title))
                assert "Step1 Duplicate Policy" not in lifecycles
                assert "Step1 Empty File" not in lifecycles
                assert "Step1 Unsupported" not in lifecycles

                # Ask & Answer (v2): current version is retrieved and cited.
                _goto_view(page, "Ask & Answer")
                second = _ask_via_ui(page, engine, 2, "45 days")
                assert second["answer"]["status"] == "answered", second
                assert "45 days" in second["answer"]["answer_text"], second
                v2_citations = [
                    c for c in second["citations"] if str(c["doc_version_id"]) == backup_v2_id
                ]
                assert v2_citations, second["citations"]
                assert v2_citations[0]["validation_status"] == "valid", v2_citations[0]
                page.get_by_text(str(v2_citations[0]["citation_id"]), exact=False).first.wait_for(
                    timeout=20000
                )
                assert_no_browser_secrets()

                # Security checks at the real API: unauthenticated and capability-denied.
                items_before_api = _item_count(engine)
                unauth_status, _ = _api_post_multipart(
                    api_port, None, title="Unauth Upload", filename="unauth.txt", content=b"x"
                )
                assert unauth_status == 401, unauth_status
                nocap_token = issuer.issue_access_token(
                    actor_id=ACTOR_NOCAP,
                    tenant_id=TENANT,
                    session_id=str(session_id),
                    ttl_seconds=600,
                )
                denied_status, denied_body = _api_post_multipart(
                    api_port,
                    nocap_token,
                    title="Denied Upload",
                    filename="denied.txt",
                    content=b"denied content",
                )
                assert denied_status == 403, (denied_status, denied_body)
                assert "insufficient_capability" in denied_body, denied_body
                assert _item_count(engine) == items_before_api, "denied/unauthenticated upload ran"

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


def _scalar(engine, query: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(query), params).scalar_one()
