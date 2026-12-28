# ITER-002 Step 2 — Data Model (revision 0.6)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-002 — Architecture and Solution Design, Step 2 (Data Model) |
| Document status | **Approved — revision 0.5 approved 2026-12-27 (DM-01..DM-16 approved); amendment AM-01 approved 2026-12-27 and applied in revision 0.6 (Q-017: quarantine release and verification waiver approval targets); Step 2 complete; Step 3 in progress** (no schema implemented) |
| Revision | 0.6 (2026-12-27) — applies owner-approved amendment AM-01 (Q-017): adds approval action types `quarantine_release` and `verification_waiver`; adds target types `quarantine_record` and `verification_waiver`; defines minimal `verification_waiver` entity; adds quarantine-release and waiver constraints (R-21, I-32), state 20.14, traceability, and records the 2026-12-27 approval of revision 0.5/DM-01..DM-16 and AM-01; no approval, quorum, SoD, binding or audit requirement weakened; no entity removed |
| Basis | Approved ITER-001 requirements and acceptance criteria; approved Step 1 architecture AD-01..AD-10 (unchanged); tracker decisions D-011..D-024 |
| Not in this step | API contracts and UI views (Step 3); storage technology/product selection (Step 4); physical DDL, migrations, seed data; component-level FR/NFR design and AC verification mapping (Step 5) |
| Prompt note | The original Step 2 prompt list was truncated after "- Ingestion"; coverage beyond the visible list came from the approved roadmap and is flagged as unconfirmed (§23) |

## 1. Model conventions

| Convention | Rule |
|---|---|
| Identifiers | Opaque immutable string IDs with type prefixes (`kb_…`, `doc_…`, `chk_…`, `snap_…`, `apr_…`, `evt_…`). Never reused; never encode sequence |
| Tenancy | Tenant-owned root tables carry `tenant_id`. Platform-shared records (shared sources, their snapshots and pages) carry `scope='platform'` and no tenant; tenant records carry `tenant_id`. Child tables inherit scope through parent FK; every query is scope-filtered |
| Time | `*_at` columns are UTC instants. Append-only tables have no `updated_at` |
| Immutability | Version, snapshot, citation, audit, approval-decision, claim, evidence and evaluation-result rows are insert-only |
| Deletion | Soft delete for documents/KBs with tombstone; purge only by approval; version and audit records never deleted |
| Content vs metadata | Payloads live in object storage referenced by `stored_object` keys with SHA-256 digests; every reference is explicit (FK or `object_reference` row) |
| Enumerations | Closed values listed in §20; additions need review |
| JSON | Only for extensible metadata; join and invariant fields are columns |
| Naming | Singular snake_case tables; `*_id` FKs; `*_digest` SHA-256 |

## 2. Revision history and owner decisions incorporated

| Revision | Date | Content |
|---|---|---|
| 0.1 | 2026-12-27 | First proposed data model (drafted for review) |
| 0.2 | 2026-12-27 | Review corrections M-1..M-10 and O-1..O-8 applied; FR/AC appendix added |
| 0.3 | 2026-12-27 | Consolidated owner decisions Groups 1–4 applied in revision 0.3: shared source catalogue and tenant isolation; five predefined roles + capabilities; environment vs data classification separation; tenant/source integrity rules; upload provenance; explicit stored-object references and GC safety; resumable stage checkpoints; chunk/embedding/index consistency; workflow concurrency; single idempotency record; recovery reuse rules; answer/claim/citation integrity; retrieval attempts; suggestion/sufficiency linkage; human approval gate and approval binding; release/rollback integrity; audit-chain specification; alert suppression fix; incident origin and evidence bundles; read-only evaluation against production index; telemetry tenant isolation and redaction; object security; referential integrity strategy; retention governance |
| 0.4 | 2026-12-27 | Narrow restoration: re-added the `config_change` entity (present in 0.2 §11, missing from 0.3) as §12.5 with its approval binding to `approval_request`, integrity rule R-19 and invariant I-30; approval request action type, evidence type and AC-21 references now resolve to a defined entity. Summary text above still describes 0.3; no other entity changed. `corpus_policy` and `raw_content_grant_scope` remain unresolved references (not in scope) |
| 0.5 | 2026-12-27 | Approval target references resolved: `approval_request.target_type` now lists `raw_content_grant` (replacing `raw_content_grant_scope`) and `source_registry_change` (replacing `corpus_policy`; `change_type='corpus_boundary'` covers corpus boundary changes, no new entity invented); `raw_content_grant` gained `state` and explicit approval binding; `source_registry_change` gained `state`, `effective_at`, `applied_at` and approval-target constraint; §18 defines approval-target resolution and non-circular creation order; R-20 and I-31 added; §20.13 added. All approval, quorum, SoD, binding and audit requirements preserved. **Owner approved revision 0.5 and DM-01..DM-16 on 2026-12-27** |
| 0.6 | 2026-12-27 | Applied approved amendment AM-01 (Q-017): `approval_request.action_type` adds `quarantine_release` and `verification_waiver`; target list and §18 resolution add `quarantine_record` and `verification_waiver`; new `verification_waiver` entity with mandatory approval binding and expiry; `release.verification_waiver_id` optional FK; quarantine-release constraint; R-21 and I-32; §20.14; traceability, Q-017 resolved and status updated. Additive only; all approval/quorum/SoD/binding/audit requirements preserved |

Owner decisions reflected (DM-01..DM-16 approved 2026-12-27; other owner decisions as stated):

| OD | Owner decision | Where |
|---|---|---|
| OD-01 | Shared platform source catalogue; multiple tenants may enable one source concurrently; tenant-side documents/chunks/embeddings/index/citations separate; shared snapshots carry no tenant document FK; shared page→tenant document via `source_page` + tenant `document_provenance` | §6, §7 |
| OD-02 | Five predefined roles: Tenant Admin, KB Admin, Contributor, Viewer, Auditor; approval/operational permissions are configurable capabilities subject to authorisation and separation of duties | §4.2 |
| OD-03 | Environment (development/staging/production) separate from data classification (production/evaluation/test) | §5 |
| OD-04 | Enforceable tenant/source/document integrity rules | §17 |
| OD-05 | Upload provenance fields and immutable original file | §7.2 |
| OD-06 | Explicit stored-object references; GC cannot remove referenced objects; platform registry-change ownership remains open governance | §8, §23 |
| OD-07 | Independently resumable, checkpointed ingestion stages with duplicate prevention | §10.2 |
| OD-08 | Chunk/embedding/index consistency and activation guards | §9 |
| OD-09 | Workflow concurrency by subject and workflow type with explicit conflict rules | §10.3 |
| OD-10 | One authoritative idempotency record linked to job/workflow | §10.4 |
| OD-11 | Recovery reuses completed stage outputs | §10.5 |
| OD-12 | Answer/claim integrity with normalised claim→evidence links | §11.3 |
| OD-13 | Retrieval attempts may repeat chunks; evidence uniqueness per attempt | §11.1 |
| OD-14 | Suggestions bind exact document version and validation; sufficiency decisions bind attempts; staleness tracked | §11.2, §11.4 |
| OD-15 | Human approval gate over automated validation; controlled execution only after all checks and approvals | §12.2 |
| OD-16 | Approval integrity: quorum, distinct approvers, roles, SoD, reauthentication, binding, expiry/rejection/withdrawal | §12.3 |
| OD-17 | Release pins exact versions; rollback to known-good; rollback success only after post-recovery verification; failed rollback raises incident/escalation | §12.4 |
| OD-18 | Logical audit-chain specification (hash input, canonical form, algorithm, sequencing, anchoring, verification, mismatch behaviour) remains in this step; storage technology deferred | §13 |
| OD-19 | Mandatory suppression expiry with APR-04 approval, validation of suppression target, audit of creation/extension/termination | §14 |
| OD-20 | Incident origin enum; corrective actions; validated evidence references and export records | §14 |
| OD-21 | Evaluation may run read-only against an exact immutable production index version; evaluation datasets/runs/reports/results stay in evaluation scope | §15 |
| OD-22 | Telemetry tenant identity enforced at ingestion and query, redaction before persistence, gaps never zero | §16 |
| OD-23 | Stored-object encryption/key metadata, digest verification, legal hold, safe GC, recoverable deletion and purge audit history | §8 |
| OD-24 | Referential integrity strategy with closed types, validation behaviour, cadence, failure handling and visibility; retention placeholder marked | §18, §21 |

## 3. Entity map

```
TENANCY & ACCESS
tenant ─┬─ actor ─── actor_role ─── role ─── role_capability ─── capability
        ├─ knowledge_base (data_classification) ─┬─ kb_access_grant
        │                                        └─ document_kb ── document (tenant) ── document_version
        │                                                                  ├─ document_metadata / document_provenance ── source_page
        │                                                                  ├─ document_lifecycle_event
        │                                                                  └─ chunk ── embedding
        │                                                                              └─ index_version_chunk ── index_version
        ├─ tenant_source_enablement ── source (platform|tenant) ─┬─ source_version ── snapshot ─┬─ snapshot_page ── source_page
        │                                                        │                             └─ snapshot_diff
        │                                                        ├─ source_registry_change / source_access_grant / source_status_event
        ├─ job_run ─┬─ job_item ── job_stage (checkpoints, 6 stages)
        │           ├─ workflow_run ── workflow_step
        │           └─ idempotency_record
        ├─ reconciliation_record / dead_letter_record / integrity_check_run ── integrity_finding
        ├─ question ── question_kb_scope
        │    ├─ retrieval_attempt ── retrieval_evidence (per attempt)
        │    ├─ sufficiency_decision (per attempt; one final) ── answer
        │    └─ answer ─┬─ citation
        │               ├─ answer_claim ── answer_claim_evidence / answer_claim_review
        │               └─ answer_flag
        ├─ suggestion ── suggestion_evidence / suggestion_validation
        ├─ artifact ─┬─ version_diff
        │            └─ release_candidate ── release_candidate_artifact
        │                     └─ gate_result ── release ─┬─ deployment_event
        │                                                └─ rollback_record ── release (known-good target)
        ├─ approval_request ─┬─ approval_decision / config_change
        │                    └─ approval_gate ── gate_result
        ├─ audit_event ─┬─ audit_head_anchor
        │               ├─ audit_verification_run
        │               └─ audit_outbox
        ├─ alert ─┬─ alert_transition / alert_disposition / alert_suppression
        │         ├─ incident_alert ── incident ─┬─ incident_service / incident_timeline_event / incident_annotation
        │         │                               ├─ corrective_action
        │         │                               └─ evidence_bundle ─┬─ evidence_item
        │         │                                                  └─ evidence_export
        │         └─ data_gap_record
        └─ [evaluation scope] evaluation_dataset ── eval_case
                                evaluation_run (read-only production index allowed) ── eval_case_result / evaluation_report
shared storage: stored_object ── object_reference ── object_purge_record
telemetry: metric_point / log_record / span_record (tenant-enforced, redacted)
```

## 4. Tenancy, identity, RBAC and access

### 4.1 Tenancy

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **tenant** | Isolation boundary | `tenant_id` PK, `name`, `status`, `created_at` | Every tenant-owned row references one tenant |
| **actor** | Person or service identity used in audit/approvals | `actor_id` PK, `tenant_id` FK, `actor_type` (person/service), `display_name`, `status`, `external_id`, `created_at` | `external_id` unique per tenant |
| **raw_content_grant** | Purpose-recorded, time-boxed raw content access (APR-06) | `grant_id` PK, `tenant_id`, `actor_id` FK, `scope_type`, `scope_id`, `purpose`, `approval_id` FK NOT NULL, `state` (requested/active/expired/revoked/rejected), `starts_at`, `expires_at`, `revoked_at`, `created_at` | `approval_id` references an `approval_request` with `action_type='raw_content_access'`, `target_type='raw_content_grant'`, `target_id=grant_id` (creation order in §18: approval request allocated first with the pre-allocated `grant_id`, then grant row references it — no circular creation); `state='active'` only when the linked request is approved; no access before activation; `expires_at` mandatory; access events in `audit_event` |

### 4.2 Predefined roles and capabilities (OD-02)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **role** | Five predefined roles only: `tenant_admin`, `kb_admin`, `contributor`, `viewer`, `auditor` | `role_code` PK, `display_name`, `description`, `scope_types` (tenant/knowledge_base/source), `created_at` | Seeded catalogue; no additional predefined roles (approval and operational permissions are capabilities, not roles) |
| **actor_role** | Role assignment within a scope | `actor_id` FK, `role_code` FK, `scope_type` (tenant/knowledge_base/source), `scope_id`, `granted_by`, `granted_at`, `revoked_at` | PK (`actor_id`, `role_code`, `scope_type`, `scope_id`); role scope must match `role.scope_types`; revocations audited |
| **capability** | Configurable permission catalogue (e.g. `approve.production_release`, `approve.rollback`, `approve.config_change`, `approve.source_registry_change`, `approve.alert_suppression`, `approve.raw_content_access`, `approve.deletion_purge`, `execute.release`, `execute.rollback`, `manage.registry`, `manage.retention_policy`, `export.evidence`) | `capability_code` PK, `description`, `category` (approval/execution/governance/access), `configurable` bool, `approval_action_type` nullable | Permissions are capabilities; authorisation requires an `actor_role` plus an explicit capability grant |
| **role_capability** | Configurable mapping of capabilities to roles | `role_code` FK, `capability_code` FK, `granted_by`, `granted_at`, `effective_from`, `expires_at` | Configurable, not fixed; changes require approval and audit; no capability implies automatic approval authority |
| **actor_capability** | Explicit per-actor capability grant within a scope | `actor_id` FK, `capability_code` FK, `scope_type` (tenant/knowledge_base/source), `scope_id`, `granted_by`, `approval_id` FK nullable, `granted_at`, `expires_at`, `revoked_at` | Used for operational/approval permissions; still subject to separation-of-duties rules in §12.3 |
| **kb_access_grant** | Who may read/write/administer a KB | `grant_id` PK, `kb_id` FK, `subject_type` (role/actor), `subject_id`, `permission` (read/write/admin), `granted_by`, `granted_at`, `expires_at` | Active unique (`kb_id`, `subject_type`, `subject_id`, `permission`); read filters derived (FR-KB-07, AC-58). `subject_type='tenant'` removed — tenant-wide visibility is not granted implicitly |

## 5. Environment and data classification (OD-03)

Two independent enumerations; never one field:

- **Deployment environment** (carried in the `environment` field): `development`, `staging`, `production` — on `release.environment`, `deployment_event.environment`, `gate_result.environment`, `approval_request.environment`, `baseline_record.environment`.
- **Data classification:** `production`, `evaluation`, `test` — carried by `knowledge_base.data_classification`, `document.data_classification`, `index_version.data_classification`, `evaluation_dataset.data_classification`, `evaluation_run.data_classification`.

Rules: production retrieval reads only `production`-classified KBs; evaluation/test datasets, runs, reports and results never enter production retrieval; a document and all KBs it links share one classification; environment never implies classification and vice versa. Revision 0.2 fields `knowledge_base.is_production`, `knowledge_base.data_scope`, `evaluation_dataset.storage_scope` and `evaluation_run.storage_scope` are replaced by these enumerations.

## 6. Shared source catalogue and registry

### 6.1 Sharing model (OD-01)

One platform-level copy exists per predefined source (FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus): `source.scope='platform'`, its `source_version`, `snapshot` and `source_page` records are shared read-only platform records. Multiple tenants may enable the same platform source concurrently through `tenant_source_enablement`. Every tenant keeps its own `document`, `document_version`, `document_provenance`, `chunk`, `embedding`, `index_version_chunk` and `citation` rows. Shared `snapshot_page` carries **no** tenant document-version FK; the tenant-side link is `document.source_page_id` plus `document_provenance.source_page_id/snapshot_page_id`. Tenant-private sources (`scope='tenant'`) and their snapshots are visible only to that tenant; no grant, enablement or query can cross the tenant boundary.

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **source** | Source registry entry | `source_id` PK, `scope` (platform/tenant), `tenant_id` FK nullable (set iff `scope='tenant'`), `name`, `publisher`, `owner_actor_id` nullable, `canonical_location`, `update_cadence`, `staleness_tolerance_seconds`, `last_checked_at`, `next_check_at`, `pinned_policy` (hold/follow), `licence_spdx`, `licence_reference`, `licence_verified_at`, `licence_verified_by`, `allowed_use_note`, `enabled` bool, `status` (§20.2), `created_at`, `updated_at` | Name unique per scope; `enabled=true` requires licence and status `verified`/`indexed`; platform-source changes need `source_registry_change` approval (FR-SRC-10/11, AC-59) |
| **tenant_source_enablement** | Enables a source for one tenant KB | `tenant_id` FK, `source_id` FK, `kb_id` FK, `enabled` bool, `enabled_by`, `approval_id` FK nullable, `created_at`, `disabled_at` | PK (`tenant_id`, `source_id`, `kb_id`); `kb.tenant_id = tenant_id`; several tenants may enable the same source concurrently; platform sources require a matching `source_access_grant` (or tenant-role capability) before enabling |
| **source_access_grant** | Who may view/administer a source entry | `grant_id` PK, `source_id` FK, `subject_type` (tenant/role/actor), `subject_id`, `permission` (view/admin), `granted_by`, `granted_at`, `expires_at` | `subject_type='tenant'` allowed only when `source.scope='platform'`; for `scope='tenant'` subjects must belong to the source's tenant (R-03) |
| **source_registry_change** | Versioned registry change with approval | `change_id` PK, `source_id` FK nullable, `change_type` (add_source, enable, disable, version_boundary_update, licence_update, corpus_boundary), `before_digest`, `after_digest`, `requested_by`, `approval_id` FK (APR-03) NOT NULL, `state` (pending_approval/approved/applied/rejected/expired/withdrawn/invalidated), `effective_at` nullable, `applied_at` nullable, `changed_at`, `note` | FR-SRC-09/11, AC-59; the approval target for registry changes including `change_type='corpus_boundary'` (`approval_request.target_type='source_registry_change'`, `target_id=change_id`); `state='applied'` only when linked request is approved; no registry mutation without a row. **Governance owner for platform-source registry changes remains unresolved (open question Q-013)** |
| **source_version** | Pinned version of a source | `source_version_id` PK, `source_id` FK, `version_label`, `commit_sha`, `snapshot_date`, `verification_state` (pending/verified/failed), `verified_by`, `verified_at`, `licence_snapshot` | Unique (`source_id`, `version_label`, `commit_sha`); pending versions cannot start ingestion (FR-SRC-02, AC-59) |
| **snapshot** | Immutable output of one source-version ingestion | `snapshot_id` PK, `source_id` FK, `source_version_id` FK, `job_id` FK nullable, `status` (complete/partial/failed), `page_count`, `manifest_digest`, `source_version_label_snapshot`, `licence_spdx_snapshot`, `licence_reference_snapshot`, `verification_state_snapshot`, `started_at`, `completed_at`, `previous_snapshot_id` FK | Insert-only; platform snapshots shared, tenant-private snapshots tenant-scoped (R-06) |
| **source_page** | Stable page identity within a source | `page_id` PK, `source_id` FK, `canonical_url`, `title`, `first_seen_snapshot_id` FK, `created_at` | Unique (`source_id`, `canonical_url`); shared for platform sources |
| **snapshot_page** | Fetched page within a snapshot | `snapshot_page_id` PK, `snapshot_id` FK, `page_id` FK, `canonical_url`, `title`, `http_status`, `content_digest`, `fetch_status`, `extraction_status`, `error_code`, `raw_object_key` FK stored_object nullable | Unique (`snapshot_id`, `page_id`); **no tenant document-version FK** (removed per OD-01); failed pages recorded |
| **snapshot_diff** | Page-level diff between two snapshots | `diff_id` PK, `source_id` FK, `from_snapshot_id` FK, `to_snapshot_id` FK, `pages_added`, `pages_changed`, `pages_removed`, `detail_object_key` FK stored_object nullable, `triggered_by`, `created_at`, `approval_id` FK nullable | `from`/`to` must share `source_id` (R-06); idempotent per pair (FR-SRC-05, AC-62) |
| **source_status_event** | Status transitions for Operations Console | `event_id` PK, `source_id` FK, `tenant_id` FK nullable (set for tenant-private sources, null for platform), `state`, `reason_code`, `detail`, `job_id` FK nullable, `occurred_at` | Append-only; latest event defines display (FR-SRC-07/12, AC-63) |

## 7. Documents, upload provenance and version history

### 7.1 Document identity

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **document** | Logical document owned by a tenant (uploaded file or preloaded page) | `doc_id` PK, `tenant_id` FK, `data_classification` (production/evaluation/test), `source_id` FK nullable, `source_page_id` FK nullable, `title`, `doc_type`, `owner_actor_id`, `lifecycle_state` (§20.1), `current_version_id` FK, `created_at`, `created_by`, `deleted_at`, `deleted_by` | Unique (`tenant_id`, `source_id`, `source_page_id`) where `source_page_id` not null (one tenant document per shared page, R-08); classification matches all linked KBs (R-11) |
| **document_kb** | KB membership | `doc_id` FK, `kb_id` FK, `linked_at`, `linked_by` | PK (`doc_id`, `kb_id`); `kb.tenant_id = document.tenant_id` and classifications equal (R-10, R-11) |
| **document_lifecycle_event** | State transitions | `event_id` PK, `doc_id` FK, `from_state`, `to_state`, `actor_id`, `reason_code`, `approval_id` FK nullable, `occurred_at` | Append-only; delete/bulk re-index need APR-05/APR-02 approval (FR-KB-06, AC-57) |

### 7.2 Version, upload provenance and representation preservation (OD-05)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **document_version** | Immutable revision with upload provenance | `doc_version_id` PK, `doc_id` FK, `tenant_id` FK, `version_no`, `original_filename`, `upload_channel` (ui/api/preloaded), `uploaded_by_actor_id` FK, `uploaded_at`, `content_digest` (SHA-256 of original file), `mime_type`, `size_bytes`, `page_count`, `char_count`, `original_file_object_key` FK stored_object, `extracted_text_object_key` FK stored_object nullable, `extraction_status`, `parser_name`, `parser_version`, `extraction_warnings` JSON, `job_id` FK, `chunking_config_version_id` FK nullable, `embedding_config_version_id` FK nullable, `supersedes_version_id` FK, `created_at`, `created_by` | Unique (`doc_id`, `version_no`); insert-only; original file immutable and never overwritten; extraction creates a separate object (FR-ING-02/09, FR-KB-04/05) |
| **document_metadata** | Typed metadata | `doc_version_id` FK, `meta_key`, `meta_value`, `value_type` | PK (`doc_version_id`, `meta_key`) |
| **document_provenance** | Tenant-side mapping of a version to a shared or private source page | `doc_version_id` PK/FK, `tenant_id` FK, `source_id` FK, `source_version_id` FK, `snapshot_id` FK, `snapshot_page_id` FK, `source_page_id` FK, `canonical_url`, `anchor`, `page_checksum`, `fetched_at`, `licence_spdx`, `licence_reference`, `source_version_label` | Mandatory when `document.source_id` not null; `tenant_id = document.tenant_id`; source, snapshot and page share the same `source_id` and page (R-07/R-08); upload provenance lives in `document_version` (FR-SRC-04, AC-61) |
| **quarantine_record** | Invalid/failed item held outside index | `quarantine_id` PK, `doc_id` nullable, `doc_version_id` nullable, `snapshot_page_id` nullable, `item_id` FK nullable, `reason_code`, `detail`, `state` (open/released/rejected), `resolved_by`, `approval_id` FK (APR-07), `created_at`, `resolved_at` | Open record blocks index membership (FR-ING-07, AC-57/AC-60); `state='released'` requires `approval_id` referencing an approved `approval_request` with `action_type='quarantine_release'`, `target_type='quarantine_record'`, `target_id=quarantine_id` and recorded validation evidence (R-21, I-32) |

## 8. Stored objects, explicit references, GC and security (OD-06, OD-23)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **stored_object** | One object-store payload with integrity and security metadata | `object_key` PK, `scope` (platform/tenant), `tenant_id` FK nullable (set iff `scope='tenant'`), `digest_alg` (sha256), `digest`, `size_bytes`, `content_type`, `encryption_policy` (required_at_rest), `encryption_key_id`, `encryption_key_version`, `digest_verified_at`, `legal_hold` bool, `legal_hold_reason`, `retention_class`, `gc_state` (active/pending_gc), `created_at`, `created_by`, `deletion_requested_at`, `deletion_requested_by`, `purge_approval_id` FK nullable | Every object reference is an FK to `object_key`; encryption-at-rest metadata mandatory; product/algorithm choice deferred to Step 4 (logical metadata only) |
| **object_reference** | Registry of every protected reference to an object | `ref_id` PK, `object_key` FK, `owner_type` (document_version_file, document_version_text, chunk_text, snapshot_page_raw, snapshot_diff, evidence_bundle, evidence_item, evaluation_dataset, evaluation_report, version_diff, incident_export), `owner_id`, `created_at`, `released_at` nullable | Active unique (`object_key`, `owner_type`, `owner_id`); GC allowed only when no active row, no `legal_hold`, and retention period elapsed |
| **object_purge_record** | Recoverable deletion and purge audit history | `purge_id` PK, `object_key` value, `tenant_id` nullable, `approval_id` FK (APR-05), `requested_by`, `purge_started_at`, `purge_completed_at`, `recovery_deadline`, `restoration_state` (recoverable/restored/expired), `audit_event_id` FK | No purge without approved APR-05 request and `object_reference` GC check; purge verified and audited |
| **integrity_check_run** | Scheduled integrity/GC verification run | `check_run_id` PK, `tenant_id` nullable, `check_type` (referential, object_gc_safety, audit_chain, activation_consistency), `scope`, `started_at`, `completed_at`, `records_checked`, `findings_count`, `status` (pass/fail/error), `report_object_key` FK nullable | Cadence in §18; results visible as metrics/alerts |
| **integrity_finding** | One finding from a check run | `finding_id` PK, `check_run_id` FK, `ref_type`, `ref_id`, `severity`, `detail`, `detected_at`, `resolved_at`, `resolution_note` | Operational visibility via Operations Console and alerting |

## 9. Chunks, embeddings and index versions (OD-08)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **chunk** | Chunk of a document version | `chunk_id` PK, `doc_version_id` FK, `tenant_id` FK, `chunk_index`, `content_hash`, `char_start`, `char_end`, `text_object_key` FK stored_object, `heading_path`, `page_ref`, `token_count` | Unique (`doc_version_id`, `chunk_index`); `tenant_id = doc_version.tenant_id`; offsets within version text; immutable and cited (AC-52, AC-55) |
| **embedding** | Vector for a chunk under a model/config | `embedding_id` PK, `chunk_id` FK, `embedding_model_version_id` FK (artifact), `embedding_config_version_id` FK, `dimensions`, `vector_key`, `created_at` | Unique (`chunk_id`, `embedding_model_version_id`, `embedding_config_version_id`); belongs to one chunk |
| **index_version** | Immutable index build for a KB (or document subset) | `index_version_id` PK, `tenant_id` FK, `kb_id` FK, `data_classification`, `doc_id` FK nullable, `version_no`, `chunking_config_version_id` FK, `embedding_config_version_id` FK, `snapshot_id` FK nullable, `state` (building/validating/validated/active/superseded/failed), `manifest_digest`, `validation_result` (pending/pass/fail), `validated_at`, `validation_report_object_key` FK nullable, `created_at`, `activated_at`, `superseded_at`, `previous_index_version_id` FK | One active per (`kb_id`, `doc_id`) via partial unique; activation only when `validation_result='pass'` and every member chunk/embedding/config matches (I-14, R-12); old versions retained (FR-KB-05, AC-55, AD-08) |
| **index_version_chunk** | Membership of chunk and the exact embedding used | `index_version_id` FK, `chunk_id` FK, `embedding_id` FK, `status` (indexed/excluded) | PK (`index_version_id`, `chunk_id`, `embedding_id`); `embedding.chunk_id = chunk_id`; `chunk.tenant_id = index_version.tenant_id`; chunk's document must belong to the index KB (R-12) |
| **config_version** | Versioned chunking/embedding/retrieval configuration | `config_version_id` PK, `tenant_id`, `config_type` (chunking/embedding/retrieval), `version_no`, `parameters` JSON, `digest`, `created_by`, `approved_by`, `approved_at`, `effective_at`, `supersedes_config_version_id` | Immutable once approved (FR-KB-09, FR-VER-02) |

## 10. Jobs, resumable stages, workflows, idempotency and recovery (OD-07, OD-09..OD-11)

### 10.1 Job and workflow records

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **job_run** | Typed job header for pipeline executions (upload_ingestion, preload_sync, reindex, suggestion_generation, evaluation, reconciliation, integrity_check) | `job_id` PK, `tenant_id`, `job_type`, `kb_id` FK nullable, `source_id` FK nullable, `snapshot_id` FK nullable, `workflow_id` FK unique, `idempotency_id` FK unique, `triggered_by`, `created_at`, `completed_at` | No status and no idempotency key column here — state in `workflow_run`, idempotency in `idempotency_record` (OD-10) |
| **job_item** | Unit of work inside a job (file/page/suggestion/case/record) | `item_id` PK, `job_id` FK, `item_type`, `doc_id` nullable, `doc_version_id` nullable, `snapshot_page_id` nullable, `current_stage`, `state` (received/processing/indexed/quarantined/failed/duplicate), `attempt_count`, `error_code`, `error_detail`, `created_at`, `completed_at` | Terminal state needs reason code (FR-ING-03, AC-57/AC-60) |
| **workflow_run** | Single durable state authority | `workflow_id` PK, `tenant_id`, `workflow_type` (ingestion/source_sync/suggestion/evaluation/release/incident/rollback/reconciliation/integrity_check), `subject_type`, `subject_id`, `state` (queued/running/paused/waiting_for_approval/completed/failed/cancelled), `current_step`, `last_checkpoint_at`, `started_at`, `ended_at`, `error_code`, `resume_count`, `last_resumed_at` | **Active unique per (`workflow_type`, `subject_type`, `subject_id`)** (OD-09); different workflow types may run concurrently on one subject unless `workflow_conflict_rule` forbids the pair |
| **workflow_conflict_rule** | Explicit mutual-exclusion rules | `rule_id` PK, `workflow_type_a`, `workflow_type_b`, `subject_type`, `rationale`, `enforced` bool, `approved_by`, `created_at` | Checked before starting a workflow; conflicting active workflow → conflict error naming the rule (I-16) |
| **workflow_step** | Step history and checkpoint pointer | `step_id` PK, `workflow_id` FK, `step_name`, `step_seq`, `status`, `attempt`, `started_at`, `ended_at`, `checkpoint_ref` (job_stage id), `error_code` | Unique (`workflow_id`, `step_name`, `attempt`); resume reads last completed step (AC-11/12) |

### 10.2 Independently resumable ingestion stages (OD-07)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **job_stage** | Checkpointed stage execution for one item | `stage_id` PK, `item_id` FK, `job_id` FK, `stage` (validation/extraction/chunking/embedding/index_construction/index_validation_activation), `status` (pending/running/succeeded/failed/skipped/reused), `attempt`, `idempotency_key` unique, `inputs_ref` JSON (ids/object keys/versions used), `output_ref` JSON (produced record ids/object keys), `checkpoint_ref` nullable, `error_code`, `error_detail`, `started_at`, `completed_at`, `supersedes_stage_id` FK nullable | Unique (`item_id`, `stage`, `attempt`); at most one `succeeded` per (`item_id`, `stage`) (partial unique); a retry never repeats a succeeded upstream stage (I-17) |

Stage contract: (1) document validation, (2) text extraction, (3) chunk creation, (4) embedding generation, (5) index construction, (6) index validation and activation. Each stage records status, attempt, inputs, outputs and errors; outputs are preserved on success; a failure resumes from the last valid checkpoint and retries only the failed stage and required downstream stages; `idempotency_key` prevents duplicate records on retry; recovery produces a `reconciliation_record` and an audit trail (FR-STATE-01/03, AC-11/12). An index becomes active only after stage 6 succeeds.

### 10.3 Concurrency (OD-09)

Contention is defined by (subject_type, subject_id) plus workflow_type. Same-type active workflows are blocked; unrelated types are allowed; pairs that genuinely conflict (e.g. reindex vs index activation on the same KB, deploy vs rollback on the same release) are declared in `workflow_conflict_rule`. Evaluation runs are read-only and do not conflict with reindex/activation (§15).

### 10.4 One authoritative idempotency record (OD-10)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **idempotency_record** | Authoritative dedupe record for requests, jobs and stage retries | `idempotency_id` PK, `tenant_id`, `scope` (api_request/job/stage), `idempotency_key`, `request_hash`, `job_id` FK nullable, `workflow_id` FK nullable, `item_id` FK nullable, `state` (in_progress/completed/failed), `result_ref`, `created_at`, `expires_at` | Unique (`tenant_id`, `scope`, `idempotency_key`); same key + same hash returns the stored result without new records; same key + different hash conflicts; retries create no duplicate documents, chunks, embeddings, index memberships or jobs (I-18) |
| **dead_letter_record** | Permanently failed items for manual disposition | `dlq_id` PK, `tenant_id`, `source_type` (job_item/telemetry/suggestion), `source_ref`, `error_code`, `error_detail`, `attempts`, `created_at`, `resolved_at`, `resolved_by` | Append-only until resolved; resolution audited (FR-STATE-04, REL-04) |
| **reconciliation_record** | Post-recovery or on-demand reconciliation result | `recon_id` PK, `tenant_id`, `trigger` (recovery/manual/scheduled), `kb_id` FK nullable, `job_id` FK nullable, `workflow_id` FK nullable, `started_at`, `completed_at`, `records_checked`, `duplicates_found`, `missing_found`, `inconsistencies_found`, `report_object_key` FK nullable, `report_digest`, `status` | Required after every recovery workflow; zero counts explicit (FR-STATE-03, AC-12) |

### 10.5 Recovery reuse rules (OD-11)

Recovery starts from the last succeeded stage of the failed item and reuses its `output_ref`; only the failed stage and downstream stages re-run (if embedding succeeded and index activation failed, extraction, chunking and embedding are not repeated). Reuse requires matching `content_digest`, config version ids and tenant; any mismatch forces re-execution of that stage and logs the reason. Stage retries reuse `idempotency_key`; a new attempt records `supersedes_stage_id`.

## 11. Questions, retrieval attempts, sufficiency, answers, claims, citations and suggestions

### 11.1 Questions and retrieval attempts (OD-13)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **question** | One user or suggested question request | `request_id` PK, `tenant_id`, `actor_id` FK, `question_text`, `origin` (user/suggestion), `suggestion_id` FK nullable, `created_at` | Scope in `question_kb_scope`; every kb_id readable by actor (FR-KB-07, AC-58) |
| **question_kb_scope** | Authorised KBs for the request | `request_id` FK, `kb_id` FK | PK (`request_id`, `kb_id`); KB classification must be `production` (I-19) |
| **retrieval_attempt** | One retrieval execution for a request | `attempt_id` PK, `request_id` FK, `attempt_no`, `index_version_id` FK, `config_version_id` FK, `query_used`, `started_at`, `completed_at`, `state` (completed/failed/abandoned), `termination_reason` | Unique (`request_id`, `attempt_no`); records the exact index version and config used |
| **retrieval_evidence** | Passages retrieved in one attempt | `evidence_id` PK, `attempt_id` FK, `chunk_id` FK, `rank`, `score`, `used_in_answer` bool | Unique (`attempt_id`, `chunk_id`); the same chunk may appear in multiple attempts/index versions without conflict (FR-QA-03, AC-55) |

### 11.2 Sufficiency decisions (OD-14)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **sufficiency_decision** | Decision for one retrieval attempt | `decision_id` PK, `request_id` FK, `attempt_id` FK unique, `config_version_id` FK, `thresholds_snapshot` JSON, `top_score`, `coverage_score`, `decision` (sufficient/insufficient/out_of_scope/conflict/ambiguous), `reason_code`, `conflict_detected` bool, `is_final` bool, `decided_at` | Unique (`attempt_id`); at most one `is_final` per request (partial unique); every decision links to its exact attempt and retains thresholds and config (FR-QA-03, AC-47/48/51/53) |

### 11.3 Answers, claims, citations and reviews (OD-12)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **answer** | Answer or abstention for one request | `answer_id` PK, `request_id` FK **unique**, `decision_id` FK (the final decision), `status` (answered/abstained), `reason_code`, `answer_text`, `groundedness_score`, `conflict_detected` bool, `premise_verdict` (none/corrected/refused), `injection_flagged` bool, `latency_ms`, `prompt_tokens`, `completion_tokens`, `model_version_id` FK, `prompt_version_id` FK, `created_at` | One answer per request (`request_id` unique); composite FK (`request_id`, `decision_id`) → `sufficiency_decision` and decision must be `is_final`; `reason_code` mandatory when abstained; no citations when abstained (FR-QA-04..09, AC-48..AC-51) |
| **answer_claim** | Claim extracted from an answer with grounding verdict | `claim_id` PK, `answer_id` FK, `claim_index`, `claim_text`, `verdict` (supported/unsupported/removed), `created_at` | Unique (`answer_id`, `claim_index`); `supporting_chunk_ids` JSON array removed — no JSON referential integrity (FR-QA-06) |
| **answer_claim_evidence** | Normalised claim→evidence link | `claim_evidence_id` PK, `claim_id` FK, `chunk_id` FK, `citation_id` FK nullable, `evidence_id` FK nullable (retrieval_evidence), `support_type` (direct/inferred), `created_at` | Unique (`claim_id`, `chunk_id`); chunk must belong to the request's KB scope and to a document version cited by the answer (I-20) |
| **answer_claim_review** | Human claim-level audit verdict | `review_id` PK, `claim_id` FK nullable, `answer_id` FK, `reviewer_id` FK, `verdict` (supported/unsupported/citation_mismatch), `note`, `reviewed_at` | Append-only; one per (claim, reviewer) (FR-QUAL-10) |
| **citation** | Citation attached to an answered response | `citation_id` PK, `answer_id` FK, `doc_id` FK, `doc_version_id` FK, `chunk_id` FK, `char_start`, `char_end`, `snippet`, `source_id` FK nullable, `source_version_label`, `canonical_url`, `licence_spdx`, `validation_status` (valid/unresolved/snippet_mismatch), `validated_at` | Unique (`answer_id`, `chunk_id`, `char_start`); released answers require `validation_status='valid'`; tenant/KB scope enforced (AC-52, AC-61, I-21) |
| **answer_flag** | User flag into human review | `flag_id` PK, `answer_id` FK, `actor_id` FK, `reason`, `state` (open/reviewed/dismissed), `created_at` | Feeds FR-QUAL-05 |

### 11.4 Suggestions and validation (OD-14)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **suggestion** | Generated question recommendation | `suggestion_id` PK, `tenant_id`, `kb_id` FK, `scope` (document/kb), `doc_version_id` FK nullable (required when `scope='document'`), `question_text`, `confidence`, `state` (active/stale/removed), `job_id` FK, `model_version_id` FK, `prompt_version_id` FK, `created_at`, `superseded_by`, `invalidated_at`, `invalidated_reason` (doc_version_superseded/chunking_config_changed/embedding_config_changed/retrieval_config_changed) | CHECK on scope/doc_version_id; staleness detected by invalidation job on document version or config change (FR-QD-02/04, AC-54) |
| **suggestion_evidence** | Supporting chunks for a suggestion | `suggestion_id` FK, `chunk_id` FK, `doc_version_id` FK nullable, `support_score`, `validation_id` FK nullable, `validated` bool | PK (`suggestion_id`, `chunk_id`); chunk must belong to the suggestion's document version (document scope) and KB; ≥1 validated row for `active` |
| **suggestion_validation** | Validation decision for a suggestion | `validation_id` PK, `suggestion_id` FK, `job_id` FK nullable, `config_version_id` FK, `thresholds_snapshot` JSON, `top_score`, `coverage_score`, `decision`, `reason_code`, `validated_at` | Unique (`suggestion_id`, `validated_at`); evidence rows reference the validation that passed them (FR-QD-02/04) |

## 12. Releases, approval gate, configuration changes and rollback (OD-15..OD-17)

### 12.1 Versions and release bundles

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **artifact** | Version registry (code/image, model, prompt, embedding model, reranker, chunking config, index, eval set, monitoring config) | `artifact_id` PK, `tenant_id`, `artifact_type`, `name`, `version_label`, `digest`, `created_at`, `created_by`, `parent_artifact_id` FK, `attributes` JSON | Unique (`tenant_id`, `artifact_type`, `name`, `version_label`, `digest`); immutable (FR-VER-01/02, AC-17) |
| **version_diff** | Diff plus impact summary between two versions | `diff_id` PK, `tenant_id`, `from_artifact_id` FK, `to_artifact_id` FK, `diff_object_key` FK stored_object, `impact_summary` JSON, `created_by`, `created_at` | Unique (`from_artifact_id`, `to_artifact_id`); FR-VER-04 |
| **release_candidate** | Immutable bundle of exact artefact versions | `release_candidate_id` PK, `tenant_id`, `name`, `created_at`, `created_by`; junction `release_candidate_artifact` (`release_candidate_id`, `artifact_id`, `role`) | `role` in (code_image, model, prompt, embedding_model, reranker, index, config, evaluation_set, monitoring_config); exactly one code_image/model/prompt/embedding_model/index; immutable once referenced (FR-VER-03) |
| **gate_result** | Automated validation result | `gate_id` PK, `candidate_id` FK nullable, `evaluation_run_id` FK nullable, `environment`, `gate_type` (tests/quality/load/failure/security), `result` (pass/fail), `report_object_key` FK nullable, `run_at` | Any failed gate blocks promotion and prevents approval from being granted (FR-CICD-04, AC-18, I-22) |
| **release** | Promotion to an environment | `release_id` PK, `candidate_id` FK, `environment` (development/staging/production), `stage` (canary etc.), `status` (pending/approved/deployed/verified/rolled_back/failed), `approval_id` FK mandatory for production, `deployed_at`, `deployed_by`, `evidence_bundle_id` FK nullable, `verification_waiver_id` FK nullable (set when promotion after a failed verification relies on an active waiver), `is_known_good` bool, `known_good_marked_at`, `created_at` | Production deploy requires an approved `approval_request` matching candidate/action/environment (I-23); promotion after a failed verification requires an active `verification_waiver` or an approved rollback (R-21) |
| **deployment_event** | Deploy/verify/rollback action record | `deploy_id` PK, `release_id` FK, `environment`, `action` (deploy/verify/rollback), `result`, `verifier_actor_id`, `started_at`, `completed_at`, `evidence_key` FK stored_object nullable | Records operator and verifier identity (FR-DEPVER-03, AC-17) |
| **rollback_record** | Rollback to previous known-good release | `rollback_id` PK, `release_id` FK, `target_release_id` FK (must be `is_known_good=true`), `approval_id` FK, `state` (pending/executing/verifying/verified/failed), `started_at`, `verification_started_at`, `completed_at`, `measured_duration`, `verification_result`, `verified_against_baseline_id` FK, `verification_evidence_bundle_id` FK nullable, `failure_incident_id` FK nullable (required when state=failed) | `state='verified'` only after post-recovery verification passes; failure creates/escalates an incident (FR-ROLL-05, AC-19, I-24) |
| **baseline_record** | Approved performance/quality baseline | `baseline_id` PK, `tenant_id`, `service`, `environment`, `version_scope`, `workload_ref`, `metrics` JSON, `approved_by`, `approved_at`, `status` | Immutable once approved (FR-PERF-03, AC-05) |
| **verification_waiver** | Time-bound waiver of a failed deployment verification check (APR-08) | `waiver_id` PK, `tenant_id` FK, `release_id` FK, `approval_id` FK NOT NULL, `failed_check_ref` (gate_result or deployment_event reference), `check_type` (tests/quality/load/failure/security), `rationale` NOT NULL, `granted_at`, `expires_at` NOT NULL, `state` (active/expired/revoked/used), `applied_by` FK nullable, `used_at` nullable, `created_at` | `approval_id` must reference an `approval_request` with `action_type='verification_waiver'`, `target_type='verification_waiver'`, `target_id=waiver_id`, approved, unexpired and unchanged `binding_digest`; `state='active'` only from approved unexpired request; unique active waiver per (`release_id`, `check_type`); create/use/expire audited (R-21, I-32) |

### 12.2 Human approval gate (OD-15)

Workflow: automated gates → `approval_request` (proposed action, risks, evidence bundle, bound gate results) → authorised human review (role plus capability) → required decisions (quorum) → controlled execution only when gates pass and approvals complete → post-execution health verification (`deployment_event`, `rollback_record`, `evidence_bundle`) and audit evidence.

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **approval_request** | Request for a consequential action | `approval_id` PK, `tenant_id`, `action_type` (production_release/rollback/config_change/source_registry_change/alert_suppression/raw_content_access/deletion_purge/corpus_change/quarantine_release/verification_waiver), `target_type`, `target_id`, `environment` nullable, `release_candidate_id` FK nullable, `proposed_action` JSON, `risk_summary`, `evidence_bundle_id` FK nullable, `required_approvals` int ≥ 1, `required_roles` JSON, `approval_policy_version`, `binding_digest`, `requested_by` FK, `requested_at`, `expires_at` NOT NULL, `state` (pending/approved/rejected/expired/withdrawn/invalidated), `state_reason`, `correlation_id` | No execution or approval grant without matching binding (target, action, environment, candidate) and all bound gates passing (FR-APPR-01..03, AC-20) |
| **approval_gate** | Binds automated gate results to a request | `approval_id` FK, `gate_id` FK, `bound_at` | PK (`approval_id`, `gate_id`); request cannot be approved until every bound gate has `result='pass'` |
| **approval_decision** | Individual approver decision | `decision_id` PK, `approval_id` FK, `approver_id` FK, `approver_role` nullable, `decision` (approve/reject), `rationale`, `decided_at`, `reauthenticated_at` NOT NULL, `correlation_id` | Unique (`approval_id`, `approver_id`) → distinct approvers; approver holds required capability/role and scope; requester cannot decide; reauthentication within policy window (FR-APPR-04, FR-UI-04, I-25) |

### 12.3 Approval integrity rules (OD-16)

- Quorum: approval requires `count(distinct approver_id where decision='approve') ≥ required_approvals` and every required role represented.
- Distinct approvers enforced by the unique constraint; duplicate decision from one approver is rejected.
- Separation of duties: `approver_id ≠ requested_by`; policy version recorded per request may forbid an actor holding an execution capability from approving the same action; approver scope must cover the target KB/environment.
- Reauthentication: `reauthenticated_at` must fall within the configured window before the decision; missing/stale reauthentication → decision rejected.
- Expiry, rejection, withdrawal: past `expires_at` the request becomes `expired` with no execution path; rejection or withdrawal cancels; execution attempts with a non-approved request fail.
- Binding: `binding_digest` covers action_type, target_type, target_id, environment, release_candidate_id, evidence_bundle_id; approval is invalid if any bound field changes (`state='invalidated'`, reason required). An approval never authorizes a different action or target.

### 12.4 Release and rollback integrity (OD-17)

Failed quality, security or performance gates block promotion and block approval grant. Release records pin exact code, model, prompt, embedding, index and configuration versions via `release_candidate_artifact`. Rollback targets the previous known-good release; duration is measured; verification compares against a healthy baseline; rollback is not marked successful until `verification_result` passes; failed rollback records `failure_incident_id` (incident or escalation) and raises an alert. After a failed deployment verification check, promotion is blocked unless an active, time-bound `verification_waiver` exists under an approved APR-08 request or an approved rollback is executed; waiver scope and expiry are mandatory and creation, use and expiry are audited (FR-DEPVER-02, APR-08, R-21).

### 12.5 Consequential configuration changes (restored entity, revision 0.4)

Consequential configuration changes — chunking, embedding or retrieval `config_version` activation, alert rules, monitoring thresholds, retention policy, registry settings and other settings whose change alters behaviour, data handling or evidence (FR-SEC-03, AC-21) — are recorded as `config_change` and cannot be applied without an approved `approval_request` of action type `config_change`. Automated checks may supply evidence but never authorise application.

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **config_change** | Versioned configuration change with approval reference (restored from revision 0.2 §11; fields aligned to 0.3) | `change_id` PK, `tenant_id` FK, `scope_type` (tenant/knowledge_base/source), `scope_id`, `config_key`, `config_version_id` FK nullable (new `config_version` where applicable), `old_digest`, `new_digest`, `changed_by` FK, `approval_id` FK NOT NULL, `environment` nullable, `effective_at`, `state` (pending_approval/approved/applied/failed/rejected/expired/withdrawn/invalidated), `applied_at`, `applied_by` FK nullable, `application_error`, `correlation_id`, `created_at` | `old_digest ≠ new_digest`; `approval_id` must reference a `approval_request` with `action_type='config_change'`, `target_type='config_change'`, `target_id=change_id`, matching `environment` and unchanged `binding_digest`; `state='applied'` only from an approved request, and only then are `applied_at`/`applied_by` set; application writes an `audit_event` (R-19, I-30) |

Enforcement of the approval gate for configuration changes:

- Approval must satisfy all of §12.3 (quorum, distinct approvers, role/capability scope, separation of duties, reauthentication within window, not expired, not invalidated). No self-approval; no execution path with a non-approved, expired, rejected, withdrawn or invalidated request.
- The change applied must match the reviewed `binding_digest` binding (action, target, environment, evidence); any change to `config_key`, `scope_type/scope_id`, `old_digest` or `new_digest` invalidates the approval and blocks application until re-approved.
- Automated validation results attach through `approval_gate` and are required where bound, but automated pass alone never authorises application; there is no automatic or emergency bypass in this model.
- `scope_type/scope_id` must resolve to an existing tenant, knowledge base or source and be tenant-consistent (`tenant_id` matches; platform/tenant source rules R-02..R-04 apply).
- Applying a change emits an `audit_event` with `before_ref`/`after_ref` digests and `approval_id`; evidence bundles may cite it with `evidence_item.item_type='config_change'`; retention-policy changes also reference `retention_policy.approval_id`.

## 13. Audit chain, anchors, verification and outbox (OD-18)

Logical audit integrity is specified here (not deferred to Step 4); physical storage remains deferred.

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **audit_event** | Append-only hash-chained event | `event_id` PK (unique; assigned by producer), `tenant_id`, `chain_seq` bigint, `occurred_at`, `actor_id` FK nullable, `action`, `object_type`, `object_id`, `before_ref`, `after_ref`, `version_ids` JSON, `correlation_id`, `approval_id` FK nullable, `outcome`, `hash_alg` (sha256), `hash_format_version` (1), `previous_event_hash`, `event_hash` | Insert-only; unique (`tenant_id`, `chain_seq`); idempotent insert on `event_id`; `event_hash` = SHA-256(domain_prefix + previous hash bytes + canonical event JSON) |
| **audit_head_anchor** | External protection of chain head | `anchor_id` PK, `tenant_id`, `chain_seq`, `head_hash`, `anchored_at`, `anchor_method` (signed_checkpoint/external_store), `anchor_ref`, `signature` nullable | Created at every N events or T interval; anchor record stored outside the chain write path so tail truncation/rewrite is detectable |
| **audit_verification_run** | Chain verification evidence | `verification_id` PK, `tenant_id`, `from_seq`, `to_seq`, `checked_count`, `result` (pass/mismatch), `first_mismatch_seq` nullable, `report_object_key` FK nullable, `alert_id` FK nullable, `started_at`, `completed_at` | Evidence stored as an `evidence_item` for audit reviews |
| **audit_outbox** | Transactional outbox for cross-store/async events | `outbox_id` PK, `tenant_id`, `event_id` unique (same value used for `audit_event.event_id`), `payload` JSON (full audit record without chain fields), `status` (pending/sent/failed), `attempts`, `next_attempt_at`, `created_at`, `published_at`, `last_error` | Delivered at least once; consumer inserts `audit_event` idempotently on `event_id`; duplicate delivery creates no duplicate audit rows; unique `event_id` correlates outbox and audit rows (I-26) |

### 13.1 Hash input and canonical form

Hash input fields (exact): `event_id`, `tenant_id`, `chain_seq`, `occurred_at` (UTC ISO-8601, fixed precision), `actor_id` (or explicit null marker), `action`, `object_type`, `object_id`, `before_ref`, `after_ref`, `version_ids`, `correlation_id`, `approval_id`, `outcome`, `hash_alg`, `hash_format_version`, plus `previous_event_hash`. Canonical serialisation: UTF-8 JSON, object keys sorted lexicographically, no insignificant whitespace, nulls explicit, booleans literal, numbers normalised; domain prefix `audit-chain-v1\0` precedes the previous hash bytes. Algorithm: SHA-256, identified by `hash_alg` and `hash_format_version`. Any rule change requires a new `hash_format_version`.

### 13.2 Sequencing, verification and failure behaviour

- Sequence allocation: atomic per-tenant sequence (single writer or row-lock on the tenant chain head); concurrent writes serialise; `chain_seq` has no gaps; rolled-back transactions consume no visible sequence.
- Append order defines chain order; `occurred_at` preserved.
- Verification cadence: scheduled job (default daily, on demand, and after suspected incidents) recomputes hashes from the last verified anchor; results in `audit_verification_run` and as an evidence item.
- Mismatch behaviour: critical integrity alert and incident; block new production approvals and releases until resolved; record first mismatching sequence; never rewrite or delete chain rows.
- Same-store business change and `audit_event` insert share one transaction; cross-store/async actions use `audit_outbox`; delivery lag monitored and reported as a data-quality signal.

## 14. Alerts, suppression, incidents and evidence (OD-19, OD-20)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **alert_rule** | Detection rule | `rule_id` PK, `tenant_id`, `signal`, `rule_type`, `threshold_policy` JSON, `window_seconds`, `severity`, `enabled`, `config_version_id` FK, `approval_id` FK (APR-03) | Rule changes versioned and approved (FR-ALERT-01) |
| **alert** | Raised alert with required content | `alert_id` PK, `tenant_id`, `rule_id` FK, `severity`, `service`, `version_ids` JSON, `stage`, `metric`, `observed_value`, `baseline_value`, `baseline_id` FK nullable, `window_start`, `window_end`, `runbook_link`, `dedupe_key`, `state` (open/acknowledged/investigating/resolved/closed), `created_at`, `resolved_at` | Active unique (`rule_id`, `dedupe_key`, `window_start`); content required by AC-23 (FR-ALERT-02/04) |
| **alert_transition** | Lifecycle history | `transition_id` PK, `alert_id` FK, `from_state`, `to_state`, `actor_id` FK, `note`, `occurred_at` | Append-only (FR-ALERT-04) |
| **alert_disposition** | TP/FP/benign label with cause | `disposition_id` PK, `alert_id` FK, `label`, `cause_category`, `reviewer_id`, `reviewed_at`, `note` | Precision/recall reporting (FR-ALERT-07, AC-13/14) |
| **alert_suppression** | Time-boxed suppression window | `suppression_id` PK, `tenant_id`, `scope_type` (rule/service/alert), `scope_id`, `rule_id` FK nullable, `alert_id` FK nullable, `service` nullable, `justification` NOT NULL, `requested_by`, `approved_by` FK, `approval_id` FK (APR-04) NOT NULL, `starts_at`, `expires_at` NOT NULL, `state` (scheduled/active/expired/revoked), `ended_at`, `ended_by`, `end_reason`, `extended_from_suppression_id` FK nullable, `created_at` | `auto-expiry flag removed`: expiry is mandatory (no indefinite suppression); evaluation resumes automatically at `expires_at`; creation, extension and termination audited; scope fields validated against `scope_type` (CHECK + integrity job) (FR-ALERT-03, AC-25, I-27) |
| **incident** | Incident record | `incident_id` PK, `tenant_id`, `origin` (alert_triggered/manually_reported/system_detected), `reported_by_actor_id` FK nullable (required when manually_reported), `title`, `severity`, `state`, `opened_at`, `closed_at`, `owner_actor_id`, `affected_request_ids` JSON, `version_ids` JSON, `impact_summary`, `root_cause`, `disposition` | `origin='alert_triggered'` requires ≥1 `incident_alert` row; `origin='manually_reported'` requires `reported_by_actor_id`; no bare manual-report flag (FR-INV-01, AC-24) |
| **incident_alert** | Incident↔alert link | `incident_id` FK, `alert_id` FK, `linked_at`, `linked_by` | PK (`incident_id`, `alert_id`) |
| **incident_service** | Affected services | `incident_id` FK, `service`, `stage` nullable, `impact_note` | PK (`incident_id`, `service`) |
| **incident_timeline_event** | Ordered timeline | `timeline_id` PK, `incident_id` FK, `occurred_at`, `event_type`, `ref_type`, `ref_id`, `summary`, `recorded_by` | Re-sorted on late events; gaps noted (FR-INV-03) |
| **incident_annotation** | Findings, root cause, contributing factors, impact | `annotation_id` PK, `incident_id` FK, `note_type` (finding/root_cause/contributing_factor/impact), `body`, `author_id` FK, `created_at` | Append-only (FR-INV-04) |
| **corrective_action** | Corrective/preventive action with owner and state | `action_id` PK, `incident_id` FK, `description`, `owner_actor_id` FK, `due_at`, `state` (open/in_progress/done/verified/dismissed), `completed_at`, `verification_note`, `evidence_bundle_id` FK nullable | Tracked to closure (FR-INV-04) |
| **evidence_bundle** | Validated manifest of evidence | `bundle_id` PK, `tenant_id`, `incident_id` FK nullable, `approval_id` FK nullable, `created_at`, `created_by`, `manifest_digest`, `redaction_policy_version`, `completeness_state` (pending/incomplete/validated), `validated_at`, `validated_by`, `completeness_report_object_key` FK nullable | Immutable once validated; export allowed only when `completeness_state='validated'` (FR-INV-02, AC-24) |
| **evidence_item** | One validated reference in a bundle | `item_id` PK, `bundle_id` FK, `item_type` closed list (metric_snapshot/log_excerpt/trace/affected_request/version_record/config_change/approval_record/audit_event/timeline_event/deployment_record/evaluation_report/stored_object/external_document), `ref_type`, `ref_id`, `stored_object_key` FK nullable, `digest`, `validated` bool, `validated_at`, `notes` | Unique (`bundle_id`, `item_type`, `ref_id`); reference must resolve to an existing record or object before validation (§18) |
| **evidence_export** | Export record for a bundle | `export_id` PK, `bundle_id` FK, `actor_id` FK, `exported_at`, `purpose`, `redaction_policy_version_applied`, `approval_id` FK nullable (APR-06 when raw content), `destination_ref`, `export_digest` | Export requires validated bundle; export events audited (FR-INV-02, AC-24) |
| **data_gap_record** | Declared telemetry gap | `gap_id` PK, `tenant_id`, `subject_type` (source/service/signal), `subject_id`, `signal`, `gap_start`, `gap_end`, `reason`, `declared_at` | Missing data shown as gap, never as zero (REL-06, AC-63) |

## 15. Evaluation (OD-21)

| Entity | Purpose | Key fields | Keys / constraints |
|---|---|---|---|
| **evaluation_dataset** | Golden/benchmark/fixture dataset metadata | `dataset_id` PK, `tenant_id`, `kind` (golden/benchmark/fixture), `name`, `version`, `digest`, `data_classification` (must be `evaluation`), `payload_object_key` FK stored_object, `created_by`, `approved_by`, `created_at` | Datasets cannot be linked to production KBs or referenced by production retrieval (FR-SRC-08, AC-64, I-28) |
| **eval_case** | One case in a dataset | `case_id` PK, `dataset_id` FK, `question`, `expected_outcome`, `expected_answer`, `expected_reason_code`, `expected_key_passages` JSON, `tags` JSON | Unique (`dataset_id`, `case_id`) — used by composite FKs from results (AC-46..AC-53) |
| **evaluation_run** | Evaluation execution against a version bundle | `eval_run_id` PK, `tenant_id`, `dataset_id` FK, `data_classification` (must be `evaluation`), `job_id` FK nullable, `index_version_id` FK, `index_access_mode` (read_only_production_index/evaluation_index), `index_manifest_digest_snapshot`, `config_version_ids` JSON, `model_version_id` FK, `prompt_version_id` FK, `mode` (retrieval-only/answer/end-to-end), `status`, `started_at`, `completed_at`, `scores` JSON, `gate_result_id` FK nullable | Read-only access to an exact immutable production index version is permitted and recorded by `index_version_id` + `index_manifest_digest_snapshot`; evaluation never writes to a production index; datasets/runs/reports/results stay evaluation-classified (FR-QUAL-04, AC-16) |
| **evaluation_report** | Report artefact per run | `report_id` PK, `evaluation_run_id` FK, `report_object_key` FK stored_object, `report_digest`, `created_at` | Evaluation-scoped only (AC-16) |
| **eval_case_result** | Per-case verdict | `result_id` PK, `eval_run_id` FK, `dataset_id` FK, `case_id` FK, `outcome`, `answered` bool, `citation_valid` bool, `groundedness`, `reviewer_verdict`, `notes` | Composite FK (`dataset_id`, `case_id`) → `eval_case`; composite FK (`eval_run_id`, `dataset_id`) → `evaluation_run` ensures the case belongs to the run's dataset (I-28) |

## 16. Telemetry (OD-22)

| Entity | Purpose | Key fields | Notes |
|---|---|---|---|
| **metric_point** | Time-series sample | `metric_name`, `tenant_id` (required label, authenticated at ingest), `value`, `value_type`, `service`, `version_ids` JSON, `event_time`, `ingest_time`, `request_id` | Tenant identity asserted from the ingest credential, not client-supplied labels; queries always filter by tenant; metrics store product in Step 4 |
| **log_record** | Structured log | `log_id`, `tenant_id`, `timestamp`, `level`, `service`, `correlation_id`, `trace_id`, `span_id`, `stage`, `message`, `error_class`, `attributes` JSON, `redaction_state` (redacted/not_required/withheld), `redaction_policy_version`, `redacted` bool | Redaction applied before persistence; sensitive fields never stored raw; tenant partition enforced at storage/query; retention per class (SEC-06) |
| **span_record** | Trace span | `span_id`, `trace_id`, `tenant_id`, `parent_span_id`, `service`, `stage`, `name`, `started_at`, `ended_at`, `status`, `attributes` JSON, `redaction_state`, `redaction_policy_version` | Covers query and ingestion paths (FR-OBS-03); cross-tenant trace joins rejected |

Ingestion and querying enforce tenant identity; arbitrary or spoofed tenant labels are rejected; dashboards do not provide isolation. Missing telemetry is represented by `data_gap_record`, never as zero.

## 17. Tenant, source and document integrity rules (OD-04)

| Rule | Requirement | Enforcement |
|---|---|---|
| R-01 | `tenant_source_enablement.kb_id` belongs to `tenant_id` | Composite FK (`kb_id`, `tenant_id`) → `knowledge_base(kb_id, tenant_id)` |
| R-02 | Platform source enablement allowed for any tenant; tenant-private source enablement only by its own tenant | CHECK/trigger on `source.scope` + composite key |
| R-03 | `source_access_grant` for platform sources may name a tenant subject; for private sources all subjects belong to the source tenant | CHECK + integrity job |
| R-04 | Tenant-private snapshots, pages and documents never returned to another tenant | `tenant_id` + query-layer scope + integrity job test |
| R-05 | `source.scope='tenant'` iff `tenant_id` set; `scope='platform'` iff null | CHECK |
| R-06 | `snapshot.source_id = source_version.source_id`; `snapshot_diff.from/to` belong to its `source_id`; `snapshot_page.page_id` belongs to the same `source_id` | Composite FKs/checks |
| R-07 | `document_provenance.source_id = document.source_id`; source_version and snapshot belong to that source | Composite FKs |
| R-08 | `document_provenance.source_page_id` matches `snapshot_page.page_id`; one tenant document per (tenant, source, source_page) | Unique + composite check |
| R-09 | `document_provenance.tenant_id = document.tenant_id`; `document_version.tenant_id = document.tenant_id`; `chunk.tenant_id = document_version.tenant_id` | Composite FKs + integrity job |
| R-10 | `document_kb` link requires `kb.tenant_id = document.tenant_id` | Composite FK |
| R-11 | All KBs linked to a document share its `data_classification` | Integrity job; link rejected when classification differs |
| R-12 | Index membership: embedding belongs to chunk; chunk's document belongs to the index KB; chunk/embedding config versions equal index config versions; same tenant and classification | CHECK/trigger + activation validation + integrity job |
| R-13 | `answer_claim_evidence.chunk_id` in the request KB scope and belongs to a cited document version | Integrity job + answer validation |
| R-14 | `incident.origin='alert_triggered'` implies an `incident_alert` row; `origin='manually_reported'` requires `reported_by_actor_id` | CHECK/trigger + integrity job |
| R-15 | `alert_suppression` scope fields match `scope_type`; `approval_id` present (APR-04); `expires_at > starts_at` | CHECK + FK + integrity job |
| R-16 | `rollback_record.target_release_id` is known-good; `state='verified'` requires `verification_result='pass'`; `state='failed'` requires `failure_incident_id` | CHECK/trigger |
| R-17 | Stored-object GC only when no active `object_reference`, no legal hold, retention elapsed, approved purge exists | GC job pre-check + integrity check |
| R-18 | Audit `chain_seq` contiguous per tenant; hashes recompute; outbox event ids map 1:1 to audit events | Audit verification job |
| R-19 | `config_change.approval_id` references an `approval_request` with `action_type='config_change'`, `target_type='config_change'`, `target_id=change_id`, matching environment and unchanged `binding_digest`; `state='applied'` only from an approved request; `applied_at`/`applied_by` set only on application; `old_digest ≠ new_digest` | FK + CHECK/trigger + integrity job |
| R-20 | Every `approval_request.target_type` resolves to a defined entity; self-referencing targets exist before approval; `raw_content_grant.state='active'` requires its linked APR-06 request to be approved and `approval_id` set; `source_registry_change.state='applied'` requires its linked request approved; `corpus_boundary` changes target `source_registry_change` | FK + CHECK + integrity job |
| R-21 | `quarantine_record.state='released'` requires `approval_id` referencing an approved `approval_request` with `action_type='quarantine_release'`, `target_type='quarantine_record'`, `target_id=quarantine_id` and recorded validation evidence; `verification_waiver.state='active'` requires its linked request approved (`action_type='verification_waiver'`, `target_type='verification_waiver'`, `target_id=waiver_id`), unexpired and unchanged `binding_digest`, with `expires_at` NOT NULL and one active waiver per (`release_id`, `check_type`); promotion after a failed verification requires an active waiver or an approved rollback; waiver create/use/expire is audited | FK + CHECK/trigger + integrity job |

## 18. Referential integrity strategy (OD-24)

- **Physical FKs** where possible: all non-polymorphic relationships carry FKs, including composite FKs for tenant/KB pairing and eval case/dataset pairing.
- **Closed reference types** with validation: `workflow_run.subject_type` (job_run, release, incident, rollback_record, evaluation_run, knowledge_base, source, reconciliation_record), `approval_request.target_type` (release, rollback_record, config_change, source, alert_suppression, raw_content_grant, document, source_registry_change, quarantine_record, verification_waiver), `evidence_item.ref_type` (each permitted entity + stored_object), `workflow_conflict_rule.workflow_type_*`, `alert_suppression.scope_type`, `job_stage.stage`, `object_reference.owner_type`. Lists are enumerated in schema checks; additions require migration review.
- **Approval target resolution (revision 0.6):** every `approval_request.target_type` value resolves to a defined entity — release, rollback_record, config_change, source, alert_suppression, raw_content_grant, document, source_registry_change, quarantine_record, verification_waiver. `corpus_boundary` registry changes target `source_registry_change` (`change_type='corpus_boundary'`); no separate corpus policy entity is required. For self-referencing targets (approval request and target both reference each other: release, rollback_record, config_change, source_registry_change, raw_content_grant, alert_suppression, quarantine_record, verification_waiver), allocate the `approval_request` first with the pre-allocated opaque target id in `target_id`, then insert the target row referencing the request through `approval_id`; target existence is validated before the request may be approved or any execution occurs. Both references stay non-null and creation avoids circular dependency.
- **Validation behaviour:** reference existence validated at write time for direct FKs (reject with actionable error); for polymorphic refs, validation runs synchronously before a state transition where cheap, otherwise the record is marked `validated=false` and cannot be used for approval or export until a validation pass succeeds.
- **Integrity job:** `integrity_check_run` runs at least daily and after recovery; recomputes checks R-01..R-21, records `integrity_finding` rows, exposes counts as metrics, and raises a critical alert for critical findings (dangling approval/evidence/audit references, tenant-scope violations, GC of referenced objects).
- **Failure handling and visibility:** critical findings open incidents; blocking checks (activation, approval, export) fail closed; findings visible in the Operations Console with age and owner; recurring failures recorded in `data_gap_record` where telemetry is incomplete.
- Physical mechanism (FK vs trigger) and storage engine remain Step 4; the logical enforcement rules above are not deferred.

## 19. Key invariants

| # | Invariant | Enforced by | AC / FR |
|---|---|---|---|
| I-01 | Answered response has ≥ 1 citation with `validation_status='valid'`; abstained response has none | answer/citation rules | AC-46, AC-48, AC-52 |
| I-02 | Citation resolves to an existing document version + chunk; source fields copied at creation | FKs + provenance copy | AC-52, AC-55, FR-SRC-04 |
| I-03 | Index versions immutable; one active per (kb_id, doc_id); old versions resolvable | partial unique + insert-only | AC-55, FR-KB-05 |
| I-04 | Snapshot ingestion requires verified source_version and recorded licence; snapshot freezes licence/verification | checks + snapshot columns | AC-59, FR-SRC-02/10 |
| I-05 | Evaluation datasets/runs/reports/results carry `data_classification='evaluation'` and never enter production retrieval | checks + query scope | AC-64, FR-SRC-08 |
| I-06 | No approval execution without approved request matching action, target, environment and candidate | approval binding | AC-20, FR-APPR |
| I-07 | Registry change, source disable, snapshot boundary change, config change link to approved request | FK to approval_request | AC-59, FR-SRC-09/11 |
| I-08 | Audit events append-only, per-tenant chained, idempotent insert by event_id | unique + chain verification | AC-03, SEC-03 |
| I-09 | Every read of chunks/evidence/suggestions filtered by actor KB scope | kb_access_grant joins | AC-58, FR-KB-07 |
| I-10 | Missing telemetry is a gap record, never zero | data_gap_record + query layer | REL-06, AC-63 |
| I-11 | Versions/snapshots immutable; re-index/update append rows | insert-only | AC-62, AC-57 |
| I-12 | Quarantined items never enter index membership | quarantine gate | AC-57, AC-60 |
| I-13 | One tenant document per (tenant, source, source_page); shared snapshot pages have no tenant document FK | unique + schema | FR-SRC-02/04, AC-61 |
| I-14 | Index membership names the embedding; chunk, embedding, index, KB and tenant compatible; activation only after validation pass | index_version_chunk FKs + index_version validation state | AC-46, AC-55 |
| I-15 | Every answered/abstained request has one final sufficiency decision linked to its exact retrieval attempt with thresholds snapshot | sufficiency_decision unique/final | FR-QA-03, AC-53 |
| I-16 | Two active workflows of conflicting types on the same subject are impossible | workflow_conflict_rule check | FR-STATE-01 |
| I-17 | A retry never repeats a succeeded upstream stage; each stage has one succeeded row per item | partial unique + stage contract | AC-11, FR-STATE-01 |
| I-18 | Same idempotency key + same hash returns the stored result; different hash conflicts; no duplicate records on retry | idempotency_record unique | AC-10, FR-ING-05 |
| I-19 | Production retrieval only reads production-classified KBs and never evaluation datasets | classification checks | AC-64, AC-58 |
| I-20 | Claim evidence links resolve to chunks in the request KB scope and cited document versions | FKs + integrity job | FR-QA-06, AC-52 |
| I-21 | Citation belongs to the answer's request scope and valid source/version snapshot | FKs + validation | AC-52, AC-61 |
| I-22 | Failed gate blocks promotion and approval grant | gate checks | AC-18 |
| I-23 | Production release requires approved request bound to candidate and environment | approval binding | AC-20 |
| I-24 | Rollback success only after post-recovery verification; failed rollback records an incident | rollback state checks | AC-19 |
| I-25 | Approval quorum, distinct approvers, SoD, reauthentication, expiry, no self-approval | approval rules §12.3 | AC-20, FR-APPR-04 |
| I-26 | Outbox event ids correlate 1:1 with audit events; duplicate delivery creates no duplicate audit rows | unique event_id/outbox | SEC-03 |
| I-27 | Suppression always has expiry and APR-04 approval; scope validated; automatic end audited | alert_suppression checks | AC-25, FR-ALERT-03 |
| I-28 | Eval case belongs to the run's dataset; eval results stay evaluation-scoped; evaluation reads production index read-only only | composite FKs + scope | AC-64, AC-16 |
| I-29 | Object GC only when unreferenced, no legal hold, retention elapsed; purge via APR-05 with history | object_reference + purge checks | FR-KB-06, AC-21 |
| I-30 | Consequential configuration change is applied only under an approved `approval_request` bound to the change (action, target, environment, binding); automated checks alone never authorise application; applied changes are audited | config_change checks (R-19) + approval rules §12.3 | AC-21, FR-SEC-03, FR-APPR |
| I-31 | Every approval target resolves to a defined entity; a raw content grant or registry change cannot become effective without its linked approved request; creation order uses pre-allocated target ids to avoid circular dependency | target resolution §18 + R-20 | AC-20, AC-59, FR-SRC-11, FR-APPR |
| I-32 | Quarantine release and promotion after a failed verification are blocked unless an approved, unexpired request makes them valid (quarantine release via APR-07/`quarantine_release`; promotion via an active `verification_waiver` or an approved rollback under APR-08); automated checks cannot waive or release; waiver scope and expiry are mandatory and audited | R-21 checks + approval rules §12.3 | AC-57, FR-ING-07, FR-KB-06, AC-18, FR-DEPVER-02, APR-07, APR-08 |

## 20. State enumerations

**20.1 Document lifecycle:** `received → validated → quarantined | extracted → chunked → embedded → indexed → superseded | archived | deleted (soft)`; terminal `rejected`, `failed`.

**20.2 Source status:** `pending_verification → verified → indexed ↔ stale`, `failed`, `disabled`.

**20.3 Workflow states:** `queued → running → (paused | waiting_for_approval) → completed | failed | cancelled`.

**20.4 Job item states:** `received, processing, indexed, quarantined, failed, duplicate`.

**20.5 Stage states:** `pending, running, succeeded, failed, skipped, reused`.

**20.6 Approval states:** `pending → approved | rejected | expired | withdrawn | invalidated`; expiry default no action.

**20.7 Answer statuses:** `answered | abstained`; abstention reasons `out_of_scope, insufficient_evidence, contradictory_evidence, ambiguous_question`.

**20.8 Rollback states:** `pending → executing → verifying → verified | failed`.

**20.9 Alert suppression states:** `scheduled → active → expired | revoked`.

**20.10 Incident origins:** `alert_triggered, manually_reported, system_detected`.

**20.11 Data classification:** `production, evaluation, test`. **Deployment environment:** `development, staging, production`.

**20.12 Configuration change states:** `pending_approval → approved → applied | failed`; or `pending_approval → rejected | expired | withdrawn`; `approved → invalidated` when the binding changes before application.

**20.13 Approval-target states:** `raw_content_grant`: requested → active → expired | revoked (rejected from requested); `source_registry_change`: pending_approval → approved → applied | rejected | expired | withdrawn | invalidated.

**20.14 Verification waiver and quarantine-release states:** `quarantine_record`: open → released (only under approved APR-07 `quarantine_release` request) | rejected; `verification_waiver`: requested → active → expired | revoked | used (rejected/expired/withdrawn/invalidated from requested; only an active waiver permits promotion after a failed verification).

## 21. Retention and governance (OD-24, OD-06)

| Data class | Examples | Retention stance | Approval status |
|---|---|---|---|
| Source documents and versions | document_version, original file, extracted text | While source/KB exists and citations resolve; purge via APR-05 with tombstone | Proposed default; configurable under approved policy |
| Snapshots/manifests | snapshot, snapshot_page, source_page | For audit and citation resolution | Proposed default |
| Answers, claims, citations, evidence | answer, answer_claim, citation, evidence_bundle | Per evaluation/audit policy; raw content redacted | Configurable |
| Audit and approvals | audit_event, audit_head_anchor, approval_* | **Illustrative placeholder ≥ 1 year — not an approved policy** | Governance approval required before implementation |
| Telemetry | metric_point, log_record, span_record | Per data class, configurable, tenant-labelled | Placeholder pending Step 4/ops policy |
| Evaluation/benchmark | evaluation_dataset, eval_case, results, reports | Retained with dataset version | Evaluation scope only |
| Source registry/licence | source, source_version, source_registry_change | Life of source plus audit retention | Proposed default |
| Objects | stored_object, object_reference, object_purge_record | Per retention class; GC only when unreferenced | Configurable |

| Entity | Purpose | Key fields | Status |
|---|---|---|---|
| **retention_policy** | Records each data class's retention rule and governance state | `policy_id` PK, `tenant_id` nullable (null = platform default), `data_class`, `duration_value`, `duration_unit`, `source` (proposed_default/configurable/governance_required), `status` (proposed/approved), `approved_by`, `approved_at`, `approval_id` FK nullable, `notes` | Distinguishes proposed defaults from configurable settings and governance-approved policy; no retention value is final until approved |

## 22. FR/AC traceability appendix

### 22.1 FR groups → entities

| FR group | Data entities | Notes |
|---|---|---|
| FR-ING-01..09 | job_run, job_item, job_stage, document, document_version, document_metadata, quarantine_record, idempotency_record, object_reference, approval_request (quarantine_release) | FR-ING-09 config refs on document_version + index_version; quarantine release under APR-07/R-21 |
| FR-KB-01..09 | knowledge_base, kb_access_grant, document_kb, document, document_version, document_lifecycle_event, config_version, document_provenance, object_reference, object_purge_record | FR-KB-08 quotas are configuration |
| FR-SRC-01..12 | source, source_access_grant, tenant_source_enablement, source_registry_change, source_version, snapshot, snapshot_page, source_page, snapshot_diff, source_status_event, document_provenance | FR-SRC-11 via source_registry_change; FR-SRC-12 via source.last_checked_at/next_check_at/staleness_tolerance_seconds + status events |
| FR-QA-01..10 | question, question_kb_scope, retrieval_attempt, retrieval_evidence, sufficiency_decision, answer, answer_claim, answer_claim_evidence, citation | FR-QA-03 in sufficiency_decision; FR-QA-06 in answer_claim/answer_claim_evidence; FR-QA-07 conflict flags; FR-QA-08 premise_verdict; FR-QA-09 injection_flagged + audit_event |
| FR-QD-01..08 | suggestion, suggestion_evidence, suggestion_validation, job_run, job_stage | FR-QD-08 via job observability |
| FR-QUAL-01..10 | evaluation_dataset, eval_case, evaluation_run, evaluation_report, eval_case_result, answer_claim_review, answer_flag | FR-QUAL-10 in answer_claim_review |
| FR-STATE-01..05 | workflow_run, workflow_step, workflow_conflict_rule, job_run, job_item, job_stage, reconciliation_record, dead_letter_record, audit_event | FR-STATE-03 in reconciliation_record |
| FR-PERF-01..05, FR-OBS-01..05, FR-OBS-30 | metric_point, log_record, span_record, baseline_record | Logical telemetry; product Step 4 |
| FR-INT-01..06 | artifact, job_run, telemetry entities | Behavioural controls have no store |
| FR-HEALTH-01..04, FR-INFRA-01..04 | telemetry entities, data_gap_record, alert | Health derived from telemetry |
| FR-ALERT-01..07 | alert_rule, alert, alert_transition, alert_disposition, alert_suppression | FR-ALERT-03 in alert_suppression (mandatory expiry) |
| FR-INV-01..05 | incident, incident_alert, incident_service, incident_timeline_event, incident_annotation, corrective_action, evidence_bundle, evidence_item, evidence_export | FR-INV-04 in incident_annotation/corrective_action |
| FR-CICD-01..06, FR-REL-01..04, FR-DEPVER-01..03, FR-ROLL-01..05 | release_candidate, release_candidate_artifact, gate_result, release, deployment_event, rollback_record, verification_waiver, evidence_bundle | Pipeline definitions outside data model; failed-verification waiver via APR-08/R-21 |
| FR-VER-01..04 | artifact, version_diff, release_candidate_artifact, version_ids on records | FR-VER-04 in version_diff |
| FR-SEC-01..04, SEC-01..08 | actor, actor_role, role, capability, role_capability, actor_capability, kb_access_grant, source_access_grant, raw_content_grant, config_change, audit_event, object_reference, stored_object, retention_policy | Row-level scope enforcement at query layer; config_change approval gated (R-19, I-30) |
| FR-LOAD-01..05 | evaluation_dataset, evaluation_run (tagged suites), gate_result | Suite definitions are test assets |
| FR-API-01..06, FR-UI-01..04 | none directly; read/write over entities above | Behavioural; UI state not persisted beyond audit |
| FR-APPR-01..05, APR-01..08 | approval_request, approval_gate, approval_decision, audit_event, quarantine_record, verification_waiver | Approval schema embedded; APR-07 quarantine release and APR-08 verification waiver (R-21) |

### 22.2 Acceptance criteria → evidence entities

| AC | Evidence / data entities |
|---|---|
| AC-01, AC-02 | workflow_run, job_item, job_stage, evaluation_run, eval_case_result |
| AC-03 | audit_event, audit_verification_run, version_ids, correlation_id |
| AC-04 | baseline_record, workflow_run timings |
| AC-05, AC-06 | baseline_record, metric_point, answer.latency_ms/token fields |
| AC-07..AC-12 | job_item, job_stage, quarantine_record, dead_letter_record, idempotency_record, workflow_step, reconciliation_record (includes AC-08 missing data, AC-09 dependency outage) |
| AC-13, AC-14 | alert, alert_disposition |
| AC-15 | answer (invalid flags), evaluation_run, eval_case_result |
| AC-16, AC-17 | evaluation_run, evaluation_report, artifact, version_diff |
| AC-18, AC-19 | gate_result, release, deployment_event, rollback_record, verification_waiver (APR-08) |
| AC-20 | approval_request, approval_gate, approval_decision, audit_event, verification_waiver, quarantine_record (APR-07/APR-08) |
| AC-21 | config_change, stored_object, audit_event |
| AC-22 | gate_result, metric_point |
| AC-23, AC-24 | alert, evidence_bundle, evidence_item, evidence_export, incident_timeline_event |
| AC-25 | alert_suppression, alert_disposition |
| AC-26 | metric_point, alert |
| AC-46..AC-53 | question, question_kb_scope, retrieval_attempt, retrieval_evidence, sufficiency_decision, answer, answer_claim, answer_claim_evidence, citation, eval_case_result (includes AC-49 conflict, AC-50 premise) |
| AC-54 | suggestion, suggestion_evidence, suggestion_validation |
| AC-55 | answer, citation, retrieval_evidence, index_version, document_version |
| AC-56 | metric_point, log_record, span_record, answer.reason_code |
| AC-57 | document_lifecycle_event, quarantine_record, index_version, approval_request (quarantine_release) |
| AC-58 | kb_access_grant, question_kb_scope, tenant_id filters, telemetry tenant labels |
| AC-59 | source, source_version, source_registry_change, source_status_event |
| AC-60 | job_stage, index_version_chunk, quarantine_record |
| AC-61 | citation fields, document_provenance, source_version_label |
| AC-62 | snapshot, snapshot_page, snapshot_diff, source_page |
| AC-63 | source_status_event, alert, data_gap_record |
| AC-64 | data_classification on evaluation_dataset/evaluation_run, index separation, read-only production index access |

## 23. Open questions and governance (no assumption made)

| Ref | Open question | Status |
|---|---|---|
| Q-001..Q-012 | Existing tracker open questions (scope/thresholds/providers/pinned source versions/SLOs/approver roles/storage-cost/golden-set/redaction) | Tracked in `docs/iteration_tracker.md`; unchanged |
| Q-013 | Ownership and governance of registry changes for platform-scoped sources — **not invented** | Open; `owner_actor_id` nullable on platform sources |
| Q-014 | Original Step 2 prompt text after "- Ingestion" — content unknown; categories added from roadmap only | Open; owner confirmation pending |
| Q-015 | Retention values (including the ≥ 1 year audit placeholder) and legal-hold policy | Governance approval required |
| Q-016 | Approval policy details (required approver counts, reauthentication window, SoD exclusions per action) | Recorded per request as `approval_policy_version`; defaults need approval |
| Q-017 | Approval targets for APR-07 quarantine release and APR-08 verification waiver | **Resolved 2026-12-27** by approved amendment AM-01 applied in revision 0.6 (action/target types and `verification_waiver` entity defined) |

## 24. Data-model decisions (approved 2026-12-27; AM-01 applied in revision 0.6)

| DM | Decision (wording as approved in revision 0.5) | Owner decisions incorporated |
|---|---|---|
| DM-01 | Insert-only version rows; mutable pointers may update | OD-01, OD-07 |
| DM-02 | Shared platform source catalogue with tenant enablement/grants, tenant-owned RAG artefacts, tenant-labelled telemetry | OD-01, OD-03 |
| DM-03 | Citations copy source/version/URL/licence snapshot fields | OD-05 |
| DM-04 | Chunk/embedding/index membership names exact embedding; activation gated | OD-08 |
| DM-05 | Evaluation classification isolated; production index readable read-only | OD-03, OD-21 |
| DM-06 | job_run typed header + workflow_run single state authority + job_stage checkpoints | OD-07, OD-09, OD-10 |
| DM-07 | One idempotency_record linked to job/workflow | OD-10 |
| DM-08 | Per-tenant audit chain with anchored heads and verification | OD-18 |
| DM-09 | Approvals split request/decision with gates and binding; capabilities not roles | OD-02, OD-15, OD-16 |
| DM-10 | Soft delete + tombstone; purge via APR-05 | OD-05, OD-23 |
| DM-11 | stored_object + object_reference + purge record; product deferred | OD-06, OD-23 |
| DM-12 | source→version→snapshot→page→tenant document chain without shared-page tenant FK | OD-01, OD-04 |
| DM-13 | Telemetry logical, tenant-enforced, redaction metadata | OD-22 |
| DM-14 | JSON for extensible metadata only | OD-04 |
| DM-15 | In-transaction audit + outbox for cross-store events with idempotent delivery | OD-18 |
| DM-16 | Physical storage mapping deferred to Step 4 | AD-10 |

## 25. Constraints, boundary and status

- AD-01..AD-10 preserved as approved (unchanged). Requirements and acceptance criteria unchanged.
- Not produced: DDL, migrations, indexes, storage products (Step 4), API payloads/UI (Step 3), seed data.
- Produced in revision 0.4: restored `config_change` entity (§12.5), rule R-19, invariant I-30, state enumeration 20.12, entity-map and traceability entries; no other entity or owner decision changed. `corpus_policy` and `raw_content_grant_scope` remain unresolved references and were not modified (out of scope).
- Produced in revision 0.5: resolved approval target references — `raw_content_grant_scope` → `raw_content_grant`, `corpus_policy` → `source_registry_change` (`change_type='corpus_boundary'`); `raw_content_grant` and `source_registry_change` gained state and approval-binding constraints; §18 approval-target resolution and non-circular creation order; R-20; I-31; §20.13; header/history updated. No approval, quorum, SoD, binding or audit requirement weakened; no other entity changed; `corpus_policy` and `raw_content_grant_scope` no longer appear as target types.
- Produced in revision 0.6 (AM-01, approved 2026-12-27): `approval_request.action_type` adds `quarantine_release` and `verification_waiver`; `approval_request.target_type` and §18 resolution add `quarantine_record` and `verification_waiver`; new `verification_waiver` entity (§12.1) with mandatory `approval_id`, mandatory `expires_at`, one active waiver per release/check; `release.verification_waiver_id` optional FK; `quarantine_record` release constraint; R-21 and I-32; §20.14; traceability, Q-017 resolved; status updated. Additive only; approved revision 0.5 and DM-01..DM-16 unchanged.
- **Status: Approved — revision 0.5 and DM-01..DM-16 approved 2026-12-27; amendment AM-01 approved 2026-12-27 and applied as revision 0.6 (Q-017 resolved). Step 2 complete; Step 3 in progress (candidate awaiting owner approval). No schema implemented; no code, migrations or storage products produced.**
