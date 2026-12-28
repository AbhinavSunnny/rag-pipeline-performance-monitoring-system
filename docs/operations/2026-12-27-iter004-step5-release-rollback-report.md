# ITER-004 Step 5 — Release, Verification, Waiver and Rollback Report

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Implementation Phase 2 — **Step 5 only** (RP-VER release/verification/rollback foundations) |
| Document status | **Approved — 2026-12-27** by the project owner (Step 5 approved; Step 6 authorised only) |
| Revision | 0.1 (2026-12-27) |
| Prior approval | **Step 4 approved/completed 2026-12-27** per owner instruction "Approve Step 4 and begin Step 5 only." |
| Basis | ITER-004 plan Step 5; approved contracts §3.9 (release candidates, releases, verify, rollbacks, verification waivers), FR-REL-01..04, FR-DEPVER-01..03, FR-ROLL-01..05, FR-VER-03, APR-08; Q-001..Q-016 unresolved |

## 1. Implemented

- Migration `0010_release_rollback` (head, revises `0009_incidents_evidence`): `release_candidate_artifact` pinning with required role uniqueness, `deployment_event` append-only records, `rollback_record` with known-good/environment target guard and verified/failed outcome guard; tenant RLS and least-privilege grants (approval writer may create/activate verification waivers).
- `backend/api/step5_routes.py`: release-candidate list/create; releases list/get/create; release verification; verification-waiver create/get; rollback create/get/verify. Approval-bound checks use existing binding/assertion helpers; promotion blocks failed gates (`gate_not_passed`) and failed-verification environments without active waiver (`waiver_required`); production/controlled promotion requires approval id; release detail returns pinned artifacts, gates and deployment events; rollback target must be known-good and same environment; verification transitions to known-good only on all checks passing; rollback verified requires pass and failed rollback requires failure incident id.
- `backend/api/app.py`: registers Step 5 routes; approval-decision hook activates approved verification waivers (`state=active`, applied_by, audit).
- `tests/integration/test_step6_sources_suggestions_evaluation.py`: Step 5 integration test (candidate creation with required pins, development release deployment, failed verification, waiver_required block, waiver request/approval/activation, release with active waiver, passed verification known-good, release detail/events, production approval requirement, rollback known-good/approval guards).
- `docs/api/openapi-3.1-draft.json`: regenerated, **105 paths**.
- Step 4 report/tracker/plan/README/prompt history updated.

## 2. Verification

Final `scripts/run_checks.sh --integration` after Step 5 code:
- ruff check: All checks passed
- ruff format: 151 files already formatted
- mypy: Success, 60 source files
- unit: 44 passed
- integration: 47 passed (46 prior + 1 Step 5 test)

## 3. Recorded gaps / limitations

- No Streamlit release/rollback UI view was added in this slice; API/action-map UI work is outstanding.
- Verification endpoint accepts explicit caller-supplied checks; live deployment health/smoke/latency/quality probing is not implemented.
- Production/controlled release approval validation is implemented, but a generic approval-request creation API for production_release/rollback is not; rollback approval flow cannot be completed through current APIs because rollback_id is preallocated server-side (rejection/known-good guards tested, full approved rollback E2E untested). Rollback create/verify endpoints exist with approval binding and failure-incident requirement.
- Gate results must be seeded/produced externally; no CI/CD pipeline, load/fault/DR/backup/security hardening work (Step 6) or provider/golden-set final verification (Step 7) started.
- Full approved waiver through decisions API web flow not tested (direct approval + activation state tested; app hook implemented).
- Prior gaps remain: Playwright/axe-core, OIDC authorization-code login, PostgreSQL-backed full-stack browser smoke, Step 4 browser smoke, Q-001..Q-016 unresolved.
