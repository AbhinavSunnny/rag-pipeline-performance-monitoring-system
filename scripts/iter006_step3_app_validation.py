"""ITER-006 Step 3 live application validation against the running local stack.

Drives the running Streamlit UI (127.0.0.1:8510) with headless Chromium
(Playwright) and the real FastAPI backend (127.0.0.1:8010) + local OIDC test
IdP (127.0.0.1:8765) as `actor_iter006_owner` / `tenant_iter006_dev`.

Validates: OIDC login, overview health, knowledge-base selection, document
upload for every supported parser format plus an unsupported-format negative
case, processing/indexing, Ask & Answer with citations and source traceability,
the empty/error UI states, Sources and Evaluations views.

Controlled test documents only; no credentials or personal data; no production
targets. Writes evidence under docs/operations/evidence/ITER-006/step3/.
"""

from __future__ import annotations

import io
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import docx
import httpx
import pypdf
from playwright.sync_api import sync_playwright
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api.auth import DevOidcIssuer  # noqa: E402
from rag.config import Settings  # noqa: E402

UI = "http://127.0.0.1:8510"
API = "http://127.0.0.1:8010"
TENANT = "tenant_iter006_dev"
ACTOR = "actor_iter006_owner"
KB = "kb_external_docs_test"
KB_LABEL = "External Documentation Test KB (kb_external_docs_test)"
EVIDENCE_DIR = ROOT / "docs" / "operations" / "evidence" / "ITER-006" / "step3"
RUN_TAG = "2026-12-28"
QUESTION = "What is the synthetic inventory batch code in the Step 3 validation policy?"
EXPECTED_ANSWER_FRAGMENT = "ZX-4471"
OUT_OF_SCOPE_QUESTION = "What is the capital city of France?"

TXT_CONTENT = (
    b"Step 3 validation policy. The synthetic inventory batch code for this controlled "
    b"test document is ZX-4471. The review owner is the platform team. Retention for the "
    b"validation corpus is 14 days."
)
MD_CONTENT = (
    b"# Step 3 Validation Runbook\n\nRestart the validation worker after confirming the "
    b"alert was acknowledged.\n\n- Check dashboards\n- Review alert rules\n"
)
HTML_CONTENT = (
    "<html><head><title>Validation Guide</title></head><body>"
    "<article><h1>Step 3 Validation Guide</h1><p>"
    + ("The validation guide paragraph carries meaningful monitoring content. " * 6)
    + "</p></article></body></html>"
).encode()
CSV_CONTENT = b"service,tier,owner\nvalidation-api,1,platform\nvalidation-worker,2,platform\n"
JSON_CONTENT = b'{"validation": "step3", "retention_days": 14, "owner": "platform"}'
DOCX_PARAGRAPH = "Step 3 validation report paragraph about operational monitoring."
PDF_TEXT = "Step 3 validation PDF report about operational monitoring."


def _docx_bytes() -> bytes:
    document = docx.Document()
    document.add_heading("Step 3 Validation Report", level=2)
    document.add_paragraph(DOCX_PARAGRAPH)
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pdf_bytes(text_value: str) -> bytes:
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
    stream.set_data(f"BT /F1 12 Tf 10 20 Td ({text_value}) Tj ET".encode())
    page[pypdf.generic.NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


UPLOAD_MATRIX = [
    {
        "key": "txt",
        "title": f"Step3 Validation TXT {RUN_TAG}",
        "doc_type": "policy",
        "filename": "step3-validation.txt",
        "mime": "text/plain",
        "data": TXT_CONTENT,
        "parser": "stdlib_text",
    },
    {
        "key": "md",
        "title": f"Step3 Validation MD {RUN_TAG}",
        "doc_type": "guide",
        "filename": "step3-validation.md",
        "mime": "text/markdown",
        "data": MD_CONTENT,
        "parser": "markdown_it",
    },
    {
        "key": "html",
        "title": f"Step3 Validation HTML {RUN_TAG}",
        "doc_type": "guide",
        "filename": "step3-validation.html",
        "mime": "text/html",
        "data": HTML_CONTENT,
        "parser": "trafilatura_lxml",
    },
    {
        "key": "csv",
        "title": f"Step3 Validation CSV {RUN_TAG}",
        "doc_type": "guide",
        "filename": "step3-validation.csv",
        "mime": "text/csv",
        "data": CSV_CONTENT,
        "parser": "stdlib_csv",
    },
    {
        "key": "json",
        "title": f"Step3 Validation JSON {RUN_TAG}",
        "doc_type": "config",
        "filename": "step3-validation.json",
        "mime": "application/json",
        "data": JSON_CONTENT,
        "parser": "stdlib_json",
    },
    {
        "key": "docx",
        "title": f"Step3 Validation DOCX {RUN_TAG}",
        "doc_type": "report",
        "filename": "step3-validation.docx",
        "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "data": _docx_bytes(),
        "parser": "python_docx",
    },
    {
        "key": "pdf",
        "title": f"Step3 Validation PDF {RUN_TAG}",
        "doc_type": "report",
        "filename": "step3-validation.pdf",
        "mime": "application/pdf",
        "data": _pdf_bytes(PDF_TEXT),
        "parser": "pypdf",
    },
]


def _goto_view(page: Any, name: str) -> None:
    sidebar = page.locator('[data-testid="stSidebar"]')
    sidebar.get_by_text(name, exact=True).first.click()
    page.get_by_role("heading", name=name).wait_for(timeout=20000)


def _click_continue_sign_in(page: Any) -> None:
    for _ in range(40):
        if page.get_by_text(f"Actor: {ACTOR}").count():
            return
        link = page.get_by_role("link", name="Continue sign-in")
        if link.count():
            link.first.click()
            return
        page.wait_for_timeout(500)
    raise AssertionError("OIDC sign-in did not complete")


def _wait_documents_indexed(engine, titles: list[str], timeout: float = 120.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    result: dict[str, Any] = {}
    while time.monotonic() < deadline:
        result = {}
        with engine.connect() as connection:
            for title in titles:
                row = (
                    connection.execute(
                        text(
                            """
                            SELECT d.doc_id, d.lifecycle_state, d.current_version_id,
                                   dv.parser_name, dv.extraction_status,
                                   (SELECT count(*) FROM chunk c
                                    WHERE c.doc_version_id = d.current_version_id) AS chunks
                            FROM document d
                            JOIN document_version dv ON dv.doc_version_id = d.current_version_id
                            WHERE d.title = :title
                            ORDER BY d.created_at DESC LIMIT 1
                            """
                        ),
                        {"title": title},
                    )
                    .mappings()
                    .first()
                )
                if row is not None:
                    result[title] = dict(row)
        if len(result) == len(titles) and all(
            row["lifecycle_state"] == "indexed" and int(row["chunks"]) >= 1
            for row in result.values()
        ):
            return result
        time.sleep(0.5)
    raise AssertionError(f"documents did not finish indexing: {json.dumps(result, default=str)}")


def _existing_document(engine, title: str) -> dict[str, Any] | None:
    with engine.connect() as connection:
        row = (
            connection.execute(
                text(
                    """
                    SELECT d.doc_id, d.lifecycle_state, dv.parser_name, dv.extraction_status,
                           (SELECT count(*) FROM chunk c
                            WHERE c.doc_version_id = d.current_version_id) AS chunks
                    FROM document d
                    JOIN document_version dv ON dv.doc_version_id = d.current_version_id
                    WHERE d.title = :title
                    ORDER BY d.created_at DESC LIMIT 1
                    """
                ),
                {"title": title},
            )
            .mappings()
            .first()
        )
    return dict(row) if row is not None else None


def _wait_quarantined(engine, reason: str, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT quarantine_id, reason_code, state, item_id FROM quarantine_record "
                        "WHERE reason_code = :reason ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"reason": reason},
                )
                .mappings()
                .first()
            )
        if row is not None:
            last = dict(row)
            if row["state"] is not None:
                return last
        time.sleep(0.5)
    raise AssertionError(f"quarantine record not created: {last!r}")


def _upload_via_ui(page: Any, entry: dict[str, Any]) -> None:
    page.get_by_label("Title", exact=True).fill(entry["title"])
    page.get_by_label("Document type", exact=True).fill(entry["doc_type"])
    page.locator('input[type="file"]').first.set_input_files(
        {
            "name": entry["filename"],
            "mimeType": entry["mime"],
            "buffer": entry["data"],
        }
    )
    page.get_by_text(entry["filename"][:7], exact=False).first.wait_for(timeout=20000)
    page.get_by_role("button", name="Upload", exact=True).click()


def main() -> None:
    settings = Settings()
    engine = create_engine(settings.database_url)
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    evidence: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "ui_url": UI,
        "api_url": API,
        "tenant": TENANT,
        "actor": ACTOR,
        "kb": KB,
        "run_tag": RUN_TAG,
    }
    health = httpx.get(f"{API}/health", timeout=10).json()
    ready = httpx.get(f"{API}/ready", timeout=10).json()
    ui_health = httpx.get(f"{UI}/_stcore/health", timeout=10).text
    evidence["health"] = {"api_health": health, "api_ready": ready, "ui_health": ui_health}
    assert health.get("status") == "ok"
    assert ready.get("status") == "ready"
    assert ui_health.strip() == "ok"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        page.goto(UI, wait_until="networkidle")
        page.get_by_role("button", name="Sign in with OIDC").click()
        _click_continue_sign_in(page)
        page.get_by_text(f"Actor: {ACTOR}").wait_for(timeout=30000)
        page.get_by_text(f"Tenant: {TENANT}").wait_for(timeout=20000)
        page.get_by_text("Roles: tenant_admin").wait_for(timeout=20000)
        page.get_by_text("Session active for", exact=False).wait_for(timeout=20000)
        page.wait_for_function(
            "() => !window.location.search.includes('code=') "
            "&& !window.location.search.includes('state=')",
            timeout=15000,
        )
        cookie_names = sorted(cookie["name"] for cookie in context.cookies())
        storage = page.evaluate(
            "() => JSON.stringify({local: Object.assign({}, localStorage), "
            "session: Object.assign({}, sessionStorage)})"
        )
        evidence["oidc_login"] = {
            "actor": ACTOR,
            "tenant": TENANT,
            "roles": "tenant_admin",
            "session_timer_visible": True,
            "cookies": cookie_names,
            "no_rag_cookie_names": "rag_session" not in cookie_names
            and "rag_oidc_login" not in cookie_names,
            "no_token_in_storage": "access_token" not in str(storage)
            and "id_token" not in str(storage),
        }
        assert evidence["oidc_login"]["no_rag_cookie_names"] is True
        assert evidence["oidc_login"]["no_token_in_storage"] is True
        me_body = httpx.get(
            f"{API}/api/v1/me",
            headers={"Authorization": f"Bearer {_owner_token(settings)}"},
            timeout=20.0,
        ).json()
        evidence["owner_capabilities"] = sorted(me_body.get("capabilities", []))

        # Overview: dashboard + service health.
        page.get_by_role("heading", name="Overview").wait_for(timeout=20000)
        page.get_by_text("API health, readiness and session summary are visible.").first.wait_for(
            timeout=20000
        )
        overview_text = page.inner_text("body")
        evidence["overview"] = {
            "heading": "Overview",
            "shows_health": "health" in overview_text and "ok" in overview_text,
            "shows_ready": "ready" in overview_text,
            "shows_identity": ACTOR in overview_text,
            "text_excerpt": overview_text[:600],
        }
        page.screenshot(path=str(EVIDENCE_DIR / "app-validation-overview.png"))

        # Knowledge Bases: selection visibility.
        _goto_view(page, "Knowledge Bases")
        page.get_by_text("Knowledge bases and scoped actions are visible.").first.wait_for(
            timeout=20000
        )
        page.wait_for_timeout(1000)
        kb_html = page.content()
        kb_text = page.inner_text("body")
        evidence["knowledge_bases"] = {
            "kb_visible": "kb_external_docs_test" in kb_html,
            "kb_name_visible": "External Documentation Test KB" in kb_html,
            "text_excerpt": kb_text[:400],
        }

        # Documents & Upload: KB selection + supported formats + negative case.
        _goto_view(page, "Documents & Upload")
        page.get_by_text("Documents, upload form and job progress are visible.").wait_for(
            timeout=20000
        )
        uploads: dict[str, Any] = {}
        for entry in UPLOAD_MATRIX:
            existing = _existing_document(engine, entry["title"])
            if existing is not None and existing["parser_name"] == entry["parser"]:
                uploads[entry["key"]] = {
                    "title": entry["title"],
                    "filename": entry["filename"],
                    "mime": entry["mime"],
                    "expected_parser": entry["parser"],
                    "doc_id": existing["doc_id"],
                    "lifecycle_state": existing["lifecycle_state"],
                    "parser_name": existing["parser_name"],
                    "extraction_status": existing["extraction_status"],
                    "chunks": int(existing["chunks"]),
                    "parser_matched": True,
                    "uploaded_via_ui_this_run": False,
                    "resumed_existing_document": True,
                }
                continue
            _upload_via_ui(page, entry)
            uploads[entry["key"]] = {
                "title": entry["title"],
                "filename": entry["filename"],
                "mime": entry["mime"],
                "expected_parser": entry["parser"],
                "uploaded_via_ui_this_run": True,
            }
            page.get_by_text("job_id", exact=False).first.wait_for(timeout=30000)
            page.wait_for_timeout(1500)
        # Fresh UI upload probe: UI upload -> Valkey -> Celery worker -> indexed.
        # If an earlier partial validation run already uploaded it, resume the
        # existing indexed document instead of uploading duplicate content.
        probe_title = f"Step3 Validation Upload Probe2 {RUN_TAG}"
        probe_entry = {
            "title": probe_title,
            "doc_type": "policy",
            "filename": "step3-upload-probe2.txt",
            "mime": "text/plain",
            "data": (
                b"Step 3 upload probe round two. The probe checksum marker is R2-5521. "
                b"Uploads are processed by the ingestion worker and indexed for retrieval."
            ),
        }
        probe_existing = _existing_document(engine, probe_title)
        probe_uploaded_this_run = probe_existing is None
        if probe_uploaded_this_run:
            _upload_via_ui(page, probe_entry)
            page.get_by_text("job_id", exact=False).first.wait_for(timeout=30000)
            page.wait_for_timeout(1500)
        indexed = _wait_documents_indexed(
            engine, [e["title"] for e in UPLOAD_MATRIX] + [probe_title]
        )
        for entry in UPLOAD_MATRIX:
            row = indexed[entry["title"]]
            uploads[entry["key"]].update(
                {
                    "doc_id": row["doc_id"],
                    "lifecycle_state": row["lifecycle_state"],
                    "parser_name": row["parser_name"],
                    "extraction_status": row["extraction_status"],
                    "chunks": int(row["chunks"]),
                    "parser_matched": row["parser_name"] == entry["parser"],
                }
            )
            assert row["parser_name"] == entry["parser"], entry["key"]
            assert row["lifecycle_state"] == "indexed", entry["key"]
        probe_row = indexed[probe_title]
        evidence["live_ui_upload_probe"] = {
            "title": probe_title,
            "filename": probe_entry["filename"],
            "doc_id": probe_row["doc_id"],
            "parser_name": probe_row["parser_name"],
            "lifecycle_state": probe_row["lifecycle_state"],
            "chunks": int(probe_row["chunks"]),
            "uploaded_via_ui_this_run": probe_uploaded_this_run,
            "resumed_existing_document": not probe_uploaded_this_run,
            "path": (
                "Streamlit UI upload -> API -> Valkey ingestion queue -> "
                "Celery solo worker -> indexed"
            ),
        }
        assert probe_row["lifecycle_state"] == "indexed"
        assert probe_row["parser_name"] == "stdlib_text"
        # Negative case: unsupported extension through the UI.
        _upload_via_ui(
            page,
            {
                "title": f"Step3 Validation Unsupported {RUN_TAG}",
                "doc_type": "binary",
                "filename": "step3-payload.exe",
                "mime": "application/octet-stream",
                "data": b"MZ-stub-not-an-allowed-format",
            },
        )
        page.get_by_text("job_id", exact=False).first.wait_for(timeout=30000)
        page.wait_for_timeout(1500)
        quarantine = _wait_quarantined(engine, "unsupported_format")
        evidence["uploads"] = uploads
        evidence["negative_upload"] = {
            "filename": "step3-payload.exe",
            "reason_code": quarantine["reason_code"],
            "quarantine_state": quarantine["state"],
            "quarantine_id": quarantine["quarantine_id"],
        }
        page.screenshot(path=str(EVIDENCE_DIR / "app-validation-documents.png"))

        # Document detail: empty, ready and error states.
        txt_doc_id = uploads["txt"]["doc_id"]
        _goto_view(page, "Document detail")
        page.get_by_text("Document has no chunks yet.", exact=False).first.wait_for(timeout=20000)
        empty_detail_html = page.content()
        evidence["document_detail_empty_state"] = {
            "state_text": "Document has no chunks yet.",
            "visible": "Document has no chunks yet." in empty_detail_html,
        }
        detail_field = page.get_by_label("Document id", exact=True)
        detail_field.fill(txt_doc_id)
        detail_field.press("Enter")
        page.get_by_text("Versions and lifecycle").wait_for(timeout=20000)
        detail_text = page.inner_text("body")
        evidence["document_detail"] = {
            "doc_id": txt_doc_id,
            "shows_versions_and_lifecycle": "Versions and lifecycle" in detail_text,
            "shows_indexed_state": "indexed" in detail_text,
            "shows_chunks": '"chunks"' in detail_text or "chunk_" in detail_text,
            "text_excerpt": detail_text[:600],
        }
        assert "indexed" in detail_text
        # Error state: unknown document id (API 404 not_found maps to the
        # dependency_degraded state block with the error code detail).
        detail_field = page.get_by_label("Document id", exact=True)
        detail_field.fill("doc_missing_validation_id")
        detail_field.press("Enter")
        page.get_by_text("Document dependency degraded.", exact=False).first.wait_for(timeout=20000)
        error_text = page.inner_text("body")
        evidence["document_detail_error_state"] = {
            "unknown_doc_id": "doc_missing_validation_id",
            "api_status": 404,
            "api_code": "not_found",
            "state_text": "Document dependency degraded. (not_found)",
            "observed": "Document dependency degraded." in error_text and "not_found" in error_text,
        }

        # Ask & Answer: supported question with citation + out-of-scope abstention.
        _goto_view(page, "Ask & Answer")
        page.get_by_label("KB scope").wait_for(timeout=20000)
        evidence["ask_empty_state"] = {
            "note": (
                "The Ask & Answer view renders the question form without a separate "
                "empty-state block when authorised knowledge bases exist (as implemented)."
            )
        }
        page.get_by_label("KB scope").click()
        page.get_by_text(KB_LABEL, exact=True).last.click()
        page.get_by_label("Question", exact=True).fill(QUESTION)
        page.get_by_role("button", name="Ask", exact=True).click()
        page.get_by_text(EXPECTED_ANSWER_FRAGMENT, exact=False).first.wait_for(timeout=60000)
        page.get_by_text("Citations", exact=True).first.wait_for(timeout=20000)
        ask_text = page.inner_text("body")
        with engine.connect() as connection:
            answer_row = (
                connection.execute(
                    text(
                        """
                        SELECT a.answer_id, a.status, a.answer_text, a.groundedness_score,
                               a.reason_code
                        FROM answer a JOIN question q ON q.request_id = a.request_id
                        WHERE q.question_text = :q
                        ORDER BY a.created_at DESC LIMIT 1
                        """
                    ),
                    {"q": QUESTION},
                )
                .mappings()
                .first()
            )
            citation_rows = (
                connection.execute(
                    text(
                        "SELECT citation_id, doc_id, doc_version_id, chunk_id, source_id, "
                        "source_version_label, canonical_url, licence_spdx, validation_status "
                        "FROM citation WHERE answer_id = :answer ORDER BY citation_id"
                    ),
                    {"answer": answer_row["answer_id"]},
                )
                .mappings()
                .all()
            )
        citations = [dict(row) for row in citation_rows]
        assert answer_row["status"] == "answered"
        assert citations, "answered response has no citations"
        for citation in citations:
            resolved = httpx.get(
                f"{API}/api/v1/citations/{citation['citation_id']}",
                headers={"Authorization": f"Bearer {_owner_token(settings)}"},
                timeout=20.0,
            )
            assert resolved.status_code == 200, resolved.text[:200]
            resolved_body = resolved.json()["citation"]
            citation["resolved"] = True
            citation["resolved_doc_id"] = resolved_body["doc_id"]
        text_citation = next((c for c in citations if c["doc_id"] == txt_doc_id), None)
        assert text_citation is not None, citations
        expander = (
            page.locator('[data-testid="stExpander"]')
            .filter(has_text=str(text_citation["citation_id"]))
            .first
        )
        expander.locator("summary").click()
        page.get_by_text(txt_doc_id, exact=False).first.wait_for(timeout=20000)
        evidence["ask_answer"] = {
            "question": QUESTION,
            "status": answer_row["status"],
            "answer_text_excerpt": str(answer_row["answer_text"])[:240],
            "contains_expected_fragment": EXPECTED_ANSWER_FRAGMENT in ask_text,
            "groundedness_score": float(answer_row["groundedness_score"]),
            "citations": citations,
            "ui_displays_citations": "Citations" in ask_text,
            "ui_expander_shows_document": True,
            "upload_citation_doc_id": txt_doc_id,
        }
        page.screenshot(path=str(EVIDENCE_DIR / "app-validation-ask.png"))

        # Out-of-scope question: abstention with reason code.
        page.get_by_label("Question", exact=True).fill(OUT_OF_SCOPE_QUESTION)
        page.get_by_role("button", name="Ask", exact=True).click()
        page.get_by_text("Abstained:", exact=False).first.wait_for(timeout=60000)
        abstain_text = page.inner_text("body")
        evidence["ask_abstention"] = {
            "question": OUT_OF_SCOPE_QUESTION,
            "abstained_visible": "Abstained:" in abstain_text,
            "excerpt_contains_reason": "insufficient_evidence" in abstain_text
            or "out_of_scope" in abstain_text,
        }
        # No-citation abstention must not show citation expanders for this answer.
        with engine.connect() as connection:
            abstain_row = (
                connection.execute(
                    text(
                        "SELECT a.answer_id, a.status, a.reason_code FROM answer a "
                        "JOIN question q ON q.request_id = a.request_id "
                        "WHERE q.question_text = :q ORDER BY a.created_at DESC LIMIT 1"
                    ),
                    {"q": OUT_OF_SCOPE_QUESTION},
                )
                .mappings()
                .first()
            )
            abstain_citations = int(
                connection.execute(
                    text("SELECT count(*) FROM citation WHERE answer_id = :a"),
                    {"a": abstain_row["answer_id"]},
                ).scalar_one()
            )
        evidence["ask_abstention"].update(
            {
                "status": abstain_row["status"],
                "reason_code": abstain_row["reason_code"],
                "citations": abstain_citations,
            }
        )
        assert abstain_row["status"] == "abstained"
        assert abstain_citations == 0

        # Sources view: five registry entries preserved.
        _goto_view(page, "Sources")
        page.get_by_text(
            "Source status, sync and approval-bound change state are visible."
        ).first.wait_for(timeout=20000)
        page.wait_for_timeout(1000)
        source_html = page.content()
        source_text = page.inner_text("body")
        evidence["sources_view"] = {
            "postgresql_visible": "PostgreSQL" in source_html,
            "prometheus_visible": "Prometheus" in source_html,
            "opentelemetry_visible": "OpenTelemetry" in source_html,
            "fastapi_visible": "FastAPI" in source_html,
            "docker_visible": "Docker" in source_html,
            "indexed_status_visible": "indexed" in source_text or "indexed" in source_html,
            "pending_verification_visible": "pending_verification" in source_html,
        }
        sources_api = httpx.get(
            f"{API}/api/v1/sources",
            headers={"Authorization": f"Bearer {_owner_token(settings)}"},
            timeout=20.0,
        ).json()
        evidence["sources_api_crosscheck"] = [
            {
                "name": item.get("name"),
                "status": item.get("status"),
                "enabled": item.get("enabled"),
                "licence_spdx": item.get("licence_spdx"),
            }
            for item in sources_api.get("items", [])
        ]
        page.screenshot(path=str(EVIDENCE_DIR / "app-validation-sources.png"))

        # Evaluations view: open the latest Step 3 evaluation run.
        eval_run_id = _latest_eval_run_id(settings)
        if eval_run_id:
            _goto_view(page, "Evaluations")
            page.get_by_label("Evaluation run id", exact=True).fill(eval_run_id)
            page.get_by_role("button", name="Open evaluation", exact=True).click()
            page.get_by_text(
                "Evaluation reports are generated by the isolated rag_eval service.",
                exact=False,
            ).first.wait_for(timeout=30000)
            eval_text = page.inner_text("body")
            evidence["evaluations_view"] = {
                "eval_run_id": eval_run_id,
                "opened": True,
                "shows_gate_result": "gate_result" in eval_text,
                "shows_scores": "outcome_accuracy" in eval_text,
                "text_excerpt": eval_text[:500],
            }
        else:
            evidence["evaluations_view"] = {"opened": False, "reason": "no_eval_run_id_found"}

        browser.close()

    (EVIDENCE_DIR / "app-validation.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n"
    )
    print(json.dumps({"evidence": str(EVIDENCE_DIR / "app-validation.json")}, indent=2))


def _owner_token(settings: Settings) -> str:
    from cryptography.hazmat.primitives import serialization

    assert settings.oidc_public_key_file is not None
    key = serialization.load_pem_private_key(
        Path(settings.oidc_public_key_file).with_name("oidc_private.pem").read_bytes(),
        password=None,
    )
    issuer = DevOidcIssuer(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        private_key=key,
        kid=settings.oidc_key_id,
    )
    return issuer.issue_access_token(
        actor_id=ACTOR,
        tenant_id=TENANT,
        session_id="iter006-step3-app-validation",
        ttl_seconds=3600,
    )


def _latest_eval_run_id(settings: Settings) -> str | None:
    engine = create_engine(settings.database_url)
    eval_engine = create_engine(engine.url.set(database="rag_eval"))
    with eval_engine.connect() as connection:
        value = connection.execute(
            text(
                "SELECT eval_run_id FROM evaluation.evaluation_run ORDER BY started_at DESC LIMIT 1"
            )
        ).scalar_one_or_none()
    return str(value) if value else None


if __name__ == "__main__":
    main()
