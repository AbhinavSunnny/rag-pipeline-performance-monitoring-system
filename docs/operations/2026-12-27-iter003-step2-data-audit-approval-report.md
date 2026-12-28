# ITER-003 Step 2 — Data Layer, Audit and Approval Core Implementation Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 Implementation Phase 1 — **Step 2 only** (data layer, audit and approval core; **security hardened**) |
| Document status | **Approved — 2026-12-27** by the project owner: Step 2 security-hardened complete; owner approved Step 2 and authorised Step 3 only |
| Revision | 0.1 (2026-12-27) — Step 2 implementation report; **0.2 (2026-12-27) — Step 2 security hardening corrections** from the read-only security review; **0.3 (2026-12-27) — owner approval recorded; no content change** |
| Date | 2026-12-27 |
| Approval of prior step | Step 1 approved by the project owner 2026-12-27; **Step 2 approved 2026-12-27** ("Approve Step 2 and begin Step 3 only..."); Step 3 started only |
| Approval | Approved 2026-12-27 by the project owner: Step 2 accepted; Step 3 authorised to address authenticated tenant-context binding, least-privilege approval/evidence writing and secure reauthentication-secret provisioning; Q-001..Q-016 remain open |
| Basis | Approved ITER-003 plan Step 2; approved ITER-002 data model revision 0.6 (DM-01..DM-16, AM-01, R-01..R-21, I-01..I-32); Step 4 revision 0.3 compatibility correction; Step 2 read-only security review findings 1–8 |

> Step 2 only has been implemented and hardened: core PostgreSQL schema (50 tables in untouched migration `0001_core_schema`), additive hardening migration `0002_security_hardening`, tenant-isolated RLS on all tenant-owned tables, least-privilege `rag_app` grants, append-only audit chain/outbox with signed-anchor verification, fail-closed approval engine with database guards, trusted single-use reauthentication proofs, and actual evidence-bundle validation. No API endpoints, UI, ingestion/retrieval/answering logic or Steps 3–7 work was started. No dependencies installed, no package changes, no Docker pruning/cleanup, no Git operations.

## 1. Exact files changed for the security hardening

Created:
- `backend/db/reauth.py` — `ReauthProofService`: HMAC-SHA256 signed, tenant/actor/session/purpose-bound, short-lived, single-use reauthentication proofs (mandatory caller TTL; no Q-016 default).
- `backend/db/evidence.py` — `validate_evidence_bundle` wrapper around the database validation function.
- `backend/db/sql/0002_security_hardening.sql` — additive migration SQL (columns, tables, functions, triggers, RLS policies, grants).
- `backend/db/migrations/versions/0002_security_hardening.py` — Alembic revision `0002_security_hardening` (down_revision `0001_core_schema`).
- `docs/prompt_history/ITER-003/2026-12-27-05-step2-security-hardening.md` — verbatim prompt record.

Modified:
- `backend/db/approvals.py` — tenant validation, binding v2, capability scope enforcement, proof-based reauthentication, target snapshot checks, invalidation on bound-content change.
- `backend/db/audit.py` — tenant-safe event idempotency, outbox tenant checks, row locking on delivery, anchor comparison/truncation verification and trust-level reporting.
- `tests/unit/test_step2_helpers.py` — binding v2 canonical-serialization and material config/scope sensitivity tests.
- `tests/integration/test_step2_data_approval_audit.py` — updated Step 2 integration tests plus negative security tests (14 Step 2 tests total).
- `docs/operations/2026-12-27-iter003-step2-data-audit-approval-report.md`, `docs/iteration_tracker.md`, `docs/phase_execution_log.md`, `docs/iterations/2026-12-27-iter003-implementation-phase1-plan.md` — report/status records.

Unchanged: `backend/db/sql/0001_core_schema.sql` and `backend/db/migrations/versions/0001_core_schema.py` (applied migration 0001 was **not** rewritten); `backend/db/engine.py`; requirements/acceptance criteria/AD decisions/data-model revision 0.6; `requirements.lock`; installed packages; skills/settings.

## 2. Migration details (0002 additive, PostgreSQL 17 compatible)

- `source_registry_change`: added `scope` (`tenant`|`platform`, default `tenant`) and `tenant_id` with constraints requiring tenant scope to carry a tenant and platform scope to have none.
- `approval_request`: added `binding_version` (new requests use 2), `binding_canonical` (canonical JSON payload) and `target_snapshot` (material target-row snapshot at request time).
- `approval_decision`: added `reauth_proof_id` FK to the proof table.
- New tables: `reauthentication_proof` (token hash, tenant, actor, session, purpose, issued/expires, single-use consumed fields) and `evidence_validation_record` (append-only validation audit linking bundle, tenant, validator, item count, result).
- New/replaced functions and triggers: `app_current_tenant`, `app_quarantine_tenant`, `app_approval_binding_ok`, `app_approval_target_valid`, `app_approval_can_approve`, `approval_request_guard`, `approval_decision_guard`, `approval_gate_guard`, `gate_result_guard`, `approval_decision_no_delete`, `audit_head_anchor_guard`, `audit_outbox_tenant_guard`, `reauthentication_proof_guard`, `evidence_item_guard`, `evidence_bundle_guard`, `evidence_validation_record_guard`, `validate_evidence_bundle`, and strengthened AM-01/application guard functions.
- RLS: policies enabled on 48 tenant-owned tables — 25 direct-tenant tables, 3 platform/tenant-aware tables (`source`, `stored_object`, `source_registry_change`) and 20 child tables (including `document_kb`, `quarantine_record`, `approval_decision`, `approval_gate`, `evidence_item`, `gate_result`, `job_item`, `job_stage`, `workflow_step`, `embedding`, `index_version_chunk`, `source_version`, `source_page`, `snapshot*`, `actor_role`, `actor_capability`, `kb_access_grant`, `evidence_validation_record`). Missing/empty `app.tenant_id` returns no rows on every policy; platform rows also require an explicit tenant context for reads and are read-only to `rag_app`.
- `rag_app` privileges: `REVOKE ALL` on tables/sequences/functions, then `GRANT USAGE`, `SELECT` on all tables (tenant-scoped by RLS), targeted `INSERT/UPDATE` on business data tables only (no `DELETE` anywhere), `SELECT/INSERT/UPDATE` on outbox/proof tables. `rag_app` has **no write privileges** on role/capability/identity mappings, approval requests/decisions/gates, gate results, evidence bundles/items/validation records, audit anchors, or audit-event update/delete.
- No new dependencies; all SQL uses PostgreSQL 17 built-ins (including `sha256`). Migration chain runs `0001_core_schema` → `0002_security_hardening`.

## 3. Security fixes mapped to the eight review findings

1. **Tenant isolation:** `create_approval_request` now verifies `requested_by`, release candidate and evidence bundle tenant ownership; target resolution validates tenant ownership for every target, derives `quarantine_record` tenant from its document/version/job chain (ambiguous/missing rejected), validates tenant-scoped `source_registry_change.tenant_id`, and permits platform source changes only through explicit `scope='platform'` with no tenant. Cross-tenant references are rejected in Python and in database guards.
2. **RLS and privileges:** all tenant-owned direct/child/platform tables have fail-closed RLS policies; `rag_app` was reduced to read-only on security/identity tables and cannot modify role/capability mappings or approval/evidence/gate/anchor state; least-privilege grants are tested using `SET LOCAL ROLE rag_app`.
3. **Approval and gate enforcement:** direct inserts must start `pending`; binding fields are immutable; transitions are validated; `approved` requires DB-recomputed quorum, distinct approvers, required roles, separation of duties, used valid proof per approval decision, required pass gates (at least one gate for production/rollback/config/source changes) and valid target; `approval_gate` and `gate_result` updates/deletes are blocked; `approval_decision` deletes are blocked; decisions require a consumed proof matching decision/approver/tenant/purpose; evidence bundles require `validate_evidence_bundle` (non-empty resolvable items, record + item count match, item/validation records protected); quarantine release requires a validated evidence bundle plus validation record.
4. **AM-01 and approval binding:** quarantine, waiver, config-change and source-registry-change guards check `action_type`, `target_type`, `target_id`, `approval_id` link, tenant/platform scope, wall-clock expiry (`clock_timestamp()`), canonical digest consistency and material target snapshot; target rows must reference the actual approval request; platform source changes require explicit platform scope.
5. **Capabilities and reauthentication:** capability grants are filtered by scope matching the actual approval target (tenant, KB or source scope; unrelated scopes rejected); caller-supplied `reauthenticated_at` timestamps are removed from the decision path. `ReauthProofService` issues HMAC-SHA256 signed proofs bound to tenant, actor, session, approval purpose and a mandatory caller-supplied TTL; proofs are stored hashed, consumed atomically once, checked against actual time, and replay/expiry/wrong-session/wrong-actor/wrong-purpose are rejected. No Q-016 default policy or TTL is invented.
6. **Binding digest v2:** canonical JSON v2 includes binding version, action, target type/id, tenant, environment, candidate, evidence, `proposed_action` and normalized `target_snapshot`; config material fields (`config_key`, `scope_type`, `scope_id`, `old_digest`, `new_digest`, config version, environment) are covered. DB verifies `sha256(binding_canonical) = binding_digest`; target-content change invalidates via `invalidate_if_binding_changed` and blocks approval/application.
7. **Audit integrity:** `verify_audit_chain` compares the reconstructed chain with a trusted signed anchor, detects anchored-prefix/head mismatches and truncation, and reports `unanchored` vs `db_anchored` vs `anchored_external` (`externally_anchored` boolean). Anchor rows are immutable (update/delete triggers); external anchoring is not claimed for mutable DB anchors.
8. **Audit tenant safety:** event-id lookup is tenant-checked — reuse of another tenant's ID raises a generic error without returning that tenant's event; outbox enqueue/delivery rejects payload-vs-row tenant mismatches (Python and DB trigger).

## 4. Documented deviations from approved data-model revision 0.6

These are additive security-schema extensions, not silent changes to approved requirements/AC/AD/DM identifiers:
- `source_registry_change.scope` / `tenant_id` were added because revision 0.6 did not carry explicit tenant/platform ownership on that target; required to enforce tenant isolation and explicit platform scope. `source_registry_change_scope_check` is `NOT VALID` for compatibility with any pre-existing rows (fresh database has none); backfill/validation would be required on a non-empty upgrade.
- `approval_request.binding_version` / `binding_canonical` / `target_snapshot` and the v2 digest material fields extend the binding representation; v1 requests (none on a fresh Step 2 database) are not approvable and must be recreated with v2.
- `approval_decision.reauth_proof_id` plus the new `reauthentication_proof` and `evidence_validation_record` tables add proof/validation records not present in revision 0.6; the legacy `reauthenticated_at` column remains but is no longer trusted for authorization.
- `rag_app` no longer has write access to approval/evidence/gate/identity mappings; approval/evidence operations require a privileged connection/role. Step 3 must provision an explicit approval-writer/privileged service connection or seek approval for a dedicated least-privilege role; no role bypass is hidden.
- Platform-scoped source-registry approval governance remains Q-013 open; implementation supports explicit platform scope but does not invent a platform approver policy.

## 5. Tests and actual verification results

Unit tests (`tests/unit/test_step2_helpers.py`): binding digest deterministic/field-sensitive + detects `config_key`, `scope_type`, `scope_id`, `old_digest`, `new_digest`, tenant and proposed-action changes; audit canonical hash depends on previous hash/fields.

Integration tests (`tests/integration/test_step2_data_approval_audit.py`, 14 Step 2 tests + 2 existing Step 1 smoke tests):
- migration 0002 schema/policy presence; audit chain/outbox/anchors/unanchored-vs-db-vs-external and anchor immutability; audit truncation/anchor mismatch, cross-tenant event-ID reuse, outbox tenant mismatch (Python + DB trigger); approval quorum/SoD/capability/scope/wrong-session/replay/duplicate/binding/gates; failed gate, forged approval state/insert, binding field mutation, decision without proof, gate result update/delete/rebind, expired request; capability scope mismatch rejected then matching scope approved; cross-tenant requester/candidate/evidence/quarantine rejection; platform source-change explicit scope and foreign tenant-change rejection; bound-content change invalidates and blocks config application; validated-evidence positive path plus empty/invalid-ref/direct-validation/item-validation/validation-record tampering/delete rejection; quarantine release requiring validated evidence; waiver binding/active/expiry/duplicate-active guards; reauth proof expiry; RLS tenant isolation for direct/child/platform tables, missing-context fail-closed, cross-tenant RLS write denial, and `rag_app` privilege-escalation/forgery denials.

Final verification run — `scripts/run_checks.sh --integration` (run once after implementation):
- `ruff check`: All checks passed
- `ruff format --check`: 63 files already formatted
- `mypy`: Success — no issues found in 14 source files
- `pytest unit`: **8 passed**
- `pytest integration`: **16 passed**
- command exit code 0.

No packages installed; no Docker pruning/cleanup; no Git commits/pushes. Disk after final tests: **13 GiB free of 228 GiB (94% used)**. No project Compose containers left running; no cleanup performed.

## 6. Remaining risks / open items

- Local database signed anchors provide `db_anchored` verification only; external anchor storage/object-lock remains future work, and the code does not claim external truncation protection for mutable DB anchors.
- `rag_app` cannot perform approval/evidence writes; Step 3 must use a privileged service connection or an approved dedicated least-privilege approval-writer role. The Python approval engine remains callable by the privileged connection used in tests.
- `tenant_scope` still accepts a caller-supplied tenant identifier (Step 2 has no authenticated API/identity layer); Step 3 must derive it from the authenticated session, not from client input. RLS fails closed when context is absent.
- HMAC secret provisioning for `ReauthProofService` is injected by the caller; no default secret/config is stored in the project. Q-016 reauthentication window/policy defaults remain unresolved.
- Q-001..Q-016 remain unresolved (Q-017 resolved only via AM-01); platform source approval governance Q-013 remains open.
- No production external anchor store, retention/object-lock workflow, API/UI, ingestion/retrieval/answering, full domain tables, scheduled integrity job, or Steps 3–7 work is implemented.

## 7. Boundary and status

- **Done:** Step 2 core data layer plus security hardening migration 0002, tenant-safe audit, fail-closed approvals/guards, valid evidence bundles, RLS/least-privilege foundation, tests and report.
- **Not done:** Step 3 API foundation (separately authorised and reported in `docs/operations/2026-12-27-iter003-step3-api-identity-report.md`), Steps 4–7, production/external anchor/retention, UI. No Step 4–7 work started.
- **Status:** Step 2 **approved/completed** 2026-12-27 (owner approval recorded; revision 0.3). Step 1 approved 2026-12-27. Step 3 started only; Steps 4–7 remain unauthorised. Open questions Q-001..Q-016 remain unresolved.
