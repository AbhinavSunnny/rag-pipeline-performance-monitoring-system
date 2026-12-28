# ITER-002 Step 3 — API Contracts and Operational UI Views (revision 0.3 — approved 2026-12-27)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-002 — Architecture and Solution Design, Step 3 of the approved roadmap |
| Step scope | Roadmap item 3: "Define API contracts and operational UI views." Logical contracts for the Operational API and the Streamlit operational UI |
| Document status | **Approved — 2026-12-27** by the project owner: APIC-01..APIC-14 and UIV-01..UIV-11 approved (revision 0.3; no conditions stated); AM-01 applied in data model revision 0.6; Step 3 complete; Steps 4–5 approved; Step 6 in progress |
| Revision | 0.3 (2026-12-27) — AM-01 applied in data model revision 0.6: quarantine-release and verification-waiver paths and endpoints enabled in §3.3, §3.9, §4.5, §5.6; Q-017 resolved (§10 is now the record of the approved applied amendment); **approved 2026-12-27 by the project owner: APIC-01..APIC-14 and UIV-01..UIV-11 approved; revision content unchanged** |
| Basis | Approved ITER-001 requirements and acceptance criteria; approved Step 1 architecture (AD-01..AD-10); approved Step 2 data model revision 0.6 (DM-01..DM-16 approved 2026-12-27; amendment AM-01 approved and applied 2026-12-27); tracker open questions Q-001..Q-017 (Q-017 resolved) |
| Not in this step | Machine-readable OpenAPI/SDK files, framework and product selection (Step 4), visual design assets, implementation code, component-level FR/NFR design and AC verification mapping (Step 5) |

> This document defines **logical** request/response contracts and view behaviour. It does not choose libraries, frameworks or storage products. The only fixed technology constraint is the owner-approved frontend: **Streamlit**. All APIC-01..APIC-14 and UIV-01..UIV-11 decisions in §6 were approved by the project owner on 2026-12-27 and are the baseline contracts for Step 4. AM-01 was approved on 2026-12-27 and applied in data model revision 0.6; §10 records that applied amendment. Approved requirements, acceptance criteria, AD-01..AD-10 and DM-01..DM-16 remain unchanged.

## 1. Inputs, revision history and review corrections

Inputs reviewed: `docs/business_requirements.md` (FR-API-01..06, FR-UI-01..04, FR-QA-01..10, FR-QD-01..08, FR-KB-01..09, FR-SRC-01..12, FR-APPR-01..05, FR-ALERT-01..07, FR-INV-01..05, FR-QUAL-01..10, FR-ING-01..09, FR-STATE-01..05, FR-OBS-01..05, FR-OBS-30, FR-HEALTH-01..04, FR-PERF-01..05, FR-VER-01..04, FR-ROLL-01..05, FR-DEPVER-01..03, FR-SEC-01..04, FR-INT-01..06, FR-CICD-01..06, FR-REL-01..04, SEC-01..08, APR-01..08); `docs/acceptance_criteria.md` (AC-01..AC-26, AC-46..AC-64); Step 1 architecture (RA-API, RA-UI, RA-AUDIT, RP-OPS, AD-01..AD-10, TB-01..TB-07); Step 2 data model revision 0.5 (all entities, R-01..R-20, I-01..I-31, §18 approval-target resolution); tracker Q-001..Q-017.

| Revision | Change |
|---|---|
| 0.1 | Initial Step 3 draft (APIC-01..12, UIV-01..10) |
| 0.2 | Consolidated engineering review corrections F-01..F-23: approved role/capability terminology and legacy mapping; approval request/gate-binding/evidence-precondition contracts; reauthentication step-up contract; tenant source enablement, service identity and platform-source access rules; raw-content grant lifecycle; audit-write rule; requester approval visibility; upload/bulk/quota contract and 202-per-item semantics; error/partial-response contradictions fixed; §4 numbering fixed; session metadata; field names aligned to revision 0.5; missing endpoints added (evidence validate/get/items, verification waiver pending AM-01, config/source apply, alert rules, quality review, audit export, raw grants, roles/capabilities, document versions); APIC-13/APIC-14, UIV-11 added; AM-01 proposal for Q-017 (§10) |
| 0.3 | AM-01 approved 2026-12-27 and applied in data model revision 0.6: quarantine-release and verification-waiver approval paths enabled; §3.3/§3.9/§4.5/§5.6 updated; §10 records the applied amendment; Q-017 resolved; APIC/UIV still awaiting owner approval |
| Approval (2026-12-27) | Owner approved APIC-01..APIC-14 and UIV-01..UIV-11 (no conditions stated); revision 0.3 content unchanged; Step 3 approved and complete; Step 4 not started |

Corrections map to findings: F-01 (roles+caps, §2.1/§2.2, all §3/§5 access columns), F-02 (§4.3/§4.4, §3.10), F-03 (§4.5, §10), F-04 (§3.11, §4.2), F-05 (§3.1, §4.4), F-06 (§2, §3.3, §3.5), F-07 (§3.6, §3.10, §4.5), F-08 (§2), F-09 (§3.10, §5.1), F-10 (§4.2, §3.3), F-11/§4.6-§4.7, F-12 (§4.3–§4.6 renumbered), F-13 (§3.1), F-14 (§4.1), F-15 (APIC-10, §8), F-16 (new §3 rows), F-17 (§3.2), F-18 (UIV-09), F-19 (APIC-12, §3.12), F-20 (basis), F-21 (§7), F-22 (§3.6), F-23 (§3.2).

## 2. API conventions

| Topic | Contract rule |
|---|---|
| Style and base path | Resource-oriented JSON over HTTPS, base path `/api/v1`; `application/json` (uploads `multipart/form-data`); UTF-8; responses carry `X-Request-Id` and a schema version header (APIC-01) |
| Identity, tenancy and service auth | Caller identity, tenant, roles and capabilities come only from the authenticated session or bearer token, never from request parameters; every query is tenant-scoped; internal service callers authenticate with configured service identities (SEC-01); anonymous access to operational data is denied. Liveness/readiness probes (`GET /health`, `GET /ready`) return no operational data; every detailed health/operation read is authenticated |
| Roles and capabilities | Roles are the five predefined roles (tenant_admin, kb_admin, contributor, viewer, auditor); every action requires a named capability where one exists (from the capability catalogue) and role/scope checks at RA-API; KB reads are filtered by `kb_access_grant` and tenant (FR-API-06, FR-KB-07, AC-58). Legacy requirement names in FR-API-06/SEC-02 map per §2.1 |
| Capability codes used below | Proposed names for the configurable capability catalogue (owner approval required): `manage_kb`, `upload_document`, `manage_document`, `manage_quarantine`, `request_quarantine_release`, `view_operations`, `query_telemetry`, `sync_source`, `manage_sources`, `ask_question`, `review_claims`, `run_evaluation`, `manage_releases`, `execute_release`, `execute_rollback`, `verify_deployment`, `request_verification_waiver`, `approve.production_release`, `approve.rollback`, `approve.config_change`, `approve.source_registry_change`, `approve.alert_suppression`, `approve.raw_content_access`, `approve.deletion_purge`, `manage_alerts`, `manage_incidents`, `manage_configuration`, `manage_baselines`, `manage_retention_policy`, `manage_roles_capabilities`, `manage_approval_gates`, `export.evidence`, `view_audit`, `view_raw_content`, `manage_evidence` |
| Consequential actions | Endpoints that promote, roll back, delete, bulk re-index, change configuration (KB config, alert rules, retention, thresholds), suppress/extend alerts, enable/disable a source, release quarantine, export raw content or grant/waive verification require `approval_id` pointing to an approved `approval_request` bound to action, target, environment and candidate; server re-verifies binding, gates, quorum, expiry and invalidation; no API, query parameter or service credential can bypass, auto-approve or substitute automated checks; decisions require a validated evidence bundle where the action requires evidence (FR-APPR-01..03, AC-20, I-06, I-23, I-30, R-19, R-20) |
| Audit logging | Every mutating endpoint writes an `audit_event` (actor, action, object, before/after refs, version ids, approval id, correlation id, outcome) in the same transaction as the change, or via `audit_outbox` for cross-store/async work (DM-15, SEC-03/05). Rejected and unauthorised mutation attempts are audited; reads of raw content and exports are audited. Audit records are append-only and read-only via API |
| Validation and errors | Fail fast on invalid/missing input with a stable code, field-level details and correlation id; no stack traces or secrets in responses (FR-API-02, FR-ING-08, SEC-04) |
| Error envelope | `{"error": {"code": "...", "message": "...", "details": [{"field": "...", "reason": "..."}], "correlation_id": "..."}}`; status mapping §4.6 |
| Abstention is not an error | ABSTAINED is a `200` response of `POST /questions` with `status="abstained"` and a reason code (FR-QA-04, AC-48) |
| Idempotency | Every create/submit/retry endpoint accepts `Idempotency-Key`; server stores `idempotency_record` keyed by tenant, scope and key; same key + same payload returns the stored result; same key + different payload returns `409 idempotency_conflict`; retries create no duplicate jobs, documents, chunks, embeddings, memberships or answers (FR-ING-05, AC-10, I-18) |
| Long-running work | Uploads/ingestion, source sync, evaluation, release execution and rollback return `202 Accepted` with `job_id`, `workflow_id` and status URL; clients poll the job/approval resource (APIC-02; interval a Step 4 choice) |
| Pagination and limits | Cursor pagination: `limit` (default 50, max 200) and `cursor`; responses carry `next_cursor`; collections require bounded time ranges where noted; body/size limits return `413 payload_too_large` (SEC-08, APIC-03) |
| Concurrency | Mutable operational records (alert state, annotations, incident updates, draft records) accept `If-Match` (ETag) or explicit `version`; conflicts return `409 stale_version`; approval decisions are append-only and idempotent by approver and request |
| Time and identifiers | Timestamps RFC 3339 UTC (`Z`); IDs opaque strings from the data model |
| Versioning | `/api/v1` prefix; additive changes preferred; breaking changes require a new major path and deprecation notice (FR-API-01) |
| Rate limiting | Per-identity rate limits; `429` with `Retry-After`; rejected attempts still audited (SEC-08) |
| Partial/degraded responses | Overview/telemetry/status endpoints return `200` with `{data, degraded: true, gaps:[...]}` when only some data is available; `503 telemetry_unavailable` is used only when no response can be constructed; zero is never substituted for missing data (REL-06) |
| Export formats | JSON default; incident evidence exports as redacted bundle recorded in `evidence_export` (FR-INV-04, AC-24) |

### 2.1 Legacy role names in approved requirements → five-role + capability model (OD-02)

| Term in FR-API-06 / SEC-02 | Approved interpretation (OD-02, DM-02) |
|---|---|
| viewer | viewer role (read-only, scoped) |
| operator | no operator role; operational capabilities (`sync_source`, `run_evaluation`, `verify_deployment`, `manage_alerts`, `manage_incidents`, `manage_configuration`, `manage_baselines`) granted through role_capability or actor_capability |
| approver | no approver role; `approve.<action>` capabilities subject to approval policy, quorum and separation of duties |
| admin | tenant_admin or kb_admin role plus governance capabilities (`manage_kb`, `manage_sources`, `manage_retention_policy`, `manage_roles_capabilities`) |
| auditor | auditor role with read-only audit/evidence scope (`view_audit`, `export.evidence`) |

This mapping records how the approved requirements' role names are realised without adding predefined roles; no requirement wording is changed.

## 3. Endpoint catalogue

Access shorthand: **A** authenticated; **C:<capability>** requires the named capability (and a covering role/scope); **R:<role>** role-restricted; **KB** KB-scope filtered; **T** tenant-scoped; **Approval** requires `approval_id` per §4.5.

### 3.1 Session and identity

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /me` | Identity, tenant, roles, capabilities, authorised KBs, session metadata (`idle_timeout_seconds`, `absolute_expires_at`, `warning_before_seconds`) | A | FR-API-06, FR-UI-04 |
| `POST /session/reauthenticate` | Step-up credential assertion per configured IdP adapter; response `{step_up_id, reauthenticated_at, expires_at}`; `step_up_id` bound to session and decision purpose | A | FR-UI-04, FR-APPR-04 |
| `POST /session/logout` | End session | A | SEC-01 |

### 3.2 Operations overview, health and telemetry

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /health`, `GET /ready` | Minimal liveness/readiness only; no operational data | Unauthenticated probe permitted | FR-HEALTH-01..04, SEC-01 |
| `GET /health/details` | Detailed dependency health and status | C:view_operations | FR-HEALTH-01..04 |
| `GET /operations/overview` | Tenant-scoped service health, SLO burn, per-stage latency, quality trends, active alerts, release status, incident list; `environment` filter; partial payload with `degraded`/`gaps` (§4.7) | C:view_operations, T | FR-API-03, FR-PERF-01..05, AC-01 |
| `GET /metrics/query` | Metrics by name/labels/time range, tenant-scoped | C:query_telemetry or R:auditor, T | FR-OBS-04 |
| `GET /telemetry/gaps` | Gap records for service/signal/time range; no-data explicit | C:query_telemetry, T | REL-06, AC-63 |
| `GET /slo/status` | SLO burn and baseline comparisons | C:view_operations, T | FR-PERF-03, AC-05 |
| `GET /logs/query`, `GET /traces/{trace_id}` | Redacted log/trace lookup by correlation id, time, stage; tenant-scoped | C:query_telemetry, T | FR-OBS-02..04, SEC-04 |

### 3.3 Knowledge bases, documents, sources enablement and lifecycle

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /knowledge-bases`, `POST /knowledge-bases` | List/create KB with classification, scope, config references | C:manage_kb + R:kb_admin/tenant_admin, T | FR-KB-01, FR-API-01 |
| `GET /knowledge-bases/{kb_id}`, `PATCH /knowledge-bases/{kb_id}` | View/update KB metadata, access grants, config references; config changes require approval | KB; update C:manage_kb (+ Approval for config) | FR-KB-01, FR-KB-09 |
| `GET /knowledge-bases/{kb_id}/sources`, `PUT /knowledge-bases/{kb_id}/sources/{source_id}` | Tenant source enablement binding to a KB (`tenant_source_enablement`); platform shared sources visible through `source_access_grant`, tenant-private sources only in their tenant | C:manage_kb, KB | FR-SRC-01, FR-SRC-07, AC-58/AC-59 |
| `GET /knowledge-bases/{kb_id}/quota` | Declared and current quota usage (file size, document count, total storage) | KB read | FR-KB-08 |
| `GET /knowledge-bases/{kb_id}/documents` | List documents with lifecycle state and filters | KB | FR-KB-06 |
| `POST /knowledge-bases/{kb_id}/documents` | Upload one or more files (`files[]`) or submit references; 202 with per-item `{item_id, filename, state, reason_code}`; `Idempotency-Key` (§4.2) | C:upload_document, KB | FR-ING-01..02, FR-KB-02/08 |
| `GET /documents/{doc_id}` | Metadata, current version, classification, KB memberships, provenance | KB | FR-KB-06 |
| `GET /documents/{doc_id}/versions`, `GET /documents/{doc_id}/versions/{version}` | Immutable versions and original/extracted representation references | KB | FR-KB-04..05, OD-05 |
| `POST /documents/{doc_id}/versions` | Replace with new version (multipart); prior version retained | C:upload_document, KB | FR-KB-06, FR-ING-04 |
| `PATCH /documents/{doc_id}` | Edit allowed metadata; classification/config changes validated | C:manage_document, KB | FR-KB-06 |
| `POST /documents/{doc_id}/archive`, `POST /documents/{doc_id}/restore` | Lifecycle transitions with reason; audited | C:manage_document, KB | FR-KB-06 |
| `DELETE /documents/{doc_id}` | Soft delete; APR-05 approval and `approval_id` recorded | C:manage_document + Approval | FR-KB-06, AC-57 |
| `POST /documents/{doc_id}/reindex` | New index version; bulk/corpus re-index requires APR-05 approval | C:manage_document (+ Approval for bulk) | FR-KB-05, AC-57 |
| `GET /documents/{doc_id}/chunks` | Chunk metadata (offsets, hash, page/section); chunk text returned under KB scope (citations expose snippets); raw prompt/response content is separate (§3.6, APR-06) | KB | FR-KB-04, FR-QA-05 |
| `GET /documents/{doc_id}/lifecycle-events` | Transition history with actor and reason | KB | FR-KB-06, FR-STATE-05 |
| `GET /quarantine` | List quarantined items with reason and state | C:manage_quarantine/KB | FR-ING-07, AC-57 |
| `POST /quarantine/{id}/release` | Release into index; requires approved APR-07 request targeting `quarantine_record` (AM-01 applied in data model revision 0.6) | C:request_quarantine_release + Approval | FR-ING-07, AC-57 |

### 3.4 Ingestion jobs, stages and workflows

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /jobs`, `GET /jobs/{job_id}` | Job state (workflow_run), type, timestamps, error code | C:view_operations or KB | FR-ING-03, FR-STATE-01 |
| `GET /jobs/{job_id}/stages` | Per-item stage checkpoints: stage, status, attempt, inputs/outputs references, error | C:view_operations or KB | FR-STATE-02, AC-11 |
| `POST /jobs/{job_id}/resume` | Resume from last succeeded stage; `Idempotency-Key`; reuses completed outputs | C:manage_document | FR-STATE-02, AC-11 |
| `POST /ingestion-runs/{id}/reconcile` | Run or retrieve reconciliation record | C:manage_document | FR-STATE-03, AC-12 |
| `GET /dead-letters`, `POST /dead-letters/{id}/resolve` | Permanently failed items and manual disposition | C:manage_document | FR-STATE-04 |

### 3.5 Preloaded sources, snapshots and registry

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /sources`, `GET /sources/{source_id}` | Registry view: scope, licence, version, status, last/next check, tenant enablement; platform catalogue visible per `source_access_grant`; tenant-private sources tenant-only | C:view_operations or KB, T | FR-SRC-01, FR-SRC-07 |
| `POST /sources/{source_id}/sync` | Trigger version-pinned sync; 202 with job id | C:sync_source | FR-SRC-05 |
| `GET /sources/{source_id}/snapshots`, `GET /snapshots/{id}` | Snapshot manifest and immutable page list; shared platform snapshots read-only to entitled tenants | KB, T | FR-SRC-02, AC-62 |
| `GET /snapshots/{id}/diff` | Page-level diff vs previous snapshot | KB, T | FR-SRC-05, AC-62 |
| `GET /sources/{source_id}/status`, `GET /source-status-events` | Status history, last error, staleness; Operations Console feed | KB, T | FR-SRC-07, FR-SRC-12 |
| `PATCH /sources/{source_id}` | Enabling/disabling, version-boundary or licence change; requires registry change approval | C:manage_sources + Approval | FR-SRC-09..11, AC-59 |
| `POST /source-registry-changes`, `GET /source-registry-changes`, `GET /source-registry-changes/{id}` | Create/list/view registry change records with approval target | C:manage_sources; read KB/T | FR-SRC-11, AC-59 |
| `POST /source-registry-changes/{id}/apply` | Apply an approved registry change; `state='applied'` only from approved request | C:manage_sources + Approval | FR-SRC-09..11, AC-59 |

### 3.6 Grounded questions, answers, citations, claims and review

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `POST /questions` | Ask against bounded KB scope; answered or abstained contract (§4.1) | C:ask_question, KB | FR-QA-01..10, FR-SRC-06 |
| `GET /questions/{request_id}`, `GET /answers/{answer_id}` | Request trace, attempts, final decision, answer, claims, citations | KB | FR-QA-10, AC-55 |
| `GET /answers/{answer_id}/raw` | Raw prompt/response content; requires active `raw_content_grant` covering the answer/request; access audited | C:view_raw_content + active APR-06 grant | APR-06, SEC-04 |
| `POST /answers/{answer_id}/flags` | Flag answer into human review queue | A, KB | FR-QA-10, FR-QUAL-05 |
| `GET /citations/{citation_id}` | Resolve citation: doc/source/version/chunk/offsets/snippet/licence | KB | FR-QA-05, FR-SRC-04, AC-61 |
| `GET /answers/{answer_id}/claims` | Claim-level verdicts and linked evidence | KB | FR-QA-06, AC-52 |
| `POST /claims/{claim_id}/reviews` | Human claim-level audit verdict | C:review_claims | FR-QUAL-10 |
| `GET /quality-review/samples`, `POST /quality-review/samples/{id}/verdict` | Sampled live-traffic review queue and reviewer verdict | C:review_claims | FR-QUAL-05, AC-02/AC-16 |

### 3.7 Question discovery

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /knowledge-bases/{kb_id}/suggestions` | KB-level suggestions with evidence and stale state | KB | FR-QD-01, FR-QD-07 |
| `GET /documents/{doc_id}/suggestions` | Document-level suggestions bound to a document version | KB | FR-QD-01 |
| `POST /suggestions/{suggestion_id}/ask` | Submit suggested question through the same answering path (origin=suggestion) | C:ask_question, KB | FR-QD-03, FR-QA-01 |
| `GET /jobs?job_type=suggestion_generation` | Generation-run status, counts, failures | C:view_operations | FR-QD-08 |

### 3.8 Evaluation, versions and gates

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /evaluation-datasets` | List evaluation datasets (evaluation classification only) | A, T | FR-QUAL-01, AC-64 |
| `POST /evaluation-datasets` | Create evaluation dataset | C:run_evaluation | FR-QUAL-01, AC-64 |
| `POST /evaluations` | Start run against exact `index_version_id`; `read_only_production_index` allowed; 202 job | C:run_evaluation, T | FR-QUAL-04, AC-16, OD-21 |
| `GET /evaluations/{eval_run_id}`, `.../results`, `.../report` | Run detail, per-case results, report artifact | A, T | FR-QUAL-02..08, AC-16 |
| `GET /artifacts`, `GET /artifacts/{artifact_id}`, `GET /artifact-diffs` | Version registry and version diff with impact summary | A | FR-VER-01..04, AC-17 |
| `GET /gates`, `POST /gates/{gate_id}/rerun` | Automated gate results; rerun uses evaluation path | C:run_evaluation | FR-CICD-01..06, AC-18 |

### 3.9 Releases, deployments, rollbacks and waivers

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /release-candidates`, `POST /release-candidates` | Create/list immutable version bundles | C:manage_releases | FR-VER-03 |
| `POST /releases` | Promote candidate to environment/stage; requires approved `approval_request` (production and controlled stages) | C:execute_release + Approval | FR-REL-01..03, AC-18, AC-20 |
| `GET /releases`, `GET /releases/{release_id}` | Release state, pinned versions, gates, approval, deployment events | A | FR-REL-01..04 |
| `POST /releases/{release_id}/verify` | Trigger post-deployment verification (health, smoke, error, latency, quality smoke) | C:verify_deployment | FR-DEPVER-01..03 |
| `POST /rollbacks` | Roll back to known-good release; dual-control approval; 202; verification before `verified` | C:execute_rollback + Approval | FR-ROLL-01..05, AC-19 |
| `GET /rollbacks/{rollback_id}` | Rollback state, measured duration, verification vs baseline, failure incident | A | FR-ROLL-02..05, AC-19 |
| `POST /verification-waivers`, `GET /verification-waivers/{id}` | Request/get time-bound waiver of a failed deployment verification check; requires approved APR-08 request (AM-01 applied in data model revision 0.6) | C:request_verification_waiver + Approval | FR-DEPVER-02, APR-08, AC-18/AC-20 |

### 3.10 Approvals, configuration, retention and governance

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /approvals` | Queue/history; requester sees own requests; filters state/action/target/environment/due | A (own) or C:approve.<action> or R:auditor/R:tenant_admin | FR-API-04, FR-APPR-05, AC-20 |
| `POST /approvals` | Create approval request (schema §4.3) | A + capability for the requested action | FR-APPR-01..03 |
| `GET /approvals/{approval_id}` | Binding, gates, evidence state, decisions, quorum, expiry | Requester, approver capability, R:auditor | FR-APPR-02/04 |
| `POST /approvals/{approval_id}/gates` | Bind verified `gate_result` ids to the request; only pass/fail results accepted; cannot bypass gate evaluation | C:manage_approval_gates (service) | FR-APPR-01/02, FR-CICD-04 |
| `GET /approvals/{approval_id}/evidence` | Inline evidence bundle with items, digests, validation state, redaction version | Requester/approver/auditor, evidence scope | FR-APPR-04, AC-24 |
| `POST /approvals/{approval_id}/decisions` | Approve/reject with rationale and `step_up_id`; server checks quorum, SoD, reauth, gates, evidence, binding (§4.4) | C:approve.<action> + reauth | FR-APPR-04, AC-20 |
| `POST /approvals/{approval_id}/withdraw` | Withdraw before execution; requester ownership checked; reason recorded | Requester (ownership) | FR-APPR-05 |
| `POST /config-changes`, `GET /config-changes/{change_id}`, `POST /config-changes/{change_id}/apply` | Create/view config change (old/new digest, effective time); apply only with approved APR-03 request | C:manage_configuration + Approval | FR-SEC-03, AC-21 |
| `GET /retention-policies`, `PUT /retention-policies/{policy_id}` | Read/update retention policy; update via approved config change | C:manage_retention_policy | SEC-06, AC-21 |
| `GET /alert-rules`, `POST /alert-rules`, `PATCH /alert-rules/{rule_id}` | Detection rules and thresholds; changes require approved config change (APR-03) | C:manage_alerts (+ Approval on change) | FR-ALERT-01, FR-SEC-03 |
| `GET /baselines`, `POST /baselines` | Approved performance/quality baselines | C:manage_baselines | FR-PERF-03, AC-05 |
| `POST /raw-content-grants`, `GET /raw-content-grants/{grant_id}`, `POST /raw-content-grants/{grant_id}/revoke` | Request/view/revoke time-boxed raw-content access (APR-06; approval target `raw_content_grant`) | C:approve.raw_content_access or requester + Approval | APR-06, SEC-04 |
| `GET /roles`, `GET /capabilities`, `POST /actor-roles`, `DELETE /actor-roles/{id}`, `POST /actor-capabilities`, `POST /role-capabilities` | Role and capability administration; changes audited | C:manage_roles_capabilities | SEC-02, FR-API-06 |
| `GET /integrity-checks`, `GET /integrity-findings` | Integrity job results/findings | C:view_operations or R:auditor | OD-24 |

### 3.11 Alerts, suppression, incidents and evidence

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /alerts`, `GET /alerts/{alert_id}` | Alerts with required content (severity, service, versions, metric vs baseline, window, runbook) | A | FR-ALERT-01..02, AC-23 |
| `POST /alerts/{alert_id}/transitions` | Acknowledge/investigate/resolve/close with note, owner, timestamp | C:manage_alerts | FR-ALERT-04 |
| `POST /alerts/{alert_id}/dispositions` | TP/FP/benign with cause | C:manage_alerts | FR-ALERT-07, AC-13/14 |
| `POST /alert-suppressions` | Request time-boxed suppression (justification, scope, starts_at, expires_at NOT NULL); APR-04 approval; auto-expiry | C:approve.alert_suppression + Approval | FR-ALERT-03, AC-25 |
| `POST /alert-suppressions/{id}/extend` | Extend with new expiry; requires fresh APR-04 approval; audited | C:approve.alert_suppression + Approval | FR-ALERT-03, AC-25 |
| `POST /alert-suppressions/{id}/revoke` | End suppression early with reason | C:manage_alerts | FR-ALERT-03 |
| `GET /incidents`, `POST /incidents` | List/create incidents (origin alert_triggered, manually_reported, system_detected) | A / C:manage_incidents | FR-INV-01 |
| `GET /incidents/{incident_id}` | Record with links, affected services/versions, impact, root cause, annotations | A | FR-INV-01..04 |
| `POST /incidents/{incident_id}/annotations`, `POST /incidents/{incident_id}/corrective-actions` | Findings, root cause, contributing factors, impact, follow-ups | C:manage_incidents | FR-INV-04 |
| `POST /incidents/{incident_id}/evidence-bundles` | Create evidence bundle from permitted validated references | C:manage_evidence | FR-INV-02, AC-24 |
| `GET /evidence-bundles/{bundle_id}` | Bundle items, digests, completeness state, redaction policy | C:manage_evidence or approver/auditor, scope | FR-INV-02, AC-24 |
| `POST /evidence-bundles/{bundle_id}/items` | Add validated references to a pending bundle | C:manage_evidence | FR-INV-02 |
| `POST /evidence-bundles/{bundle_id}/validate` | Validate completeness and references; sets `completeness_state` (`pending/incomplete/validated`) with report | C:manage_evidence | FR-INV-02, AC-24 |
| `POST /evidence-bundles/{bundle_id}/export` | Export only when validated; redaction policy applied; records `evidence_export`; approval required when raw content | C:export.evidence (+ Approval for raw) | FR-INV-04, AC-24 |

### 3.12 Audit and verification

| Method and path | Purpose | Access | FR |
|---|---|---|---|
| `GET /audit/events` | Query append-only events by actor, action, object, approval, correlation id, time range; cursor paginated | C:view_audit or R:auditor/R:tenant_admin | FR-API-01, SEC-03/05 |
| `GET /audit/events/{event_id}` | Event with before/after refs, version ids, approval id, chain sequence | C:view_audit or R:auditor | SEC-05 |
| `GET /audit/verifications`, `GET /audit/anchors` | Chain verification runs and head anchors; mismatch status | C:view_audit or R:auditor | SEC-03, OD-18 |
| `GET /audit/export` | Export filtered audit records with chain metadata; redaction applied; raw payload requires approval | C:export.evidence (+ Approval for raw) | SEC-03/05, AC-24 |

## 4. Core request/response contracts

### 4.1 `POST /questions` — grounded answering contract (FR-QA-01, AC-46/48/55)

Request: `question` (string, 1..configured max), `kb_scope` (non-empty array of KB ids; all must be `data_classification='production'` and readable by caller), optional `client_request_id`, optional `Idempotency-Key` header; identity from session.

Scope validation: malformed/unknown KB id → `422 unknown_kb`; existing KB outside the caller's authorisation → `403 forbidden_scope`; empty scope or evaluation/test KB scope → `422 invalid_scope`; no partial answering when any requested KB is unauthorised.

Response (200) core fields:

| Field | Type | Rule |
|---|---|---|
| `request_id`, `answer_id`, `trace_id` | string | Opaque ids; trace propagated across stages |
| `status` | enum | `answered` or `abstained`; abstention is 200, never an error |
| `answer_text` | string | Answered: the grounded answer. Abstained: guidance stating what is missing and what would help; never speculative (FR-QA-04) |
| `citations` | array | Answered: ≥ 1 validated citation with `citation_id`, `doc_id`, `doc_version_id`, `chunk_id`, `char_start`, `char_end`, `snippet`, `title`, `source` block (`source_id` or upload marker, `source_version_label`, `canonical_url`, `licence_spdx`), `validation_status="valid"`; empty when abstained |
| `evidence_set` | object | Approved fields from `sufficiency_decision`/`retrieval_attempt`: `retrieval_attempt_id`, `decision_id`, `config_version_id`, `top_score`, `coverage_score`, `thresholds_snapshot`, `chunk_ids`; full evidence limited to authorised roles |
| `reason_code` | enum nullable | Required when abstained: `out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question` |
| `grounding` | object | `groundedness_score`, `conflict_detected`, `premise_verdict`, `claims_checked` (projection of `answer`/`answer_claim`) |
| `versions` | object | `model_version_id`, `prompt_version_id`, `index_version_id`, `retrieval_config_version_id` |
| `created_at` | timestamp | RFC 3339 UTC |

Errors: invalid body 422 `validation_error`; empty question 422 `missing_field`; provider unavailable 503 `provider_unavailable` with `Retry-After` and no ungrounded answer; rate limited 429. Conflicts answered with both sides cited or abstained `contradictory_evidence`; pretrained-only answers never returned (FR-QA-02/07, AC-49).

### 4.2 `POST /knowledge-bases/{kb_id}/documents` — upload contract (FR-KB-02, FR-KB-08)

Multipart: `files[]` (one or more; batch bounded by configured quota), `title`, `doc_type`, `metadata` (object), `version_label`; `Idempotency-Key` header. The whole request is validated first: malformed request or missing required fields → `422`; batch exceeds quota → `413` `quota_exceeded` with details; otherwise `202` with `job_id`, `workflow_id`, `items[]` where each item is `{item_id, filename, state, reason_code?}` and invalid individual files are `rejected`/`quarantined` items, not a whole-request `422` (FR-ING-08, FR-KB-02). `GET /jobs/{job_id}/stages` reports stages validation, extraction, chunking, embedding, index_construction, index_validation_activation with attempts and errors (FR-STATE-02, AC-11). Bulk limit and per-KB quotas follow FR-KB-08 and are exposed by `GET /knowledge-bases/{kb_id}/quota`.

### 4.3 Approval request and gate-binding contract (FR-APPR-01..03, AC-20)

`POST /approvals` body fields:

| Field | Required | Rule |
|---|---|---|
| `action_type` | yes | One of the approved `approval_request.action_type` values; `quarantine_release` and `verification_waiver` are approved via AM-01 (data model revision 0.6) |
| `target_type`, `target_id` | yes | Closed list from data model §18; target must exist before approval (§18 creation-order rule) |
| `environment` | for release/rollback/waiver | Deployment environment value |
| `release_candidate_id` | for release | Must match target release/candidate |
| `proposed_action`, `risk_summary` | yes | Text/JSON summary of the exact change; bound into `binding_digest` |
| `evidence_bundle_id` | where the action requires evidence (release, rollback, quarantine release, raw access, waiver) | Bundle must exist; must reach `validated` before any decision |
| `gate_ids[]` | where automated gates apply | Bound via `POST /approvals/{id}/gates`; only existing `gate_result` rows |
| `required_approvals`, `required_roles` | policy-derived | Defaults from `approval_policy_version` (Q-016); server may not lower them |
| `expires_at` | yes | Mandatory; expiry means no action |

`POST /approvals/{approval_id}/gates` body `{gate_ids:[...]}` binds gate results to a pending request (approval_gate); a failed gate remains visible and blocks approval; gates cannot be removed or downgraded by a caller. Server-side checks on decisions (§4.4) include: every bound gate passes; evidence bundle is `validated` where required; binding digest matches; request not expired/invalidated; quorum count and distinct roles satisfied; approver scope covers target/environment; caller is not requester.

### 4.4 Approval decision contract (FR-APPR-02/04, AC-20)

`POST /approvals/{approval_id}/decisions` body: `decision` (`approve` or `reject`), `rationale` (required for both), `step_up_id` (opaque server-issued assertion from `POST /session/reauthenticate`, bound to session and approval purpose), `Idempotency-Key`. The client never submits a timestamp as proof; the server resolves `step_up_id` to a fresh `reauthenticated_at` and records it in `approval_decision` (timestamps from the auth service). If the step-up is missing/expired: `401 step_up_required` / `401 step_up_expired`; if the session itself is not authenticated: `401 unauthenticated`.

Server checks: state pending and not expired; caller holds required capability/role and scope; caller is not requester; all bound gates pass; evidence bundle validated where required; binding digest unchanged; quorum count/roles. Success records decision and recomputes request state; `approved` requires `count(distinct approver_id where decision='approve') ≥ required_approvals` and every required role represented, otherwise `pending`. Failures return stable codes (§4.6).

### 4.5 Consequential action binding table (approval_id required)

| Endpoint / action | Approval action_type | Target entity / target_type | Requirements |
|---|---|---|---|
| `POST /releases` (production/controlled) | `production_release` | release / `release` | Gates pass; evidence bundle; dual control where policy requires; environment bound |
| `POST /rollbacks` | `rollback` | rollback_record / `rollback_record` | Known-good target; dual control; verification before `verified`; key `approval_id` |
| `POST /config-changes/{id}/apply`, KB config, alert-rule and retention changes | `config_change` | config_change / `config_change` | Old/new digest bound; applied only with approved request (R-19); includes alert rules, thresholds, retention |
| `PATCH /sources/{id}`, `POST /source-registry-changes`, `.../apply` | `source_registry_change` or `corpus_change` | source_registry_change / `source_registry_change` | FR-SRC-09..11, AC-59; applied only after approval (R-20) |
| `POST /alert-suppressions`, `.../{id}/extend` | `alert_suppression` | alert_suppression / `alert_suppression` | APR-04; mandatory expiry; auto-restore; extension re-approved |
| `DELETE /documents/{id}`, bulk re-index | `deletion_purge` | document / `document` | APR-05; impact assessment; tombstone |
| `POST /raw-content-grants`, raw access/export | `raw_content_access` | raw_content_grant / `raw_content_grant` | APR-06; grant active only after approval; time-boxed; access audited |
| `POST /quarantine/{id}/release` | `quarantine_release` (AM-01 applied, data model revision 0.6) | quarantine_record / `quarantine_record` | APR-07; reason and validation evidence recorded; `quarantine_record.state='released'` only under approved request (R-21, I-32) |
| `POST /verification-waivers` | `verification_waiver` (AM-01 applied, data model revision 0.6) | verification_waiver / `verification_waiver` | APR-08; rationale and mandatory expiry; one active waiver per release/check; promotion after failed verification requires active waiver or approved rollback (R-21, I-32) |

A caller supplies `approval_id` only by reference; the server never creates, extends, waives or invalidates an approval implicitly. Executing endpoints recompute the binding digest over action, target, environment and candidate; mismatch returns `409 binding_mismatch`, marks the request `invalidated`, and performs no action (FR-APPR, I-06, I-23, I-30).

### 4.6 Error codes and HTTP mapping

| HTTP | Codes | Notes |
|---|---|---|
| 400 | `malformed_request` | Unparseable JSON or missing protocol header |
| 401 | `unauthenticated`, `step_up_required`, `step_up_expired` | Missing session/token or missing/expired step-up assertion |
| 403 | `forbidden_scope`, `insufficient_capability`, `self_approval_forbidden` | KB not granted; capability/scope missing; SoD violation |
| 404 | `not_found` | Unknown id or object outside caller scope (existence not disclosed) |
| 409 | `idempotency_conflict`, `stale_version`, `approval_required`, `approval_not_pending`, `approval_expired`, `binding_mismatch`, `gate_not_passed`, `evidence_not_ready`, `waiver_required` | Conflict/approval states; `waiver_required` for promotion after failed verification without active waiver (AM-01) |
| 413 | `payload_too_large`, `quota_exceeded` | Upload size / KB quota (FR-KB-08) |
| 422 | `validation_error`, `missing_field`, `unknown_kb`, `invalid_scope`, `unsupported_type` | Field-level details in `details[]` (FR-API-02, FR-ING-08) |
| 429 | `rate_limited` | `Retry-After` header (SEC-08) |
| 500 | `internal_error` | No secrets or stack traces |
| 503 | `provider_unavailable`, `dependency_degraded` | Only when no response payload can be constructed; partial responses are 200 (§4.7) |

### 4.7 Partial and degraded responses (AC-63, REL-06)

Operations overview, telemetry and SLO endpoints return `200` with `{data, degraded: true, gaps:[{subject_type, subject_id, signal, gap_start, gap_end, reason}]}` when some source is missing/unavailable; a missing signal is never zero. `503` is reserved for total failure to build a response. UI renders the partial banner from `degraded/gaps`.

## 5. Operational UI views (Streamlit)

### 5.1 View map

Roles are exact role codes plus capabilities; "own" means requester-owned records. Views count: 17.

| View | Primary content | Read access | Key actions (API contract) | FR |
|---|---|---|---|---|
| Overview / Health | Service health, SLO/burn, per-stage latency, quality trends, active alerts, release status, incident list, gap banner | A with `view_operations`; T | Drill into service/alert/incident | FR-API-03, FR-PERF |
| Knowledge Bases | KB list, classification, owner, scope, counts, config versions, enabled sources | KB-scoped | Create/edit KB (C:manage_kb, approval for config) | FR-KB-01, FR-KB-09 |
| Documents & Upload | Upload (single/bulk) drop zone, per-file state, validation reasons, retry, filters, quota usage | contributor/KB write (`upload_document`) | Upload, retry, archive, re-index (approval), delete (approval) | FR-KB-02..08 |
| Document detail | Metadata, versions, chunks summary, provenance, lifecycle, citations | KB-scoped | Replace version, re-index, archive/restore, release quarantine | FR-KB-04..06, FR-SRC-04 |
| Ask | Question box, authorised KB selector, answer/abstention panel, citations, evidence, flag, versions | KB-scoped | Ask, flag answer, open citation | FR-QA-01..10, FR-API-05 |
| Answer detail | Claims, per-claim evidence, validation results, attempts, versions, review verdicts | KB-scoped/auditor | Claim review (`review_claims`), quality verdict | FR-QA-06/10, FR-QUAL-10 |
| Suggestions | Suggestion cards with evidence, confidence, stale badge, "Ask this" | KB-scoped | Ask suggestion, open evidence | FR-QD-01..07 |
| Quality review | Sampled live-traffic review queue, flags, claim-review tasks | C:review_claims | Verdict, open claim | FR-QUAL-05, FR-QUAL-10 |
| Sources | Source cards: status, version, licence, last/next check, staleness, last error; tenant enablement; sync; snapshot diff | A with `view_operations`/KB, T | Sync, request change (approval), tenant enable/disable, diff | FR-SRC-01..12 |
| Evaluations | Datasets, runs, per-case results, reports, gate outcome, baselines | A with `view_operations` | Create dataset, start run, open report | FR-QUAL-01..10 |
| Releases & Deployments | Candidates, pinned versions, gate checklist, deploy status, verification results, rollback | A with `view_operations` | Request promotion/rollback (approval), verify | FR-REL, FR-DEPVER, FR-ROLL |
| Approvals queue | Pending/history list with due countdown, target summary, risk, gate summary; requester's own requests | Approver capability, requester (own), auditor | Approve/reject (reauth, rationale), withdraw (own), open request | FR-API-04, FR-APPR-01..05 |
| Approval detail | Binding summary, evidence bundle inline, gate results, quorum tracker, decisions, expiry | Approver, requester (own), auditor | Decision, withdraw (own), view evidence | FR-APPR-02/04, AC-20 |
| Alerts | Alert table (severity, service, version, metric vs baseline, window, state, runbook); suppression manager | A | Ack, investigate, resolve, disposition, request/extend suppression (approval), revoke | FR-ALERT-01..07 |
| Incidents | Incident list; detail: timeline, affected services, annotations, corrective actions, evidence bundles | A / auditor | Annotate, add action, build/validate/export evidence (approval for raw) | FR-INV-01..05 |
| Audit | Audit events with filters; verification status and anchors; export | C:view_audit or auditor/tenant_admin | Export filtered audit (approval for raw) | FR-API-01, SEC-03/05 |
| Config & Governance | Config changes, retention policies, alert rules, baselines, roles/capabilities, raw-content grants, integrity findings | tenant_admin/kb_admin related capabilities; auditor read | Request/apply config change (approval), edit policy/alert rules (approval), view findings | FR-SEC-03, AC-21 |

### 5.2 Component and interaction standards

- **Thin client rule:** every read/write goes through RA-API with session identity; no direct store access (Step 1 RA-API).
- **Evidence first:** approvals and incidents show the evidence bundle inline (items, digests, validation state, redaction policy) before the decision control; the server rejects a decision when the bundle is missing/unvalidated (`evidence_not_ready`), not only the UI (FR-APPR-04).
- **Citations:** title, version/digest, chunk id, offsets, quoted snippet, source and licence, URL where available; opens exact citation record (FR-QA-05, FR-SRC-04, AC-61).
- **Abstention:** plain-language reason (`out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question`), "what is missing / what would help" text, no answer panel (FR-QA-04, FR-API-05).
- **Conflict:** both sides with version/date context; never silent single source (FR-QA-07).
- **Status language:** text plus icon/label; raw telemetry secondary behind disclosure (FR-API-05, FR-UI-03).
- **Destructive/consequential actions:** show target, environment, version, approval requirement; disabled with explanation until an approved bound request exists; no bypass control (FR-APPR-01, AC-20).
- **Approval evidence pre-check:** the approval detail request must succeed before decision controls enable; errors map to `evidence_not_ready`/`gate_not_passed`/`binding_mismatch`.

### 5.3 State matrix (all views)

| State | Display and behaviour |
|---|---|
| Loading | Skeleton rows, explicit "Loading…"; actions inactive until data resolves |
| Empty | Plain explanation; no fabricated zeros |
| Partial / degraded | Banner from `degraded/gaps`; served values labelled; no zero substitution (REL-06) |
| Stale | Badge with age/last check for sources and suggestions; no silent refresh (FR-QD-04, FR-SRC-12) |
| Error | API code/message mapped to plain language; correlation id copyable; field errors inline; retry where safe |
| Permission denied | Read-only or blocked with reason; no hidden-action confusion |
| Session expiry | Pre-expiry warning (using session metadata), session ends at timeout, re-authentication required; in-progress approval form preserved but submit locked until re-auth (FR-UI-04) |
| Approval required | Consequential button disabled with "Requires approved request #…" and link to request (FR-APPR-01) |
| Evidence not ready | Decision controls disabled with reason; retry validation/reload; server enforces same rule |
| Conflict / concurrent edit | Record changed notice; reload required; no silent overwrite |

### 5.4 Approval UX flow

1. Request view: proposed action, target/version/environment, risk summary, bound gate results, evidence bundle state, expiry, requester.
2. Approver view: quorum progress (n of required), roles still needed, self-approval lock, re-authentication prompt at decision time.
3. Decision: approve/reject with mandatory rationale; errors mapped (expired, gate failed, evidence not ready, binding mismatch, step-up required); success refreshes state.
4. Execution only after approval; UI shows post-execution verification and audit references.
5. Withdrawal by requester before execution; state and reason recorded.

### 5.5 Accessibility, viewport and browser requirements (FR-UI-01..04)

- Browser matrix: current and previous major of Chrome, Edge, Firefox, Safari; published per release and re-approved on browser majors; approval controls never hidden/reordered in degraded rendering (FR-UI-01).
- Viewport: 1366×768 and above, 200% zoom, no horizontal scrolling of primary actions, no hover-only interaction (FR-UI-02).
- WCAG 2.2 AA: keyboard operation with visible focus, semantic roles/labels, text alternatives, contrast ≥ 4.5:1, status not colour-only (FR-UI-03).
- Session: configurable idle/absolute timeout, pre-expiry warning, re-authentication, preserved-but-locked approval form (FR-UI-04); timeout metadata from `GET /me`.
- UI verification approach (for Step 5 AC mapping): keyboard-only walkthrough of Ask and approval flows; 200% zoom at 1366×768; automated accessibility scan in CI; session-timeout test; evidence-not-ready decision-block test.

### 5.6 UI action to API contract map (frontend/backend consistency)

| UI action | API contract |
|---|---|
| Upload/retry/bulk | `POST /knowledge-bases/{id}/documents`, `GET /jobs/{id}/stages`, `POST /jobs/{id}/resume` |
| Replace version, archive/restore, delete, re-index | `POST /documents/{id}/versions`, `POST /documents/{id}/archive`, `.../restore`, `DELETE /documents/{id}` + Approval, `POST /documents/{id}/reindex` |
| Release quarantine | `POST /quarantine/{id}/release` |
| Create/edit KB, enable source for KB | `POST/PATCH /knowledge-bases`, `PUT /knowledge-bases/{id}/sources/{source_id}` |
| Ask, flag, citation, claim review, quality verdict | `POST /questions`, `POST /answers/{id}/flags`, `GET /citations/{id}`, `POST /claims/{id}/reviews`, `POST /quality-review/samples/{id}/verdict` |
| Ask suggestion | `POST /suggestions/{id}/ask` |
| Sync source, request change, diff | `POST /sources/{id}/sync`, `PATCH /sources/{id}` or `POST /source-registry-changes`, `GET /snapshots/{id}/diff` |
| Create dataset, start evaluation, open report | `POST /evaluation-datasets`, `POST /evaluations`, `GET /evaluations/{id}/report` |
| Request promotion/rollback, verify, waiver | `POST /releases`, `POST /rollbacks`, `POST /releases/{id}/verify`, `POST /verification-waivers` |
| Approve/reject/withdraw, view evidence | `POST /approvals/{id}/decisions`, `POST /approvals/{id}/withdraw`, `GET /approvals/{id}/evidence`, `POST /approvals/{id}/gates` |
| Alert actions, suppression, extend | `POST /alerts/{id}/transitions`, `.../dispositions`, `POST /alert-suppressions`, `.../extend`, `.../revoke` |
| Incident annotate/actions/evidence | `POST /incidents/{id}/annotations`, `.../corrective-actions`, `POST /incidents/{id}/evidence-bundles`, `POST /evidence-bundles/{id}/items`, `.../validate`, `.../export` |
| Config change, policy, alert rules, baselines, roles | `POST /config-changes` (+ `/apply`), `PUT /retention-policies/{id}`, `POST/PATCH /alert-rules`, `POST /baselines`, `POST /actor-roles`, `/actor-capabilities`, `/role-capabilities` |
| Audit export | `GET /audit/export` |
| Raw content access | `POST /raw-content-grants`, `GET /answers/{id}/raw` (active grant) |

## 6. Approved Step 3 decisions (approved 2026-12-27)

| ID | Approved decision (revision 0.3; approved 2026-12-27) | FR / AC mapping |
|---|---|---|
| APIC-01 | REST/JSON over HTTPS under `/api/v1`; no GraphQL in v1; framework deferred | FR-API-01..06; AC-01 |
| APIC-02 | Long-running work returns 202 with job/workflow ids and poll URL | FR-STATE-01/02, FR-ING-03; AC-01, AC-11 |
| APIC-03 | Cursor pagination (default 50, max 200), bounded ranges, `X-Request-Id`, schema version header | FR-API-01, SEC-08; AC-03 |
| APIC-04 | Identity/tenant from session or bearer only; five roles + capability catalogue; service identities for internal callers; KB/tenant scope on every read; §2.1 legacy mapping | SEC-01/02, FR-API-06, FR-KB-07; AC-58 |
| APIC-05 | Consequential endpoints require `approval_id`; server re-verifies action/target/environment/binding, gates, quorum, expiry, invalidation, evidence; no bypass/auto-approval; AM-01 applied in data model revision 0.6 (quarantine_release and verification_waiver supported) | FR-APPR-01..04, AC-20; I-06/I-23/I-30; R-19/R-20/R-21 |
| APIC-06 | Stable error envelope/table; abstention is 200; partial responses 200 with degraded/gaps; 503 only total failure | FR-API-02, FR-QA-04, REL-06; AC-48, AC-63 |
| APIC-07 | `Idempotency-Key` on create/submit/retry endpoints backed by `idempotency_record`; 409 on hash mismatch | FR-ING-05; AC-10; I-18 |
| APIC-08 | Decision requires server-issued step-up `step_up_id`, mandatory rationale, self-approval 403; window from approval policy (Q-016) | FR-APPR-02/04, FR-UI-04; AC-20 |
| APIC-09 | Dedicated evidence endpoints with scope/redaction; validated bundle required for decisions/exports; raw content only under active APR-06 grant | SEC-04, FR-APPR-04, FR-INV-02; AC-24 |
| APIC-10 | Machine-readable OpenAPI 3.1 produced during Step 4/implementation against this document; owner to confirm step ownership | FR-API-01; AC-03 |
| APIC-11 | Rate and size limits with 429/413 and Retry-After; quota endpoint | SEC-08, FR-KB-08; AC-57 |
| APIC-12 | Audit read/export endpoints read-only, paginated, filterable; audit export retains chain metadata and requires export capability | SEC-03/05, FR-API-01; AC-03, AC-24 |
| APIC-13 | Every mutating endpoint writes `audit_event` with actor/action/object/versions/approval/correlation/outcome in-transaction or via outbox; rejected attempts audited | SEC-03/05, FR-STATE-05, FR-APPR-02; AC-03, AC-24 |
| APIC-14 | Tenant source enablement via `PUT /knowledge-bases/{kb}/sources/{source}`; platform source visibility via `source_access_grant`; raw-content grants and service identities as listed in §3 | SEC-01, FR-KB-07, FR-SRC-01/09; AC-58, AC-59 |
| UIV-01 | Streamlit multipage app per view map §5.1; navigation hidden/disabled by role+capability (not styled); exact role codes | FR-API-03/06; AC-01 |
| UIV-02 | Consequential actions disabled until approved bound request; no admin override control | FR-APPR-01; AC-20 |
| UIV-03 | Approval detail embeds evidence bundle, quorum and gate state; decision requires step-up and rationale; server enforces evidence precondition | FR-APPR-04, FR-UI-04; AC-20 |
| UIV-04 | State matrix §5.3 in every view including partial/degraded, stale, session expiry, evidence-not-ready | REL-06, FR-API-05; AC-63 |
| UIV-05 | Citation/abstention/conflict panels follow §5.2 field names and wording | FR-QA-04/05/07; AC-48, AC-52, AC-61 |
| UIV-06 | Raw telemetry secondary behind disclosure; plain-language status primary | FR-API-05; AC-04 |
| UIV-07 | Browser matrix per release; keyboard/zoom/WCAG verification; criteria remain proposed pending Step 5 mapping | FR-UI-01..03 (no AC assigned) |
| UIV-08 | Session timeout warning via session metadata; re-auth; preserved-but-locked approval form | FR-UI-04 |
| UIV-09 | UI polls job/approval resources at a configurable interval; default/transport set in Step 4; streaming not required in v1 | FR-STATE-01/02, FR-API-03 |
| UIV-10 | Incident/evidence and audit export only on validated bundle; redaction version shown; `evidence_export` recorded; approval for raw | FR-INV-04, SEC-04; AC-24 |
| UIV-11 | Quality Review view (sample queue, flags, claim reviews) and evidence bundle validation/export UX | FR-QUAL-05/10, FR-INV-02; AC-02, AC-16, AC-24 |

## 7. Traceability

| Area | Sections | FR / AC |
|---|---|---|
| Operational API surface | §3.2–§3.12, §4 | FR-API-01..06; AC-01, AC-03, AC-07, AC-08, AC-20, AC-24 |
| Grounded answering | §3.6, §4.1 | FR-QA-01..10, FR-SRC-06; AC-46, AC-48, AC-49, AC-50, AC-52, AC-55 |
| Knowledge base, upload, lifecycle | §3.3, §4.2, §5.1 | FR-KB-01..09, FR-ING-01..09; AC-57 |
| Question discovery | §3.7 | FR-QD-01..08; AC-54, AC-56 |
| Sources and snapshots | §3.5, §5.1 | FR-SRC-01..12; AC-59, AC-61, AC-62, AC-63 |
| Approvals | §3.10, §4.3–§4.5, §5.4 | FR-APPR-01..05, FR-API-04, APR-01..08; AC-20, AC-24 |
| Release, deploy, rollback | §3.9 | FR-REL-01..04, FR-DEPVER-01..03, FR-ROLL-01..05, FR-VER-01..04; AC-18, AC-19 |
| Alerts, incidents, evidence | §3.11 | FR-ALERT-01..07, FR-INV-01..05; AC-23, AC-24, AC-25 |
| Evaluation and quality review | §3.8, §3.6, §5.1 | FR-QUAL-01..10; AC-16, AC-64 |
| Workflow, state and stages | §3.4, §2 | FR-STATE-01..05, FR-ING-03; AC-11, AC-12 |
| Telemetry, health, SLO | §3.2, §4.7 | FR-OBS-01..05, FR-OBS-30, FR-HEALTH-01..04, FR-PERF-01..05; AC-05, AC-06, AC-23, AC-63 |
| Security, config, retention | §2, §3.10 | FR-SEC-01..04, SEC-01..08, FR-INT-01..06; AC-21 |
| Audit | §3.12 | SEC-03/05, FR-API-01; AC-03, AC-24 |
| UI quality attributes | §5.2–§5.5 | FR-UI-01..04 (proposed requirements, no AC yet), FR-API-05 |
| Data-model alignment | §4.1, §4.3–§4.5, §10 | STEP2 DM-01..DM-16, R-19, R-20, R-21, I-23, I-30, I-31, I-32; AM-01 applied in revision 0.6 |

No acceptance criterion is added or modified by this step; FR-UI-01..04 criteria remain unassigned.

## 8. Open questions and deferrals

- Q-017 resolved 2026-12-27: AM-01 approved and applied in data model revision 0.6; quarantine-release and verification-waiver paths are enabled in §3.3, §3.9, §4.5 and §5.6 (see §10 for the applied record).
- Q-006/Q-016: named approver roles, quorum counts, reauthentication window, SoD exclusions; API carries `approval_policy_version` and does not hardcode policy values.
- Q-013: platform-source registry-change governance ownership affects who may request source-registry changes; capability mapping stays configurable.
- Q-001..Q-012, Q-014, Q-015 remain open; none is silently resolved.
- FR-INV-05 (replay failing requests against candidate fixes, priority C) has no endpoint in this candidate; recommend explicit deferral or owner approval to add a replay contract in Step 4/5.
- Owner confirmation needed on: legacy role-name mapping §2.1; OpenAPI artifact ownership (APIC-10); health probe exemption (FR-17); default polling interval/transport (UIV-09).
- Deferred to Step 4: API framework/runtime, auth provider/token format, streaming vs polling transport, OpenAPI tooling, UI component library, rate-limit values, retention of API logs.

## 9. Boundary and status

- **Produced in revision 0.3:** AM-01 applied in data model revision 0.6 and integrated: quarantine-release and verification-waiver paths enabled; §10 records the applied amendment; Q-017 resolved. Revision 0.2 produced the corrected API conventions and contracts, expanded endpoint catalogue, error/partial-response model, UI view map and action-to-API map, decision tables and traceability.
- **Not produced:** code, OpenAPI/SDK files, DDL/migrations, visual design assets, production configuration.
- **Status:** Approved — 2026-12-27 by the project owner; APIC-01..APIC-14 and UIV-01..UIV-11 approved (no conditions stated); Step 3 approved and complete; Step 4 not started; AD-01..AD-10 and requirements/acceptance criteria unchanged; approved data model revision 0.6 (AM-01 applied) is the current basis.

## 10. Applied data-model amendment AM-01 (Q-017) — approved 2026-12-27, data model revision 0.6

Status: **approved and applied**; the current data model is `docs/architecture/2026-12-27-iter002-step2-data-model.md` revision 0.6. Revision 0.5 and DM-01..DM-16 remain approved and unchanged in substance; no existing field, enum value, entity or invariant was removed or weakened.

Applied changes in revision 0.6:

1. `approval_request.action_type` adds `quarantine_release` and `verification_waiver`.
2. `approval_request.target_type` closed list (§18) and approval-target resolution add `quarantine_record` and `verification_waiver`; both are self-referencing targets with pre-allocated target ids in the creation order.
3. New entity `verification_waiver` (§12.1): `waiver_id` PK, `tenant_id` FK, `release_id` FK, `approval_id` FK NOT NULL, `failed_check_ref` (gate_result or deployment_event reference), `check_type` (tests/quality/load/failure/security), `rationale` NOT NULL, `granted_at`, `expires_at` NOT NULL, `state` (active/expired/revoked/used), `applied_by` FK nullable, `used_at` nullable, `created_at`. Constraints: `approval_id` must reference an approved, unexpired `approval_request` with `action_type='verification_waiver'`, `target_type='verification_waiver'`, `target_id=waiver_id` and unchanged `binding_digest`; one active waiver per (`release_id`, `check_type`); create/use/expire audited.
4. `release.verification_waiver_id` optional FK added; promotion after a failed verification requires an active waiver or an approved rollback.
5. `quarantine_record` states/constraints updated: `state='released'` requires `approval_id` referencing an approved APR-07 request with `action_type='quarantine_release'`, `target_type='quarantine_record'`, `target_id=quarantine_id` and recorded validation evidence.
6. Rules and invariants: R-21 added (quarantine release and waiver constraints); I-32 added; §18 integrity job recomputes R-01..R-21; §20.14 added for quarantine-release and verification-waiver states; §12.4 release integrity updated; traceability appendix rows updated for FR-ING-07/FR-KB-06/FR-APPR/APR-07/APR-08/AC-18/AC-20/AC-57; Q-017 marked resolved in §23; status updated in §25.
7. No change to `corpus_policy` or `raw_content_grant_scope` (previously resolved in revision 0.5).

Effect on Step 3: `POST /quarantine/{id}/release` and `POST /verification-waivers` are enabled under their respective approved APR-07/APR-08 requests (no separate flag or bypass); all approval, quorum, SoD, binding and audit requirements in §2, §4.3–§4.5 remain in force.
