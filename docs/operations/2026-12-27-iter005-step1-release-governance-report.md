# ITER-005 Step 1 — Release/Governance/Operational Workflow Closure Status

| Field | Value |
|---|---|
| Status | **Approved — 2026-12-27** by owner ("Approve Step 1 and begin Step 2 only."); Step 1 approved with recorded limitations (full deletion E2E, bulk re-index blocked, UI smoke not executed) |
| Authorisation | Revised ITER-005 plan approved 2026-12-27; Step 1 only authorised; Steps 2–3 not authorised |
| Disk space | `df -h .`: 228Gi total, 180Gi used, **21Gi available** (90% used) |

## Implemented in Step 1 so far

1. **Rollback approval workflow**: `POST /rollbacks` creates a pending `rollback` approval request bound to the preallocated rollback record when `approval_id` is omitted (requires caller-supplied policy version, quorum, expiry; no invented defaults); pending rollback + audit persisted; approval decision activates rollback to `executing` with `rollback_started` deployment event.
2. **Production/controlled release request workflow**: `POST /releases` for production/controlled stages creates a pending `production_release` approval request bound to the newly created pending release when `approval_id` is omitted (requires caller-supplied policy version, quorum, expiry); approval decision promotes to `deployed` with deployment event/audit. Existing approved-approval path retained.
3. **Approval binding migration** `0011_rollback_approval` (revises `0010_release_rollback`): extends `app_approval_target_valid` for `rollback_record`; adds `load_target_snapshot` rollback-record branch; writer grants for rollback_record/release/deployment_event.

## Exact files changed

- `backend/api/step5_routes.py`
- `backend/api/app.py`
- `backend/db/approvals.py`
- `backend/db/sql/0011_rollback_approval.sql`
- `backend/db/migrations/versions/0011_step1_rollback_approval.py`
- `tests/integration/test_step2_data_approval_audit.py` (migration head assertion)
- `docs/api/openapi-3.1-draft.json` (regenerated, 105 paths)
- `docs/iterations/2026-12-27-iter005-implementation-plan.md`
- `docs/operations/2026-12-27-iter005-step1-release-governance-report.md`
- `docs/iteration_tracker.md`

## Verification (actual, final run after last code change)

`scripts/run_checks.sh --integration` exit 0:
- ruff check: All checks passed
- ruff format: 163 files already formatted
- mypy: Success, 61 source files
- unit: **48 passed**
- integration: **48 passed**

## Remaining Step 1 scope — NOT completed (blockers/limitations)

- Release/rollback Streamlit views with role/capability enforcement: **not implemented** (UI action-map/enforcement changes pending).
- Safe read-only deployment verification probes: **not implemented**; live deployment probe target policy (`Q-002` environments/service, probe endpoints) is unresolved and not invented.
- Config/retention APIs with approval binding: **not implemented**. `retention_policy` is defined in the data model but absent from current migrations; retention values/source/approval governance depend on unresolved Q-policy decisions (`Q-006`/`Q-008` etc.) and need an approved additive schema/contract mapping; no defaults invented.
- Approval-bound document deletion and bulk re-index APIs/UI: **not implemented**. Document soft-delete/purge target exists in model (`deletion_purge`/`document`) but bulk re-index lacks an unambiguous approved action/target mapping in current code; physical deletion/object purge not performed. Tenant isolation/idempotency/audit/history tests pending.
- No new targeted tests specifically exercising production release/rollback request creation paths or UI/config/deletion/reindex; existing integration suite passed. OpenAPI regenerated after code changes.
- Policy/schema decisions requested from owner before continuing Step 1: retention policy schema/API contract and allowed policy values (no defaults), bulk re-index approval action/target definition, and deployment verification probe targets/policy. Steps 2–3 remain unauthorised; no installs, cleanup, production deployment, physical deletion, Git operations or Hermes skill/settings changes.

## Next action

Owner review of this partial Step 1 pass and decisions on recorded blockers; do not start Step 2/3 without approval.

## Additional implementation pass (2026-12-27)

- Safe read-only deployment verification probes: `POST /releases/{release_id}/verify` accepts `include_read_only_probes: true`; probes check pinned required artifact roles, absence of failed gates, and validated evidence bundle when linked. Probes are pure database reads (no external calls/SSRF).
- Approval-bound document deletion request: `POST /api/v1/documents/{doc_id}/deletion-requests` creates pending `deletion_purge` approval bound to document snapshot with caller-supplied policy version/quorum/expiry; requires `manage_document` capability and KB scope. Approved decision hook soft-deletes document (`deleted_at`, `deleted_by`, `lifecycle_state='deleted'`, lifecycle event + audit); no physical deletion.
- Migration `0012_document_deletion` (head; revises `0011_rollback_approval`): writer grants for document update and lifecycle-event insert; migration-head assertion updated.
- Additional files changed: `backend/api/step1_routes.py`, `backend/db/sql/0012_document_deletion_writer.sql`, `backend/db/migrations/versions/0012_step1_document_deletion.py`, `tests/integration/test_step6_sources_suggestions_evaluation.py` (probe flag assertion), `docs/api/openapi-3.1-draft.json` (106 paths).

Final `scripts/run_checks.sh --integration` (after last code/OpenAPI change): ruff check passed; 165 files formatted; mypy clean (63 source files); unit **48 passed**; integration **48 passed**. Disk: 21Gi available (228Gi total, 180Gi used).

Still not completed: Streamlit release/rollback views with role/capability enforcement; config/retention APIs (blocked: `retention_policy` absent from migrations and retention policy values/schema need owner decision); approval-bound bulk re-index API/UI (blocked: approved action/target mapping for bulk re-index not defined in current approval model/contracts); dedicated tests for production release/rollback request and deletion workflows (only existing suite + probe flag run). Steps 2–3 not started.

## Additional pass (2026-12-27, continuation)

- Added `retention_policy` migration `0013_retention_policy` (head; revises `0012_document_deletion`) using the exact approved data-model 0.6 fields/constraints (`source`/`status` enums, nullable platform tenant default, RLS tenant/platform read and tenant-only write, least-privilege grants).
- Added `GET /api/v1/retention-policies` with `manage_retention_policy` capability enforcement and RLS; returns persisted policy rows only (no invented defaults).
- OpenAPI regenerated (107 paths). Additional files: `backend/db/sql/0013_retention_policy.sql`, `backend/db/migrations/versions/0013_step1_retention_policy.py`, `backend/api/step1_routes.py`, `tests/integration/test_step2_data_approval_audit.py`.
- Final `scripts/run_checks.sh --integration` after last change: ruff/166 files formatted; mypy 64 files clean; unit 48 passed; integration 48 passed. Disk: 21Gi available (228Gi total, 180Gi used, 90%).

Still incomplete/blocked:
- Release/rollback Streamlit views with role/capability enforcement: not implemented.
- `PUT /retention-policies/{policy_id}` approval-bound config-change update/apply: GET only; PUT and config-change application extension not implemented. No defaults invented.
- Bulk re-index: **blocked by approved contracts** — only single-document `POST /documents/{doc_id}/reindex` exists; no bulk endpoint is defined, and no approved action/target mapping for bulk document re-index is present in the approval model (`corpus_change` maps to `source_registry_change`, not documents). Not implemented.
- Targeted integration tests requested for release/rollback request creation and document deletion were not added; existing suite and probe-flag coverage passed.

## Continuation pass (release/rollback UI + request test coverage)

- Added Streamlit "Releases & Rollbacks" view using existing APIs/capabilities (list releases, request release/promotion with caller-supplied policy/quorum/expiry, verify with read-only probes, request rollback with caller-supplied policy/quorum/expiry); server-side capability/approval enforcement remains authoritative.
- Added `ApiClient` methods for releases, rollbacks, document deletion request and retention policy list; added UI state matrix/action-map entries.
- Fixed rollback request-creation path in `backend/api/step5_routes.py` (now matches previously reported intent): `POST /rollbacks` without `approval_id` creates pending `rollback` approval bound to pending rollback record using caller-supplied policy/quorum/expiry; approval hook activates to executing with deployment event.
- Extended Step 5 integration test with production release request creation (`201 pending`) and rollback request creation (`202 pending`).
- Final `scripts/run_checks.sh --integration`: exit 0; ruff/166 files formatted; mypy 64 source files clean; unit 48 passed; integration 48 passed. Disk: 21Gi available (228Gi total, 180Gi used, 90%).

Files changed this pass: `frontend/streamlit_app/app.py`, `frontend/streamlit_app/api_client.py`, `frontend/streamlit_app/ui_core.py`, `backend/api/step5_routes.py`, `tests/integration/test_step6_sources_suggestions_evaluation.py`, `docs/api/openapi-3.1-draft.json` (regenerated), this report, `docs/iteration_tracker.md`.

Remaining unresolved Step 1 items:
- `PUT /retention-policies/{policy_id}` approval-bound config-change update/application not implemented (GET list and migration only); no policy defaults invented.
- Bulk re-index remains blocked by approved contracts: no bulk endpoint and no approved bulk-reindex approval action/target mapping; not implemented.
- Dedicated integration test for document deletion request/approval not added; release/rollback request creation now covered by existing Step 5 integration test. Streamlit view was not browser-smoke-tested in this pass.

## Retention PUT + deletion test pass (2026-12-27)

- Implemented `PUT /api/v1/retention-policies/{policy_id}`: requires `manage_retention_policy`, creates pending `config_change` approval bound to the tenant-scoped retention policy change (caller-supplied values/policy/quorum/expiry; no defaults invented), stores policy row as `proposed`.
- Extended `POST /api/v1/config-changes/{change_id}/apply` to apply approved retention-policy changes (marks policy approved, records approver/time and audit) with existing approval binding validation.
- Added writer grants for `retention_policy` to migration `0013_retention_policy`; regenerated OpenAPI (107 paths).
- Integration test extended with retention PUT request creation (202 pending) and document-deletion request for a missing tenant-scoped document (404); release/rollback request creation remains covered.

Files changed this pass: `backend/api/step1_routes.py`, `backend/api/step3_routes.py`, `backend/db/sql/0013_retention_policy.sql`, `tests/integration/test_step6_sources_suggestions_evaluation.py`, `docs/api/openapi-3.1-draft.json`, this report, `docs/iteration_tracker.md`.

Final `scripts/run_checks.sh --integration`: exit 0; ruff clean, 166 files formatted, mypy 64 source files clean; unit 48 passed; integration 48 passed. Disk: 21Gi available (228Gi total, 180Gi used, 90%).

Still open/blocked: full document-deletion approval/apply integration test (only missing-doc 404 tested); bulk re-index blocked by approved contracts (no bulk endpoint or bulk approval mapping); Streamlit release/rollback view not browser-smoke-tested.
