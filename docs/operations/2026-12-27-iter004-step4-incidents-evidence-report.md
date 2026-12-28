# ITER-004 Step 4 — Incidents, Timeline, Corrective Actions and Evidence Workbench Report

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Implementation Phase 2 — **Step 4 only** (RP-EVID incident/evidence workbench) |
| Document status | **Approved — 2026-12-27** by the project owner (Step 4 complete; Step 5 implemented — awaiting owner approval) |
| Revision | 0.1 (2026-12-27) |
| Date | 2026-12-27 |
| Approval of prior step | **Step 3 approved/completed 2026-12-27** per owner instruction "Approve Step 3 and begin Step 4 only."; Step 3 report revision 0.1 approved |
| Basis | ITER-004 plan Step 4; approved API contracts §3.11 incidents/evidence and UIV-11 Incidents; FR-INV-01..05, AC-24, SEC-04, APIC-09; Q-001..Q-016 unresolved |

> Step 4 only has been implemented. Steps 5–7 (version/release/rollback, CI/CD/load/failure/production reference, conditional provider/golden-set final verification) were not started. No production deployment, Git operations, cleanup or unrelated changes.

## 1. Files changed

Created:
- `backend/db/sql/0009_incidents_evidence.sql`, `backend/db/migrations/versions/0009_step4_incidents.py` — head revision **`0009_incidents_evidence`** (down `0008_alerts_detection`): `incident`, `incident_alert`, `incident_service`, `incident_timeline_event`, `incident_annotation`, `corrective_action`, `evidence_export`; RLS policies/least-privilege grants; append-only timeline/annotation triggers; validated-bundle and export immutability triggers; evidence export validation guard (validated bundle; raw requires approved `raw_content_access`); evidence-item pending-only trigger; extended `validate_evidence_bundle` function with alert/incident/timeline-event/evidence-export reference types and DB-computed manifest digest; downgrade restores prior validator.
- `backend/api/step4_routes.py` — incidents APIs: list/create/get, annotations, corrective actions create/update, incident evidence-bundle create, evidence item add, evidence export. Incident detail aggregates alerts/services/ordered timeline/annotations/actions/bundles. Evidence export enforces validated bundle, redaction policy, `export.evidence`, and for raw export an active `raw_content_grant` bound to an approved `raw_content_access` request.
- `docs/operations/2026-12-27-iter004-step4-incidents-evidence-report.md` (this report).

Modified:
- `backend/api/app.py` — registers Step 4 routes; existing validate endpoint remains sole validate route (no duplicate route); evidence validation uses DB-computed manifest digest.
- `backend/api/step7_routes.py` — existing evidence-bundle GET includes immutable export records.
- `frontend/streamlit_app/{api_client,ui_core,app}.py` — Incidents & evidence view (incident list/detail, Plotly timeline chart, create incident, append-only annotations, corrective actions create/update, evidence bundle create/view, add validated reference, validate, redacted/raw export controls); state matrix/action map expanded; **17 views**.
- `docs/api/openapi-3.1-draft.json` — regenerated, **96 paths**; duplicate operation IDs eliminated by reusing existing validate/GET evidence routes.
- `tests/integration/test_step6_sources_suggestions_evaluation.py` — Step 4 integration test (incident creation/validation, annotation, corrective action update, timeline ordering, bundle create, item add/duplicate, premature export rejection, validate + manifest, post-validation item rejection, redacted export, raw export approval rejection, bundle exports, audit).
- `tests/integration/test_step2_data_approval_audit.py` — head assertion updated to `0009_incidents_evidence`.
- `docs/operations/2026-12-27-iter004-step3-detection-alerts-report.md` — Step 3 marked approved.
- `README.md`, `docs/iterations/2026-12-27-iter004-implementation-phase2-plan.md`, `docs/iteration_tracker.md`, `docs/prompt_history/ITER-004/` — status/approval/records updated.

Unchanged: approved requirements, ACs, architecture/data model/API/UI contracts; Steps 5–7 not started; no production evidence data/credentials; Q-001..Q-016 unresolved.

## 2. Implementation notes

- Incidents support origins `alert_triggered`, `manually_reported`, `system_detected`; API requires `alert_ids` for alert-triggered and verifies alert tenant ownership; manual incidents record authenticated reporter; affected services, versions, impact, owner, timeline. Timeline and annotations are append-only and ordered; late timeline entries are returned in occurred_at order.
- Corrective actions track owner, due date, state (`open/in_progress/done/verified/dismissed`), completion timestamp and verification note; dismissed actions cannot reopen; action changes append timeline events and audit records.
- Evidence bundles start `pending`; items are permitted typed references with optional digest/notes; validation rejects empty bundles/missing references, sets manifest digest, records validation row and marks items validated; validated bundles/items are immutable; exports are append-only immutable records.
- Redacted export returns manifest/items metadata and records `evidence_export`; export before validation returns `evidence_not_ready`; raw export requires `approval_id` + `grant_id`, verifies active raw-content grant bound to an approved `raw_content_access` request, and records raw flag. Export payload is metadata/manifest only; raw content is not copied into the export response (grant-gated raw answer reads remain separate).
- Validation supports extra reference types for alert, incident, incident timeline events and evidence exports in addition to existing supported refs.

## 3. Verification

- Final `scripts/run_checks.sh --integration` run after all Step 4 changes:
  - ruff check: All checks passed
  - ruff format --check: 147 files already formatted
  - mypy: Success, no issues found in 58 source files
  - pytest unit: **44 passed**
  - pytest integration: **46 passed** (45 prior + 1 new Step 4 integration test)
- Targeted Step 4 integration test passed; OpenAPI regenerated with 96 paths and no duplicate operation IDs.
- One earlier full integration run hit the existing `test_verification_waiver_requires_valid_binding_and_unexpired_approval` 1-second-expiry timing flake; targeted recheck passed and the final full run above passed. Noted as a pre-existing timing-sensitive test, not changed in Step 4.

## 4. Recorded gaps and residual risks

- `alert_triggered` incident DB constraint is enforced by API validation of non-empty alert ids and FK/tenant-checked `incident_alert` rows; the DB trigger enforces `manually_reported` reporter only. The deferred constraint-trigger attempt was replaced after PostgreSQL rejected a duplicate constraint name; a DB-native deferred alert-link check remains an open hardening item.
- Alert-to-incident automation is not implemented; incidents are created through the API/UI only (Step 4 scope supports manual/API linking but no automatic engine creating incident from alert).
- A full alert-triggered incident E2E (create alert → incident → link) and a full approved raw-content export E2E (grant approval active → raw export) were not exercised in tests; rejection/precondition paths are tested.
- Incident state remains `open`; no incident close/resolve transition API is defined in the approved contract slice, so closure workflow is incomplete; corrective actions are tracked.
- Evidence export payload contains redacted item metadata/manifest, not raw stored object bytes; raw-content retrieval remains grant-gated answer API.
- Playwright/axe-core full WCAG audit, OIDC authorization-code login, PostgreSQL-backed full-stack browser smoke, and Step 4 browser smoke remain unverified; Step 4 UI verified via action-map/state-matrix unit checks, not live browser.
- Q-001..Q-016 remain unresolved; later steps (release/rollback, CI/CD/hardening, provider/golden-set final verification) not started.

## 5. Status

Step 3 approved/completed 2026-12-27. **Step 4 complete — awaiting owner approval.** Steps 5–7 not authorised/started.
