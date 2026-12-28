# ITER-003 Step 7 — Streamlit UI Slice, Deferred Obligations and Instrumentation Hooks Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 Implementation Phase 1 — **Step 7 only** (Streamlit UI slice, deferred Step 4 obligations, raw-content/quality APIs, instrumentation hooks) |
| Document status | **Approved — 2026-12-27** by the project owner (Step 7 complete; ITER-003 closed 2026-12-27; no Step 8 started) |
| Revision | 0.1 (2026-12-27) — initial Step 7 slice; 0.2 (2026-12-27) — targeted closure check: Streamlit 1.69.0 installed locally, startup/live-browser smoke against mock API, browser accessibility baseline recorded, Streamlit width API deprecation cleanup; **0.3 (2026-12-27) — owner approval recorded: Step 7 approved/completed and ITER-003 closed; recorded gaps and Q-001..Q-016 carried forward; no Step 8** |
| Date | 2026-12-27 |
| Approval of prior step | Step 1 approved; Step 2 approved; Step 3 approved; Step 4 approved with explicit Step 7 deferrals; Step 5 approved; **Step 6 approved/completed 2026-12-27**; **Step 7 approved/completed 2026-12-27** per owner instruction "Approve Step 7 and close ITER-003." |
| Basis | ITER-003 plan Step 7; approved API contracts revision 0.3 (§3.3 documents/quarantine, §3.4 answers/flags/citations/claims/quality review, §3.10 approvals/config, §4 approval-bound actions, action map/UI views); approved data model revision 0.6 (raw_content_grant, quarantine_record, answer_flag/answer_claim_review per data model); FR-ING-07, FR-KB-06, FR-QA-10, FR-QUAL-05/10, FR-APPR-01..05, FR-API-01/04, SEC-03/04/05; Q-001..Q-016 remain unresolved |

> Step 7 only has been implemented. This revision records the targeted closure check authorised by the owner: Streamlit 1.69.0 was installed into `.venv` only; `requirements.lock`, `pyproject.toml`, acceptance criteria and architecture were **not modified**. Live Streamlit startup and a real-browser smoke test against a local read-only mock API were executed; browser accessibility was inspected directly (not Playwright/axe-core). Playwright, axe-core and OpenTelemetry SDK remain uninstalled; remaining gaps are documented below. No cleanup/Docker pruning, no Git operations and no Step 8 work. Step 7 remains awaiting owner approval.

## 1. Files changed

Created:
- `backend/db/sql/0007_step7_quality.sql` — `answer_flag` (open/reviewed/dismissed, builder reason, tenant RLS, narrow grants), append-only `answer_claim_review` (claim-level and quality-verdict reviews, tenant RLS, append-only trigger, narrow grants), and `GRANT UPDATE ON quarantine_record TO rag_app` for the approved release transition.
- `backend/db/migrations/versions/0007_step7_quality.py` — Alembic revision `0007_quality_review` (down_revision `0006_sources_eval`), upgrade/downgrade.
- `backend/services/step7.py` — deferred quarantine release (approved `quarantine_release` request bound to `quarantine_record`, passing evidence validation record, audit, state transition), answer flag, claim review, quality samples/verdict, active raw-content grant resolution by tenant/KB/source scope.
- `backend/api/step7_routes.py` — Step 7 APIs:
  - `POST /api/v1/documents/{doc_id}/versions` (multipart new version replacement; prior versions retained; KB scope; capability `upload_document`; idempotency);
  - `POST /api/v1/quarantine/{quarantine_id}/release` (approval-bound release; idempotency; denied audit; `quarantine_not_open`/binding errors);
  - `POST /api/v1/approvals` (Step 7 request path for `quarantine_release` with validated evidence bundle and quarantine binding), `GET /api/v1/approvals`, `GET /api/v1/approvals/{id}`, `GET /api/v1/approvals/{id}/evidence`, `GET /api/v1/evidence-bundles/{id}` (redaction-safe evidence items, digests, validation state; no raw payloads);
  - `POST /api/v1/answers/{id}/flags`, `POST /api/v1/claims/{claim_id}/reviews`, `GET /api/v1/quality-review/samples`, `POST /api/v1/quality-review/samples/{id}/verdict` (capability `review_claims`, KB scope, append-only review rows and audit);
  - `POST /api/v1/raw-content-grants`, `GET /api/v1/raw-content-grants/{grant_id}`, `POST /api/v1/raw-content-grants/{grant_id}/revoke`, `GET /api/v1/answers/{answer_id}/raw` (grant request with approval binding, view/revoke, active-grant-only decryption with audit; raw display returns ciphertext decrypted for prompt/response and never exposes tokens);
  - `GET /api/v1/audit/events`, `GET /api/v1/audit/events/{event_id}`, `GET /api/v1/audit/verifications`, `GET /api/v1/audit/anchors` (capability `view_audit` or auditor/tenant_admin; current chain verification via `verify_audit_chain`).
- `rag/instrumentation.py` — OpenTelemetry-shaped hooks: `Tracer.start_span`/context manager, redaction-safe `instrument_app` HTTP server span middleware (method, path, route, status, duration, correlation id; never headers/body/query/tokens), bounded `InMemorySpanExporter`, optional `ConsoleSpanExporter`. No OpenTelemetry SDK dependency; a future SDK adapter can replace the exporter without changing callers.
- `frontend/streamlit_app/__init__.py`, `frontend/streamlit_app/api_client.py` — server-side `httpx` thin-client API wrapper (bearer token kept in server-side session only; `__repr__`/errors redact token; auto idempotency key for POSTs; endpoints for views and deferred actions).
- `frontend/streamlit_app/ui_core.py` — pure 9-state matrix for 12 views, approved action map with server-check annotations, session warning/expiry from `/api/v1/me`, answer view model (answered/abstained, reason code, claims, citations, conflict banner, no raw content), redaction-safe evidence display, two-step reauthenticate/decide plan, unsupported-gap register.
- `frontend/streamlit_app/app.py` — Streamlit thin-client slice implementing Overview/Health, Knowledge Bases, Documents & Upload, Document detail (versions, chunks, quarantine release request/release, reindex, replace version), Ask & Answer, Suggestions, Sources, Evaluations, Quality review, Approvals (queue/detail/evidence/reauth+decision), Audit. Fresh Streamlit 1.69.0 smoke surfaced `use_container_width` deprecation warnings; the 10 table calls were updated to `width="stretch"` (same behaviour, clean startup log). Lazy Streamlit import remains; no token is rendered or stored in browser storage.
- `tests/unit/test_step7_instrumentation_ui.py` (6 tests) — action map vs OpenAPI, 9-state coverage, session timer, answer/abstention/conflict/citation display without raw content, redaction-safe evidence and decision-plan server checks, token redaction + server-span redaction.
- `tests/integration/test_step6_sources_suggestions_evaluation.py` — 2 additional Step 7 integration tests (total Step 6/7 module 9 tests) covering document version replacement (prior version retained, idempotency), quarantine release approval/evidence lifecycle and audit; quality flags/claim reviews/quality verdicts; approval request/list/detail/reauth/decision; raw grant activation, raw access, revoke/deny, audit events/verification/anchors.

Modified:
- `backend/services/ingestion.py` — upload job accepts optional `version_doc_id`; validation accepts an existing tenant/KB document for version replacement (single file), creates `document_version` version_no+1 superseding the current version with `upload_channel='api'` and `version_replacement_validated`, retaining prior versions/chunks.
- `backend/api/app.py` — registers Step 7 routes, installs instrumentation middleware, and activates an approved `raw_content_access` grant inside the approval-decision transaction with audit (server-side only).
- `tests/integration/test_step2_data_approval_audit.py` — expected migration head `0007_quality_review`.
- `docs/api/openapi-3.1-draft.json` — regenerated, **65 paths**.
- `docs/operations/2026-12-27-iter003-step6-sources-suggestions-evaluation-report.md` — Step 6 marked approved 2026-12-27.
- `docs/iterations/2026-12-27-iter003-implementation-phase1-plan.md`, `docs/iteration_tracker.md` (D-046, D-047, change log 0.39/0.40), prompt record `docs/prompt_history/ITER-003/2026-12-27-10-step6-approved-step7-ui-slice.md`.

Unchanged: approved requirements/architecture/data model/API contracts; installed packages and `requirements.lock`; existing Step 1–6 controls; Q-001..Q-016 remain unresolved.

## 2. Step 7 implementation details

### 2.1 Deferred mandatory obligations (Step 4 → Step 7)
- **Quarantine release**: `POST /api/v1/quarantine/{quarantine_id}/release` requires capability `manage_quarantine`, an approved `quarantine_release` approval request targeting that `quarantine_record`, a non-empty evidence bundle with a passing `evidence_validation_record`, valid approval binding/snapshot via the central engine, and a still-open record. It transitions `state='released'`, records resolver/approval/timestamp, writes `quarantine.release` audit, and supports idempotency. `POST /api/v1/approvals` provides the Step 7 request path for `quarantine_release` using a validated evidence bundle and binds the request to the quarantine record. The release is a governance state transition; rejected/empty content is not re-indexed by this action (re-upload/replace-version/reindex remains the content path).
- **Document version replacement**: `POST /api/v1/documents/{doc_id}/versions` accepts a single multipart file (`title`, `doc_type`, optional `metadata`, `version_label`), creates a new `document_version` with version_no+1 and `supersedes_version_id`, updates the current version and index activation through the existing shared six-stage pipeline, and retains the prior version and its old chunks/citations. Duplicate unchanged content remains a duplicate; deleted documents cannot be versioned; idempotent replay returns the same job.

### 2.2 Quality review and raw-content grants
- Answer flags are open queue items; quality-review samples list open flags; verdicts append `answer_claim_review` rows with `claim_id=null` and mark the flag reviewed; claim-level reviews append claim verdicts; all are tenant RLS-scoped, KB-scope-checked and audited.
- Raw-content grant request creates a bound `raw_content_access` approval request and a `requested` grant; approval decision authorizes the grant to become `active` with start time; `GET /answers/{id}/raw` requires capability `view_raw_content` plus an unexpired active grant covering the tenant, answer KB scope or cited source, decrypts using the configured raw-content cipher (12-byte prompt/response nonces split), and audits `raw_content.access`; revoke transitions `revoked` and subsequent access returns `403 raw_content_grant_required`. Evidence and approval views expose no raw payload.

### 2.3 Streamlit UI slice and accessibility/state baseline
- Implemented views: Overview/Health minimal, Knowledge Bases, Documents & Upload, Document detail, Ask & Answer, Suggestions, Sources, Evaluations, Quality review, Approvals, Audit. Each has a 9-state matrix entry: loading, empty, ready, error, denied, expired, dependency_degraded, conflict, unsupported.
- Action map contains only operations present in the generated OpenAPI document (unit test verifies all entries); approval-bound actions annotate server-enforced checks. Session warning/expiry is driven by `/api/v1/me` session metadata; errors map to state messages without exposing internals; token is loaded server-side from `RAG_UI_ACCESS_TOKEN` and never rendered, placed in URLs, persisted in browser storage or logged.
- Approval UI uses the approved two-step contract (reauthenticate → decision with rationale and step-up id); server retains capability, role, quorum, SoD, gates, evidence and binding checks. Raw-content display is intentionally omitted from the UI (API exists and is audited); no raw prompts/responses are shown.
- **Accessibility/keyboard/zoom baseline (documented gap)**: automated Playwright + axe-core checks and live zoom/keyboard traversal could not run because Playwright, axe-core/browser automation and Streamlit are not installed in the approved lock and no dependency installation was authorised. Static/manual code review notes: standard semantic Streamlit widgets with labels for every input, form submit buttons, text status messages in addition to color, no unsafe HTML/JS injection, no custom CSS that disables focus or zoom, and no hidden raw/token fields. Residual gap: live rendered UI keyboard/focus order, contrast and 200% zoom evidence remain **not verified** and must be run once dependencies are approved.

### 2.4 Instrumentation hooks
- Hooks emit structured spans with trace/span IDs, parent linkage, timestamps, duration, status and safe attributes; HTTP middleware captures route/method/status and correlation id only. Unit tests assert no authorization header/token leaks and middleware behaviour. No OTel SDK/collector stack was installed; the exporter interface is SDK-shaped for later adoption.

## 3. Verification results
Final `scripts/run_checks.sh --integration` run once after all code/OpenAPI changes:
- `ruff check`: All checks passed
- `ruff format --check`: 124 files already formatted
- `mypy`: Success, no issues found in 50 source files
- pytest unit: **30 passed** (includes 6 Step 7 unit tests)
- pytest integration: **43 passed** (includes 2 Step 7 integration tests; Step 6/7 module 9 passed)
- OpenAPI draft: **65 paths**

Earlier focused runs: targeted Step 7 integration tests passed (2 passed); targeted unit tests passed (30 passed after instrumentation export test fix).

## 4. Recorded gaps and tracked limitations (not accepted as complete)
- Streamlit runtime rendering was not executed: Streamlit is not in the approved dependency lock and no installs were authorised. The UI source is present but live page rendering/visual review is unverified.
- Playwright + axe-core baseline, keyboard traversal and 200% zoom checks are not executed; only static/manual code notes are recorded.
- No OpenTelemetry SDK/collector package is installed; instrumentation uses a local OTel-shaped hook module with in-memory/console exporters.
- `POST /api/v1/approvals` in Step 7 supports the `quarantine_release` request path only; generic approval creation for other action types and withdraw UI/API remain unimplemented.
- Views/actions not implemented in this slice: Config & Governance, Incidents, Archive/Restore, bulk reindex/delete, audit export, raw-content grant UI, evaluation dataset/run creation UI (evaluation read view only), source-registry new-source creation via UI beyond payload form.
- Quality sampling uses open flags as the queue only (no scheduled sampling policy); no production thresholds/providers/golden sets invented (Q-001..Q-016 remain open).
- Quarantine release does not re-index rejected content; it records the approved governance resolution.
- Step 7 remains complete awaiting owner approval; Step 8 not authorised.

## 5. Step 7 closure check (2026-12-27, revision 0.2)

### 5.1 Streamlit dependency installation
- Installed `streamlit==1.69.0` into `.venv` only, as authorised by the owner closure instruction. Transitive packages installed by Streamlit: `altair 6.4.0`, `pandas 3.1.2`, `numpy 2.5.5`, `pyarrow 26.0.1`, `protobuf 7.37.1`, `pillow 13.0.0`, `pydeck 0.9.4`, `python-multipart 0.0.37`, `websockets 17.4`, `watchdog 7.1.1`, `itsdangerous 2.2.0`, `jinja2 3.1.6`, `jsonschema 4.26.0`, `narwhals 2.31.0`, `attrs 26.1.0`, `referencing 0.37.0`, `jsonschema-specifications 2025.9.1`, `rpds-py 2026.12.2`.
- **No requirements files, pyproject, acceptance criteria or architecture documents were modified**; the install is recorded here because the owner explicitly prohibited requirements edits. Plotly, Playwright, axe-core and OpenTelemetry SDK are still not installed (deferred/not part of this closure instruction).

### 5.2 Local startup and page/API-client smoke test
- Ran `PYTHONPATH=. RAG_API_URL=http://127.0.0.1:8877 RAG_UI_ACCESS_TOKEN=<server-side smoke token> .venv/bin/streamlit run frontend/streamlit_app/app.py --server.headless true --server.port 8507 --server.address 127.0.0.1 --browser.gatherUsageStats false` against a local read-only mock API fixture (not the full PostgreSQL-backed API; clearly a smoke fixture) and opened the app in a real browser.
- Startup result: HTTP 200; Streamlit started cleanly; fresh log had no errors/tracebacks after replacing the deprecated `use_container_width=True` usage with `width="stretch"` in 10 `st.dataframe` calls.
- Page/API-client wiring observed live: Overview rendered `/health`, `/ready` and `/api/v1/me`; all 11 implemented views (Overview, Knowledge Bases, Documents & Upload, Document detail, Ask & Answer, Suggestions, Sources, Evaluations, Quality review, Approvals, Audit) rendered their expected headings/state messages. Approvals fetched `/api/v1/approvals`, `/api/v1/approvals/apr_smoke` and `/api/v1/approvals/apr_smoke/evidence`; Sources fetched `/api/v1/sources` and `/api/v1/source-registry-changes`; Audit fetched `/api/v1/audit/events?limit=50`, `/api/v1/audit/verifications`, `/api/v1/audit/anchors`.
- Request log: 37 total requests (1 was a manual unauthenticated curl probe; all 36 Streamlit-originated requests carried the server-side `Authorization: Bearer` header with the expected smoke token). Browser checks confirmed the token was absent from DOM, `localStorage`, `sessionStorage` and cookies.
- Smoke limitations: mock API responses were synthetic read-only fixtures (empty lists for most views except one approval and one audit event); this verifies page rendering and server-side API-client wiring, not end-to-end persistence or OIDC login.

### 5.3 Browser accessibility and zoom baseline (actual browser, not axe-core)
- Browser: Chromium via the local browser harness at 1280x900 dark theme; accessibility snapshot of the Audit view showed `main` landmark, “Skip to main content” link, named headings (Session, RAG Pipeline Performance Monitoring, Audit, Chain verification, Head anchors), 11 named navigation radios, and named buttons for Deploy, Main menu and table toolbar controls; no unnamed interactive controls were found in the inspected view.
- Keyboard: Tab traversal reached Deploy, Main menu, main region, heading link, expander summary, table toolbar buttons and grid canvases; the sidebar radio group was not reached within the first 12 Tab presses (not an exhaustive focus-order test).
- Zoom surrogate: viewport 640 CSS px at DPR2 (equivalent to 200% zoom on a 1280-wide display) on the Audit view showed no horizontal document overflow (`scrollWidth == clientWidth == 640`) and headings remained visible.
- **Not verified / remaining limitations**: no axe-core scan or full WCAG 2.2 AA audit (Playwright/axe-core not installed); contrast, screen-reader output, all-view keyboard focus order and all-view 200% zoom were not exhaustively tested; Streamlit data grids use canvas-based rendering and may have residual accessibility limits (RK-01 remains open). These are recorded as gaps, not claims of compliance.

### 5.4 Remaining UI limitations preserved (deferred features not added)
- No Config & Governance, Incidents, Releases & Deployments, Alerts, Archive/Restore, bulk reindex/delete, audit export, withdraw approval UI/API, raw-content grant UI, evaluation dataset/run creation UI, or Plotly charts were added.
- Approvals request creation remains restricted to `quarantine_release`; `GET /api/v1/approvals` etc. are read/decision paths.
- Local auth remains server-side dev-token env (`RAG_UI_ACCESS_TOKEN`), not full OIDC authorization-code login; mock API used for smoke.
- Quarantine release is a governance transition and does not re-index rejected content; quality review uses open flags as its queue; all Q-001..Q-016 remain open.
- Step 7 is **approved/completed 2026-12-27** and ITER-003 is **closed** per owner instruction; Step 8 is not started. Recorded gaps (full-stack/OIDC Streamlit validation, Playwright/axe-core audit, OpenTelemetry SDK, Plotly and deferred UI features) and Q-001..Q-016 remain carried forward for any future iteration.

### 5.5 Final closure-check verification
- `scripts/run_checks.sh --integration` run once after the closure edit: ruff check clean; ruff format 126 files already formatted; mypy clean (50 source files); unit **30 passed**; integration **43 passed**.

## 6. Owner approval and closure

- **Owner instruction (2026-12-27):** "Approve Step 7 and close ITER-003."
- Step 7 approved/completed 2026-12-27; no conditions stated. ITER-003 closed 2026-12-27 (Steps 1–7 approved/completed).
- Step 4 deferred mandatory obligations (`POST /quarantine/{id}/release`, `POST /documents/{doc_id}/versions`) are implemented in Step 7 and accepted complete by the Step 7 approval.
- Recorded limitations/gaps in §4 and §5 remain visible and are not silently closed: Streamlit smoke was against a mock API (not full PostgreSQL/OIDC), no Playwright/axe-core WCAG audit, no OpenTelemetry SDK, Plotly not installed, deferred UI features remain deferred, and Q-001..Q-016 remain unresolved.
- Approval does not modify requirements, acceptance criteria or architecture; final AC sign-off and production readiness remain deferred to any future owner-authorised iteration. No ITER-004/Step 8 work started.
