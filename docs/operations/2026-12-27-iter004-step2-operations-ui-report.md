# ITER-004 Step 2 — Operations API, Console Views and UI Closure Report

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Implementation Phase 2 — **Step 2 only** (RP-OPS operations API/console, deferred UI closure, accessibility baseline) |
| Document status | **Approved — 2026-12-27** by the project owner (Step 2 complete; Step 3 implemented — awaiting owner approval) |
| Revision | 0.1 (2026-12-27) |
| Date | 2026-12-27 |
| Approval of prior step | **Step 1 approved 2026-12-27** per owner instruction "Approve Step 1 and begin Step 2 only."; Step 1 report revision 0.1 approved |
| Basis | ITER-004 plan Step 2; approved API contracts revision 0.3 §3.2 (operations/health/telemetry), §3.8 artifacts, §3.10 approvals withdraw, §3.12 audit export, UIV-01..UIV-11; FR-API-01/03/04/05, FR-HEALTH-01..04, FR-OBS-04, FR-VER-01..04, FR-APPR-05, SEC-03/05; Q-001..Q-016 remain unresolved |

> Step 2 only has been implemented. Steps 3–7 (alerting, incidents/evidence, version/release/rollback, CI/CD/load/failure/production reference, conditional provider/golden-set final verification) were not started. No production deployment, Git operations, cleanup or unrelated changes.

## 1. Files changed

Created:
- `backend/api/step2_routes.py` — Step 2 APIs:
  - `GET /api/v1/health/details` (`view_operations`) — live dependency health registry (database probe, telemetry exporter state) + telemetry health summary, explicit overall state;
  - `GET /api/v1/operations/overview` (`view_operations`, optional `environment` validation) — tenant-scoped counts (KB/documents/sources/suggestions/quarantine/jobs), explicit `partial: true`, `degraded`, SLO unconfigured state, telemetry gaps/health, explicit `not_implemented` sections for alerts/incidents/releases (no fake zeros);
  - `GET /api/v1/metrics/query` (`query_telemetry` or auditor role) — tenant-filtered local runtime metrics by name/label; `data_state: available|no_data` and explicit local-runtime source note;
  - `GET /api/v1/telemetry/gaps` (`query_telemetry`) — all expected signals with explicit healthy/stale/degraded/no_data state;
  - `GET /api/v1/slo/status` (`view_operations`) — `not_configured`, reason Q-003 unresolved, no invented SLO/burn values;
  - `GET /api/v1/artifacts`, `GET /api/v1/artifacts/{artifact_id}`, `GET /api/v1/artifact-diffs` — tenant-scoped artifact registry read, detail and attribute/metadata diff with honest impact-summary limitation note;
  - `POST /api/v1/approvals/{approval_id}/withdraw` — requester-only withdrawal of pending requests, idempotent already-withdrawn return, audit `approval.withdrawn`, denied-audit for failures;
  - `GET /api/v1/audit/export` (`export.evidence`) — redacted JSON audit export with chain verification (`verify_audit_chain`), export event audit (`audit.export`), explicit `redacted: true` / `raw_content_included: false`.
- `docs/operations/2026-12-27-iter004-step2-operations-ui-report.md` (this report).

Modified:
- `rag/telemetry.py`, `backend/api/app.py` — runtime dependency health registry wired with database and telemetry-exporter probes; app registers Step 2 routes.
- `frontend/streamlit_app/api_client.py` — methods for health/operations/metrics/gaps/SLO, artifacts/diff, withdraw, audit export, evaluation dataset/run/results, raw grants.
- `frontend/streamlit_app/ui_core.py` — 9-state entries for Operations and Config & Governance; action-map entries for all new operations/withdraw/audit-export/evaluation/raw-grant actions.
- `frontend/streamlit_app/app.py` — new Operations view (health, overview, SLO unconfigured, telemetry gaps, metrics query + Plotly bar chart when installed, version registry/diff), Config & Governance view (raw-content grant request/view/revoke), Approvals withdraw form, Audit redacted export form, Evaluation dataset create/run/results forms, nav additions; all existing views preserved.
- `pyproject.toml`, `requirements.lock` — `plotly==6.9.0` added (and existing required `narwhals==2.31.0` locked); OTel packages from approved Step 1 remain.
- `docs/api/openapi-3.1-draft.json` — regenerated, **75 paths** (10 new Step 2 paths).
- `tests/integration/test_step6_sources_suggestions_evaluation.py` — Step 2 integration test added (operations/health/metrics/gaps/SLO/artifacts/diff/withdraw/audit export, capability denials, tenant/audit checks).
- `docs/operations/2026-12-27-iter004-step1-telemetry-report.md` — Step 1 marked approved 2026-12-27.
- `README.md`, `docs/iterations/2026-12-27-iter004-implementation-phase2-plan.md`, `docs/iteration_tracker.md`, `docs/prompt_history/ITER-004/` — status/approval/records updated.

Unchanged: approved requirements, ACs, architecture, data model/API/UI contracts; no Step 3–7 implementation; no production credentials/data; no cleanup/Git.

## 2. Step 2 implementation notes

- Operations API is tenant-scoped and explicit about unavailable sections; no silent zeros, fabricated SLOs or unimplemented alert/incident/release data. Health checks run independently via the dependency registry; `/health` and `/ready` remain minimal unauthenticated probes.
- Withdraw enforces requester ownership and pending state server-side; only the requester sees/withdraws; denied attempts audited; withdrawal is audited in the approval/audit chain.
- Audit export requires `export.evidence`, applies filters, returns redacted event metadata (no raw payloads), verifies the tenant chain and records an `audit.export` event in the same transaction.
- Artifact registry reads are tenant RLS-scoped; diff returns changed metadata/attribute keys and explicitly notes metric/quality impact summary is Step 5 wiring.
- UI now has 14 views including Operations and Config & Governance. Operations shows health/gaps/SLO-unconfigured/metrics/versions; Config & Governance covers raw-content grant request/view/revoke; Approvals adds withdrawal; Audit adds redacted export; Evaluations adds dataset creation/run/results. Existing action map/state matrix tests cover all views/actions against OpenAPI.

## 3. Verification and browser baseline

- Final `scripts/run_checks.sh --integration` run once after Step 2 code/config changes:
  - ruff check: All checks passed
  - ruff format --check: 137 files already formatted
  - mypy: Success, no issues found in 53 source files
  - pytest unit: **41 passed**
  - pytest integration: **44 passed** (1 new Step 2 integration test)
- OpenAPI draft regenerated: **75 paths**.
- Live browser smoke (Chromium via browser harness; headless Streamlit with local read-only mock API; not full PostgreSQL-backed full-stack):
  - Streamlit started cleanly; all 14 views present; Operations, Config & Governance, Approvals and Audit rendered expected content; token absent from DOM, localStorage and sessionStorage.
  - Operations accessibility snapshot: `main` landmark, named headings, 14 named navigation radios, named buttons/textboxes, no unnamed interactive controls in inspected view; 200% viewport surrogate (640 CSS px at DPR2) had no horizontal document overflow.
- **Recorded gaps (not silently closed):**
  - Playwright + axe-core packages/browsers were not installed/run in this stage; the browser baseline is a direct Chromium accessibility/DOM/zoom check, not a full automated axe-core WCAG 2.2 AA audit. Contrast, screen-reader output, exhaustive keyboard focus order and all-view zoom checks remain unverified (RK-01 remains open).
  - OIDC authorization-code login was not implemented; UI continues server-side dev-token session (`RAG_UI_ACCESS_TOKEN`). No browser token storage/logging confirmed.
  - Full-stack Streamlit smoke against the real PostgreSQL/API stack was not run; smoke used the local read-only mock API fixture.
  - Metrics query reads in-memory runtime metrics only; persistent VictoriaMetrics/Loki/Tempo query integration remains Step 3/4/6 wiring and optional observability profile not started.
  - Config-change/retention/alert-rule APIs, archive/restore, bulk delete/re-index and other deferred UI actions remain later-step work; no policy/SLO/retention values invented.
  - Q-001..Q-016 remain unresolved.

## 4. Status

Step 2 complete — awaiting owner approval. Step 1 approved/completed 2026-12-27. Steps 3–7 not authorised/started.
