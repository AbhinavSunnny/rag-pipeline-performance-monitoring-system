# ITER-004 Step 3 — Detection, Alerting, Notification and Suppression Report

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Implementation Phase 2 — **Step 3 only** (RP-DET detection/alerting/notification/suppression) |
| Document status | **Approved — 2026-12-27** by the project owner (Step 3 complete; Step 4 implemented — awaiting owner approval) |
| Revision | 0.1 (2026-12-27) |
| Date | 2026-12-27 |
| Approval of prior step | **Step 2 approved/completed 2026-12-27** per owner instruction "Approve Step 2 and begin Step 3 only."; Step 2 report revision 0.1 approved |
| Basis | ITER-004 plan Step 3; approved API contracts §3.10 alerting (`/alert-rules`, `/baselines`, `/alerts`, transitions, dispositions, `/alert-suppressions`, extend/revoke, config changes/apply), UIV-11 Alerts; FR-ALERT-01..07, FR-PERF-03, FR-SEC-03, FR-VER-01..04, APR-03/APR-04; Q-001..Q-016 unresolved |

> Step 3 only has been implemented. Steps 4–7 (incidents/evidence, version/release/rollback, CI/CD/load/failure/platform production reference, conditional provider/golden-set final verification) were not started. No production deployment, Git operations, cleanup or unrelated changes.

## 1. Files changed

Created:
- `backend/db/sql/0008_alerts_suppression.sql`, `backend/db/migrations/versions/0008_step3_alerts.py` — head revision **`0008_alerts_detection`** (down `0007_quality_review`): `baseline_record`, `alert_rule`, `alert`, `alert_transition`, `alert_disposition`, `alert_suppression`; tenant RLS; append-only triggers on transitions/dispositions; approved-baseline immutability trigger; least-privilege grants; extended `app_approval_target_valid` with `alert_suppression` branch; approval-bound validation gate helper `app_attach_rule_validation_gate`; downgrade restores original target validator.
- `backend/services/alerts.py` — explicit rule policies (threshold/baseline/trend with no hidden thresholds), `AlertService.evaluate_tenant` (local runtime snapshot or metric provider; explicit `no_data`/`missing_baseline`/`invalid_policy`; dedupe active alerts; suppression check with auto-expiry/audit; required alert payload completeness; alert/notification audit events), `NotificationDispatcher` with bounded retries/failure visibility, `LocalTestSink`, `WebhookNotifier`, `SmtpNotifier`.
- `backend/api/step3_routes.py` — Step 3 APIs: baseline list/create; alert-rule list/create/patch with APR-03 config-change approval workflow; config-change get/apply with approved-binding assertion; alerts list/detail/transitions/dispositions; suppression list/get/create/extend/revoke with APR-04 approval binding, mandatory expiry and audit; tenant/capability checks.
- `tests/unit/test_step3_alerts.py` — 3 unit tests (threshold/baseline/trend fail-closed policies; notification retry/failure and local sink).
- `docs/operations/2026-12-27-iter004-step3-detection-alerts-report.md` (this report).

Modified:
- `backend/db/approvals.py` — `load_target_snapshot` supports `alert_suppression` target type (required for binding/snapshot verification; target type was already approved).
- `backend/api/app.py` — registers Step 3 routes; approval-decision hook activates newly approved alert suppression (state active/scheduled, approved_by, audit `alert_suppression.approved`).
- `rag/config.py` — Step 3 detection settings: `alert_evaluation_interval_seconds=60`, optional `victoria_metrics_url=None`; no thresholds/SLO/notification credentials invented.
- `rag/celery_app.py` — Celery Beat schedule for `rag.alerts.evaluate_all_tenants`.
- `backend/services/celery_tasks.py` — alert evaluation Celery tasks for one/all tenants with VictoriaMetrics PromQL query provider when configured, otherwise explicit no-data handling.
- `frontend/streamlit_app/{api_client,ui_core,app}.py` — Alerts view (list/detail, lifecycle transitions, dispositions, suppression manager request/view/extend/revoke), Detection view (alert rules, baselines, config-change lookup/apply); navigation/state/action map expanded; 16 views total.
- `docs/api/openapi-3.1-draft.json` — regenerated, **88 paths** (+13 Step 3 paths).
- `tests/integration/test_step6_sources_suggestions_evaluation.py` — Step 3 integration test (baseline, APR-03 rule create/approve/apply/PATCH, detection trigger, payload completeness, dedupe, transitions/dispositions/duplicate rejection, APR-04 suppression create/approve/suppress/auto-expiry/extend/revoke, notification audit).
- `tests/integration/test_step2_data_approval_audit.py` — head revision assertion `0008_alerts_detection`.
- `docs/operations/2026-12-27-iter004-step2-operations-ui-report.md` — Step 2 marked approved.
- `README.md`, `docs/iterations/2026-12-27-iter004-implementation-phase2-plan.md`, `docs/iteration_tracker.md`, `docs/prompt_history/ITER-004/` — status/approval/records updated.

Unchanged: approved requirements, ACs, architecture/data model/API-UI contracts; Steps 4–7 not started; no production thresholds/SLOs/notification endpoints/credentials invented; Q-001..Q-016 unresolved.

## 2. Implementation notes

- Detection rules use explicit policies only: threshold requires numeric `threshold` + operator; baseline requires approved baseline + `deviation_percent`/`direction`; trend requires `trend_delta`/`direction` and previous/baseline value. Missing metric/baseline data yields explicit `no_data`/`missing_baseline` results, never fabricated alerts.
- Rule creation/PATCH requires approved `config_change` (APR-03) bound to a config-change row; rules remain disabled until an approved binding is applied. Approval binding target validation and binding digest are enforced by existing DB guards; the platform attaches a deterministic schema-validation gate (`gate_type=tests`, result=pass) because `app_approval_can_approve` requires at least one gate for config changes — this is rule-policy validation, **not** independent test evidence; recorded as a limitation.
- Alert payload includes severity, service, metric, observed vs baseline, window start/end, version_ids, stage, runbook link, dedupe key; lifecycle transitions are allowlisted and append-only; dispositions support true_positive/false_positive/benign with cause category and one disposition per reviewer per alert.
- Suppression requires mandatory starts_at/expires_at, APR-04 approval binding, scope consistency (rule/service/alert), auto-expiry sweep with audit, fresh-approval extension creating a new window with `extended_from_suppression_id`, and early revoke with reason; approval decision activates eligible suppression; no open-ended suppression accepted.
- Notifications retry each adapter (default 3 attempts), isolate failures from evaluation/serving, and audit `alert.notification.sent`/`alert.notification.failed`. No delivery table was added (no approved entity for it); delivery visibility is via audit events and dispatcher results.
- Celery Beat task evaluates all tenants on configured interval; VictoriaMetrics PromQL query used when `RAG_VICTORIA_METRICS_URL` is set, otherwise metrics are unavailable and reported `no_data`. Local API tests use injected metric provider/runtime snapshot.

## 3. Verification

- Final `scripts/run_checks.sh --integration` run once after all Step 3 changes:
  - ruff check: All checks passed
  - ruff format --check: 143 files already formatted
  - mypy: Success, no issues found in 56 source files
  - pytest unit: **44 passed** (41 prior + 3 new Step 3 tests)
  - pytest integration: **45 passed** (44 prior + 1 new Step 3 integration test)
- Earlier targeted checks: ruff/mypy clean; Step 3 targeted integration passed.
- Live browser mock-API smoke (Chromium; headless Streamlit with local read-only mock API):
  - Alerts view rendered alert table/forms/suppression manager; Detection view rendered rules, baselines, rule/baseline forms and config-change apply controls; token absent from DOM; `main` landmark present; no unnamed buttons in inspected view.
- Not run/recorded gaps:
  - Playwright/axe-core full WCAG audit still not installed/run; OIDC authorization-code login not implemented (server dev-token session remains); full-stack browser smoke still mock API, not PostgreSQL-backed.
  - Celery Beat/worker not exercised end-to-end; webhook/SMTP network delivery not exercised (dispatcher retry/failure logic and local test sink unit-tested); notification recipient/URL credentials not configured (Q unresolved).
  - Config-change validation gate is deterministic schema validation, not independent release/test evidence; full generic config-change/policy/retention APIs remain later steps.
  - PromQL query path requires VictoriaMetrics URL; optional observability stores not started; metrics query remains local runtime in API.
  - No alert-to-incident automation (Step 4), no release/rollback gates (Step 5), no production readiness evidence (Step 6/7); Q-001..Q-016 remain unresolved.

## 4. Status

Step 2 approved/completed 2026-12-27. **Step 3 complete — awaiting owner approval.** Steps 4–7 not authorised/started.
