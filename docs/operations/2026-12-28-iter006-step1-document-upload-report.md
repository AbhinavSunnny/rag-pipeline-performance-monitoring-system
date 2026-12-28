# ITER-006 Step 1 — User Document Upload End-to-End Verification Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-006 — Data-Source Completion, **Step 1 — User Document Upload** |
| Status | **Approved 2026-12-28 by owner (D-083) — oversized-upload verification recorded as outstanding (not closed)**. Step 2 is at its pre-execution gate only; Step 2 execution and Step 3 are not authorised. |
| Authority | Plan revision 0.2 approved 2026-12-28; Step 1 authorised only (tracker D-081). |
| Environment | Local macOS; project `.venv` Python 3.12; PostgreSQL 17/pgvector (`pgvector/pgvector:pg17` container via testcontainers, Docker 29.10.2); real FastAPI API under uvicorn; local OIDC test IdP (`DevOidcIssuer`); real Streamlit process (`streamlit 1.69.0`); headless Chromium via Playwright (`playwright 1.66.1`, installed venv-only previously); real PostgreSQL-backed object store on a temporary path. |
| Evidence test | `tests/e2e/test_step1_document_upload.py::test_step1_streamlit_document_upload_end_to_end` (new; `pytest.mark.integration`). |
| Final full check | `bash scripts/run_checks.sh --integration` executed once after final code changes: ruff check passed; ruff format check 205 files formatted; mypy success in 69 source files; pytest unit **77 passed**; pytest integration **61 passed**; `RUN_CHECKS_EXIT=0`. |
| Not done | No ITER-006 Step 2/3 work, no production deployment, no dependency installs, no `requirements.lock` change (104 pinned), no migration/OpenAPI/schema change, no security-control relaxation, no answers to Q-001..Q-016. |

## 1. Scope executed

End-to-end Streamlit document upload, ingestion, validation, quarantine, version history, retrieval and citation verification against the real stack (no read-only mock API on the evidenced path):

- Authenticated OIDC login through the local test IdP; session established as `actor_smoke` / `tenant_smoke` / role `kb_admin`.
- Documents & Upload view: empty state observed before any upload; then authenticated UI uploads using a real file input for every supported parser format plus the negative matrix, followed by document detail, version replacement, re-index and Ask & Answer citation checks.
- Test-only configuration (explicit, labelled): `ingestion_eager=True` so the API processes uploaded items synchronously without Celery; explicit test `RetrievalConfig` (`cfg_retrieval_iter006`) thresholds snapshot (same fixture values used by ITER-003 Step 5 tests, **not** owner-approved Q-010 thresholds); `DeterministicTestProvider` (not a real LLM; Q-005/Q-011 remain unresolved); 16-dim test embeddings as currently implemented for the deterministic test provider.
- Security controls preserved: capability checks, tenant RLS, KB-scope checks, idempotency, audit paths and OIDC cookie-session handling unchanged; no control was loosened for the test.

## 2. Actual evidence (from the passing run)

### 2.1 Positive upload matrix (all through the real Streamlit UI)

| Upload title | File / type | Parser name asserted | Result |
|---|---|---|---|
| Step1 Backup Policy | `step1-policy.txt` (text/plain) | `stdlib_text` | job indexed; document lifecycle `indexed`; index_version `active`; extraction `extracted`; chunks ≥ 1 |
| Step1 Markdown Runbook | `step1-runbook.md` | `markdown_it` | indexed / active / extracted / chunks ≥ 1 |
| Step1 HTML Guide | `step1-guide.html` | `trafilatura_lxml` | indexed / active / extracted / chunks ≥ 1 |
| Step1 CSV Inventory | `step1-inventory.csv` | `stdlib_csv` | indexed / active / extracted / chunks ≥ 1 |
| Step1 JSON Config | `step1-config.json` | `stdlib_json` | indexed / active / extracted / chunks ≥ 1 |
| Step1 DOCX Report | `step1-report.docx` | `python_docx` | indexed / active / extracted / chunks ≥ 1 |
| Step1 PDF Report | `step1-report.pdf` | `pypdf` | indexed / active / extracted / chunks ≥ 1 |

### 2.2 Negative matrix and quarantine (through the real UI)

| Upload title | File | job_item state / error_code | Quarantine record | Document state |
|---|---|---|---|---|
| Step1 Corrupt PDF | `corrupt.pdf` (`%PDF-1.4 truncated`) | `quarantined` / `corrupt_document` | `open`, `reason_code=corrupt_document` | document exists, lifecycle `quarantined`, extraction `failed` |
| Step1 Corrupt DOCX | `corrupt.docx` | `quarantined` / `corrupt_document` | `open`, `corrupt_document` | document exists, lifecycle `quarantined`, extraction `failed` |
| Step1 Corrupt JSON | `corrupt.json` (`{not-json`) | `quarantined` / `corrupt_document` | `open`, `corrupt_document` | document exists, lifecycle `quarantined`, extraction `failed` |
| Step1 Empty File | `empty.txt` (0 bytes) | `quarantined` / `empty_file` | `open`, `empty_file` | no document/version created |
| Step1 Unsupported | `payload.exe` | `quarantined` / `unsupported_format` | `open`, `unsupported_format` | no document/version created |

Document detail UI for the quarantined PDF rendered the document JSON with `"lifecycle_state":"quarantined"` and lifecycle event `reason_code=corrupt_document`, plus the Quarantine section (after the UI fix in §3).

### 2.3 Duplicate upload (through the real UI)

Uploading identical `TXT_V1` bytes with a new title (`Step1 Duplicate Policy`): job_item state `duplicate`, error_code `duplicate_document`, resolved to the existing document/version (original backup policy v1); total `document` and `chunk` counts unchanged; duplicate title absent from the knowledge-base document list; no new chunks.

### 2.4 Version history, re-index and citations (through the real UI + real API)

- **Invalid version submission (error state):** submitting the new-version form with empty title produced the real-stack error state text "Document detail request failed." (API 422 `validation_error`), and no new document_version was created (still 1 version).
- **Valid version replacement:** uploading `step1-policy-v2.txt` (45-day retention text) through "Upload new version" produced version_no 2; v1 retained with its original chunk count and its index_version state `superseded`; v2 index_version `active`; `document.current_version_id` = v2; parser `stdlib_text`.
- **Old citation resolution after re-index:** the v1 citation recorded before the replacement remained resolvable through the real API `GET /api/v1/citations/{citation_id}` with a bearer token; returned `doc_version_id` = v1.
- **Ask & Answer v1:** question "What is the retention period for backups?" was answered with text containing "30 days"; persisted citation `validation_status=valid` with `doc_id` = backup document and `doc_version_id` = v1; UI displayed the answer text and the citation expander content (document, version, char range, source, snippet) after the fix in §3.
- **Ask & Answer v2:** after version replacement the same question was answered with text containing "45 days"; persisted citation `validation_status=valid` with `doc_version_id` = v2; UI displayed the v2 citation.
- **KB document list via real API:** returned all 7 positive uploads as `indexed`, the 3 corrupt uploads as `quarantined`; duplicate/empty/unsupported uploads were absent.

### 2.5 Security, session and negative API checks

- Browser local/session storage, DOM HTML and URL contained none of the provider access token, provider refresh token or ID token; neither `rag_session` nor `rag_oidc_login` appeared in browser cookies; `rag_session` absent from storage; browser storage secret check repeated after uploads and after the v1 Ask flow.
- Direct API mutations against the real API: unauthenticated upload → HTTP 401; actor with KB access grant but no `upload_document` capability → HTTP 403 with code `insufficient_capability`; no job item was created by either rejected request.
- No security control was modified; capability, KB-scope, tenant RLS and audit behaviour exercised through the existing routes.

## 3. Defects exposed and fixed during Step 1

Both fixes are in `frontend/streamlit_app/app.py`; no API/DB/schema/OpenAPI contract changed.

1. **Document detail failed for quarantined/blocked documents.** `_render_document_detail` called `GET /api/v1/documents/{id}/chunks` unconditionally; quarantined documents have no `current_version_id`, so the chunks endpoint returned 404 and the whole view showed a dependency-degraded error instead of the document/quarantine context. Fix: only request chunks when `doc.get("current_version_id")` is present; otherwise render an empty chunks placeholder and keep the document versions/lifecycle and Quarantine section visible.
2. **Ask & Answer mis-rendered real answers as abstentions.** `GET /api/v1/answers/{id}` returns the wire shape `{"answer": {...}, "claims": [...], "citations": [...]}` and `GET /api/v1/answers/{id}/claims` returns `{"claims": [...]}`; the UI passed the nested payload directly to `display_answer` and read `.get("items")` from the claims response, producing "Abstained: None (None)" and dropping claims. Fix: unwrap the nested `answer` payload, merge top-level `citations` when absent on the answer, and read claims from `claims` (falling back to `items` for compatibility).

## 4. UI state coverage in this pass

| State | Evidence in this pass |
|---|---|
| empty | Documents & Upload empty-state text shown before any upload (real UI) |
| ready | Documents & Upload ready-state text after uploads (real UI); Document detail ready state (real UI) |
| error | Document detail error state on rejected new-version submission (real UI; real API 422) |
| denied | Direct API upload denied 403 `insufficient_capability` (real API). UI-level denied state and the remaining states are baseline-covered by existing ITER-003 Step 7 / ITER-005 Step 2 UI-state and accessibility tests; not re-driven against the real stack in this pass |
| quarantine view | Document detail JSON + Quarantine section for a quarantined document (real UI; after fix 1) |
| loading / expired / dependency_degraded / conflict / unsupported | Existing UI-state/accessibility baseline tests (mock API) remain the recorded coverage; not re-executed against the real stack in this pass |

## 5. Limitations and outstanding items (explicit)

- Local OIDC test IdP only; external/corporate OIDC provider verification remains outstanding from ITER-005.
- Local single-node full stack via testcontainers; not staging/production deployment validation; staging TLS/SOPS and hosted CI remain outstanding from ITER-005.
- Retrieval thresholds used are explicit test-fixture values, not owner-approved Q-010 thresholds; the answering provider is the deterministic test provider, so this pass does not claim provider-bound or golden-set quality (Q-005/Q-007/Q-010/Q-011 remain unresolved; Step 3).
- Oversize-file quarantine (`file_too_large`) was not exercised end-to-end because no KB file-size quota is configured in the default API service settings (`QuotaLimits.max_file_bytes=None`); no quota value was invented. The path remains covered by existing unit/integration tests; recorded as a Step 1 gap only for the real-UI quota path.
- Document deletion via the browser UI was not exercised: Document detail exposes no delete control; the document-deletion API/governance path is recorded in the ITER-005 Step 1 report.
- Streamlit truncates long uploaded filenames in the UI; the test waits on a filename prefix. Query parameters for the UI file display are not modified.
- All state/secrets checks are executed in the local headless Chromium session; no hosted CI execution, no new dependency installation, and no `requirements.lock` update were performed.
- Disk: 228Gi total, 184Gi used, 17Gi available (92% used) at the end of this pass.

## 6. AC evidence candidates (not acceptance claims)

Evidence produced by this pass is available for later ITER-006 Step 3 evidence updates: AC-57 upload/validation/quarantine/version-history/re-index/retrieval subset; AC-01 representative workflow subset; AC-07/AC-08/AC-10/AC-11/AC-12 invalid/duplicate/recovery evidence subset via the real UI path; AC-03/AC-17 traceability/citation display subset; AC-16/AC-46..AC-53 and AC-02 remain dependent on owner-approved dataset/golden-set/provider decisions in Step 3. No AC is marked accepted by this step.

## 7. Next gate

Step 1 was **approved 2026-12-28 (D-083)** with oversized-upload verification recorded as outstanding (not closed; tracked in the tracker's ITER-006 outstanding items). Step 2 is open at its **pre-execution gate only** (`docs/operations/2026-12-28-iter006-step2-pre-execution-gate.md`), awaiting owner decisions on Q-012/Q-013, the HTTPS egress allow-list and dependency approval. No external fetch, installation, registry/snapshot creation or source ingestion has occurred; Step 2 execution and Step 3 remain not authorised.
