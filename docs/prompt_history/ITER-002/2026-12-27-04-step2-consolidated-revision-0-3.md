# Prompt History — ITER-002 — Step 2 Data Model: Consolidated Revision 0.3 (Groups 1–4)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | ITER-002 / 2026-12-27-04 |
| Iteration / step | ITER-002 — Step 2 (Data Model), revision 0.3 — awaiting owner approval |
| Date | 2026-12-27 |
| Status | Executed — consolidated owner decisions Groups 1–4 applied; Step 2 NOT marked complete; DM-01..DM-16 not approved |
| Prompt source | `~/.hermes/pastes/paste_19_183404.txt` (verbatim, 16152 characters) |

## Prompt (verbatim)

````text
# PROJECT 08 — ITER-002 STEP 2: CONSOLIDATED DATA MODEL CORRECTIONS

You are working on the existing project:

`~/Desktop/rag-pipeline-performance-monitoring-system`

Your task is to revise the existing Step 2 data-model document from revision 0.2 to revision 0.3, incorporating the owner's review decisions from Groups 1–4.

This is a documentation and logical-design task only.

## 1. First inspect the existing project files

Read the latest versions of:

- `docs/architecture/2026-12-27-iter002-step2-data-model.md`
- `docs/architecture/2026-12-27-iter002-step1-system-architecture.md`
- `docs/iteration_tracker.md`
- `docs/phase_execution_log.md`
- Relevant ITER-002 prompt-history records.

Do not overwrite existing decisions or silently remove existing requirements.

Preserve approved architecture decisions AD-01 through AD-10, approved requirements, acceptance criteria, and existing traceability.

## 2. Group 1 — Tenancy, access, sources and document provenance

Apply the following owner-approved decisions and corrections.

### 2.1 Shared source catalogue

The owner selected a shared platform source catalogue.

- Maintain one platform-level copy of each predefined source and its shared snapshots.
- Multiple tenants may enable the same platform source concurrently.
- Each tenant must retain separate document records, chunks, embeddings, index membership, and citations.
- Shared source snapshots must not reference a single tenant's document version.
- Remove the unsafe nullable tenant document-version FK from shared `snapshot_page`, if present.
- Use `source_page` identity and tenant-side `document_provenance` or an equivalent explicit mapping to connect shared pages to tenant documents.

Enforce tenant isolation and prevent tenant-private sources or documents from being accessed by other tenants.

### 2.2 RBAC roles

Use these five initial predefined roles:

1. Tenant Admin
2. KB Admin
3. Contributor
4. Viewer
5. Auditor

Align the role catalogue and permission descriptions with these roles.

Do not introduce additional predefined roles merely to represent approval or operational permissions. Represent those permissions as separately configurable capabilities, subject to authorization and separation-of-duties rules.

### 2.3 Environment and data classification

Separate:

- Deployment environment: development, staging, production.
- Data classification/scope: production, evaluation, test.

Do not couple environment and data classification into one field.

Preserve evaluation isolation and prohibit evaluation datasets or evaluation results from entering production retrieval.

### 2.4 Tenant and source integrity

Specify enforceable consistency rules for:

- Tenant, knowledge base and source enablement.
- Tenant-private versus platform-shared source access.
- Source, source version, snapshot and source-page consistency.
- Registry grants and private-document access.
- Document and provenance ownership.

### 2.5 Upload provenance

Preserve the original uploaded file unchanged, alongside extracted and processed representations and version history, subject to approved retention and deletion policies.

Add or verify the following provenance fields:

- Original filename.
- Upload channel: UI, API or preloaded.
- Uploaded-by actor.
- Upload timestamp.
- Tenant and knowledge-base ownership.
- SHA-256 digest.
- Document version.
- Ingestion job reference and status.
- Explicit original-file stored-object reference.
- Separate extracted-text object reference.

### 2.6 Stored-object references

Use explicit stored-object references and enforceable relationships rather than relying on unvalidated object-key strings.

Ensure garbage collection cannot remove an object still referenced by citations, audit records, documents, reports or evidence bundles.

Keep platform-source registry change ownership as an unresolved governance question. Do not invent an owner.

## 3. Group 2 — Ingestion, RAG processing and workflow reliability

### 3.1 Independently resumable ingestion stages

The owner approved independently checkpointed, resumable ingestion stages with duplicate prevention.

Represent these stages explicitly:

1. Document validation.
2. Text extraction.
3. Chunk creation.
4. Embedding generation.
5. Index construction.
6. Index validation and activation.

Requirements:

- Preserve successfully completed stage outputs.
- Retry only the failed stage or necessary downstream stages.
- Use idempotency to prevent duplicate records.
- Record stage status, attempts, inputs, outputs and errors.
- Allow recovery from the last valid checkpoint.
- Activate an index only after successful validation.
- Ensure recovery is traceable and reconciled.

### 3.2 Chunk, embedding and index consistency

Enforce that:

- A chunk belongs to the correct document version.
- Its embedding belongs to that chunk.
- Index membership references the exact embedding used.
- The chunk, embedding and index version belong to a compatible tenant and knowledge base.
- Incompatible or stale versions cannot be activated.

### 3.3 Workflow concurrency

Review the current active-workflow uniqueness rule.

Avoid preventing unrelated workflow types from running concurrently on the same subject.

Define concurrency using subject and workflow type, with explicit conflict rules for operations that genuinely cannot coexist.

### 3.4 Idempotency

Choose one authoritative idempotency record and remove ambiguity between `job_run.idempotency_key` and a separate idempotency entity.

Explicitly link idempotency to the relevant job/workflow.

Enforce:

- Duplicate requests with the same key and same payload resolve safely.
- Reuse of a key with a different payload produces a conflict.
- Retries do not create duplicate documents, chunks, embeddings or index memberships.

### 3.5 Recovery checkpoints

Define which stage outputs can be reused after a failure.

For example, if embedding generation succeeded but index activation failed, recovery must not unnecessarily repeat extraction, chunk creation or embedding generation.

### 3.6 Answer and claim integrity

Add or verify:

- A unique constraint for the one-to-one answer/request relationship.
- `answer.decision_id` belongs to the same request as the answer.
- Multiple decision attempts can be retained, with the final decision explicitly identified.
- Claim-level supporting evidence uses a normalized relationship such as `answer_claim_evidence`, linking claims to chunks and citations.
- Tenant and KB consistency is enforced.

Do not rely solely on JSON arrays of chunk IDs for referential integrity.

### 3.7 Retrieval attempts

Allow the same chunk to appear in multiple retrieval attempts or index versions without uniqueness conflicts.

Scope retrieval evidence uniqueness appropriately by request, attempt and relevant index/version.

Preserve rank, score, retrieval attempt and whether the evidence was used in the final answer.

### 3.8 Question discovery and sufficiency

Ensure:

- Document-level suggestions reference the exact document version.
- Suggestion evidence belongs to the correct document and knowledge base.
- Validation decisions correspond to the relevant suggestion and evidence.
- Staleness is detected after document, chunking, embedding or retrieval configuration changes.
- Every sufficiency decision links to the exact retrieval attempt.
- Thresholds and configuration snapshots are retained.

Preserve strict abstention and citation-validation invariants.

## 4. Group 3 — Releases, approvals, audit, alerts and incidents

### 4.1 Human approval gate

The owner approved a human approval gate with automated validation.

No production release, rollback or consequential configuration change may execute without the required human approval, even if all automated checks pass.

Model this workflow:

1. Automated validation and quality gates.
2. Approval request with proposed action, risks and evidence.
3. Authorized human review.
4. Required approval decisions.
5. Controlled execution only after all checks and approvals succeed.
6. Post-execution health verification and audit evidence.

### 4.2 Approval integrity

Define:

- Required approver count or quorum.
- Required roles and scope validation.
- Distinct approver enforcement.
- Separation of duties.
- Requester self-approval restrictions.
- Expiry, rejection and withdrawal behavior.
- Reauthentication requirements.
- Exact binding between approval, action, target, environment and release candidate.

An approval must not authorize a different action or target from the one reviewed.

### 4.3 Release and rollback

Ensure release records identify exact code, model, prompt, embedding, index and configuration versions.

- Failed quality, security or performance gates block promotion.
- Rollback identifies the previous known-good release.
- Record rollback duration and verification against a healthy baseline.
- Do not mark rollback successful until post-recovery verification passes.
- Failed rollback must produce an incident or escalation record.

### 4.4 Audit-chain integrity

Strengthen Section 20.

Do not defer all logical audit-integrity decisions to Step 4.

Define:

- Exact fields included in the hash input.
- Canonical serialization and encoding.
- Hash algorithm and version identification.
- Sequence allocation and concurrent-write handling.
- Append ordering and event identity.
- External head-anchor protection.
- Verification cadence.
- Integrity mismatch behavior and critical alerting.
- Evidence of verification results.

Physical storage technology remains deferred to Step 4.

Ensure audit-outbox event IDs correlate uniquely with audit events and duplicate delivery cannot create duplicate audit records.

### 4.5 Alert suppression

Resolve the contradiction between `auto_expire` and the invariant requiring automatic expiry.

- Make expiry mandatory.
- Require an expiry timestamp.
- Require APR-04 approval.
- Retain justification, scope and actor information.
- Automatically restore alert evaluation after expiry.
- Audit creation, extension and termination.
- Prevent indefinite suppression.

Validate the polymorphic suppression target.

### 4.6 Incident origin and evidence

Add an explicit incident origin, such as:

- Alert-triggered.
- Manually reported.
- System-detected.

Do not rely on a manual-report flag that is not actually represented in the entity.

Preserve affected services, versions, timeline, root cause, impact, corrective actions and recovery evidence.

Strengthen evidence bundles:

- Define permitted evidence reference types.
- Use validated references to existing records or stored objects.
- Preserve evidence digests.
- Validate completeness before export.
- Preserve redaction-policy version and export-access records.

## 5. Group 4 — Evaluation, telemetry, retention, security and integrity

### 5.1 Evaluation against production index

The owner explicitly approved this design:

Evaluation may perform read-only testing against an exact immutable production index version.

Keep the following isolated in evaluation scope:

- Evaluation datasets.
- Evaluation execution records.
- Evaluation reports.
- Per-case results.

Requirements:

- Record the exact production index version and configuration used.
- Permit read-only access only.
- Never permit evaluation writes or datasets to contaminate production.
- Preserve evaluation-to-index traceability and reproducibility.
- Ensure every evaluation case belongs to the dataset referenced by its evaluation run.
- Prevent evaluation datasets from being referenced by production retrieval.

Do not interpret evaluation storage isolation as a prohibition on read-only evaluation against a production index.

### 5.2 Telemetry tenant isolation

Strengthen metrics, logs and traces:

- Enforce tenant identity during ingestion and querying.
- Do not rely only on dashboard filtering.
- Prevent arbitrary or spoofed tenant labels.
- Redact sensitive content before logs and traces are persisted.
- Preserve tenant-scoped access and partitioning.
- Missing telemetry must be represented as a gap, never as zero.

### 5.3 Stored-object security

Add or verify:

- Encryption-at-rest metadata/policy.
- Key-version metadata.
- Explicit object references.
- Digest verification.
- Legal-hold enforcement.
- Safe garbage collection only after checking all protected references.
- Recoverable deletion and purge audit history.

Do not select a specific object-storage product in this step.

### 5.4 Referential integrity

Review and strengthen the enforcement strategy for:

- `workflow_run.subject_type/subject_id`.
- `approval_request.target_type/target_id`.
- `evidence_item` references.
- Evaluation run and case dataset consistency.
- Document, chunk, embedding and index ownership.
- Tenant and knowledge-base consistency.

Where physical foreign keys are impractical, define closed reference types, validation behavior, integrity-job cadence, failure handling and operational visibility.

Do not leave important integrity requirements as vague application-level checks.

### 5.5 Retention and governance

Keep the illustrative audit retention period of at least one year explicitly marked as a placeholder, not an approved policy.

Distinguish proposed defaults, configurable settings and policies requiring governance approval.

Retain unresolved governance questions, including platform-source registry change ownership and the original truncated Step 2 prompt requirements.

Do not silently invent answers.

## 6. Cross-document consistency

Update:

`docs/architecture/2026-12-27-iter002-step2-data-model.md`

Set the next revision to 0.3 and update its revision history.

Update only the relevant records in:

- `docs/iteration_tracker.md`
- `docs/phase_execution_log.md`

Create a new prompt-history record under:

`docs/prompt_history/ITER-002/`

Use a filename that follows the existing naming convention and clearly identifies this consolidated revision 0.3 correction.

The new prompt-history record must contain:

- The complete prompt used.
- Summary of changes made.
- Owner decisions incorporated.
- Validation results.
- Outstanding questions and decisions.
- Files changed.
- Confirmation of restrictions followed.

Do not rewrite or delete prior prompt-history records.

## 7. Validation required

After editing, perform a read-only consistency audit.

Report:

1. Every correction made from Groups 1–4.
2. All owner-approved decisions reflected correctly.
3. Entity and relationship changes.
4. Tenant isolation and source-sharing consistency.
5. Ingestion resumability and idempotency.
6. RAG answer, claim, citation and sufficiency integrity.
7. Approval, release and rollback state integrity.
8. Audit-chain and outbox consistency.
9. Alert suppression and incident integrity.
10. Evaluation isolation with read-only production-index access.
11. Telemetry isolation and redaction.
12. Stored-object references, encryption metadata and GC safety.
13. Retention placeholders and unresolved governance questions.
14. FR/AC traceability coverage and any gaps.
15. Contradictions, duplicate fields, dangling references and ambiguous constraints.

Do not claim that a validation passed unless it was actually performed.

## 8. Strict restrictions

- Do not write application code.
- Do not write SQL DDL or migrations.
- Do not install dependencies.
- Do not create or modify virtual environments.
- Do not download or ingest documents or datasets.
- Do not create seed data.
- Do not start ITER-002 Step 3.
- Do not select storage products or finalize Step 4 decisions.
- Do not initialize Git.
- Do not commit or push.
- Do not modify unrelated projects or files.
- Do not change the approved Step 1 architecture without explicit authorization.

## 9. Final status

This task is authorized only to prepare a revised logical data-model document.

Step 2 must remain:

**Awaiting owner approval — revision 0.3.**

Do not mark Step 2 complete.
Do not mark DM-01 through DM-16 approved.
Do not start Step 3.

Stop after producing the revised documentation and validation report. Wait for the owner's review and explicit approval.
````

## Outcome

### Summary of changes made (revision 0.2 → 0.3)

`docs/architecture/2026-12-27-iter002-step2-data-model.md` rewritten to revision 0.3 (570 lines), preserving AD-01..AD-10, approved requirements and acceptance criteria.

### Owner decisions incorporated (Group 1 — tenancy, access, sources, provenance)

- **Shared source catalogue (OD-01):** one platform copy per predefined source and its shared snapshots (`source.scope='platform'`); multiple tenants enable concurrently via `tenant_source_enablement`; tenant-owned documents, chunks, embeddings, index membership and citations; removed the nullable tenant document-version FK from shared `snapshot_page`; tenant link is `document.source_page_id` + tenant `document_provenance` through `source_page`; tenant-private sources/documents cannot be accessed by other tenants (R-01..R-10).
- **RBAC (OD-02):** five predefined roles only — Tenant Admin, KB Admin, Contributor, Viewer, Auditor; approval and operational permissions modelled as configurable capabilities (`capability`, `role_capability`, `actor_capability`) with authorisation and SoD rules; `kb_access_grant.subject_type` no longer includes `tenant`.
- **Environment vs classification (OD-03):** deployment environment (development/staging/production) kept separate from data classification (production/evaluation/test); replaced `is_production`, `data_scope`, `storage_scope` with `data_classification`; evaluation isolation preserved.
- **Integrity (OD-04):** rules R-01..R-18 for tenant/KB/source enablement, private vs shared access, source/version/snapshot/page consistency, registry grants and document provenance ownership.
- **Upload provenance (OD-05):** original filename, upload channel, uploaded-by actor, upload timestamp, tenant/KB ownership, SHA-256 digest, version, job reference, explicit original-file stored-object reference, separate extracted-text reference; original file immutable.
- **Stored objects (OD-06):** explicit FKs to `stored_object` plus `object_reference` registry; GC blocked while referenced, under legal hold or within retention; `object_purge_record`; platform registry-change ownership left open (Q-013).

### Group 2 — ingestion, RAG processing, workflow reliability

- **Resumable stages (OD-07):** `job_stage` records six stages (validation, extraction, chunking, embedding, index construction, index validation and activation) with status, attempt, inputs, outputs, errors, checkpoint, unique idempotency key and one succeeded row per item/stage.
- **Chunk/embedding/index consistency (OD-08):** embedding belongs to chunk; index membership names exact embedding; tenant/KB/classification/config compatibility checks; activation only after `validation_result='pass'`.
- **Concurrency (OD-09):** active uniqueness now per (`workflow_type`, `subject_type`, `subject_id`); `workflow_conflict_rule` declares genuine conflicts.
- **Idempotency (OD-10):** single `idempotency_record` (unique tenant/scope/key) linked to job/workflow; `job_run.idempotency_key` removed; same key + same hash returns the stored result; different hash conflicts; retries create no duplicates.
- **Recovery (OD-11):** reuse completed stage outputs; only failed and downstream stages re-run; mismatch forces re-execution.
- **Answer/claim integrity (OD-12):** `answer.request_id` unique; composite FK to the final `sufficiency_decision` for the same request; claim evidence normalised in `answer_claim_evidence` (JSON chunk-id array removed).
- **Retrieval attempts (OD-13):** `retrieval_attempt` per request; evidence unique per (attempt, chunk); rank, score, attempt, used flag retained.
- **Suggestions/sufficiency (OD-14):** document-scope suggestions require exact `doc_version_id`; `suggestion_validation` and evidence `validation_id`; staleness invalidation on document/config change; every sufficiency decision linked to its attempt with thresholds and config snapshot; strict abstention and citation invariants preserved.

### Group 3 — releases, approvals, audit, alerts, incidents

- **Approval gate (OD-15):** automated gates → approval request (proposed action, risks, evidence, bound gates via `approval_gate`) → authorised human review → quorum decisions → controlled execution → post-execution verification and evidence; production release, rollback and consequential config change require approval even when checks pass.
- **Approval integrity (OD-16):** `required_approvals` quorum; required roles; unique (approval, approver) distinct approvers; separation of duties and no self-approval; mandatory `reauthenticated_at`; expiry/rejection/withdrawal; `binding_digest` invalidates approval when action/target/environment/candidate changes.
- **Release/rollback (OD-17):** release candidate pins code, model, prompt, embedding, index and config versions; failed gates block promotion; rollback targets `is_known_good` release; verified only after post-recovery verification; `failure_incident_id` for failed rollback.
- **Audit chain (OD-18):** exact hash input fields, canonical JSON (sorted keys, UTF-8, no whitespace, null markers), SHA-256 with `hash_alg`/`hash_format_version`, per-tenant sequence allocation and serialisation, `audit_head_anchor` external anchors, verification cadence, mismatch → critical alert/incident and block approvals; `audit_verification_run` evidence; outbox event id 1:1 with audit event and idempotent insert.
- **Suppression (OD-19):** expiry mandatory (`expires_at NOT NULL`), optional expiry flag removed, APR-04 approval mandatory, justification/scope/actor retained, automatic restore and audited creation/extension/termination; scope validated against `scope_type`.
- **Incident/evidence (OD-20):** `incident.origin` enum, `reported_by_actor_id`, `incident_service`, `corrective_action`; evidence item closed types, validation, digests, `completeness_state`, `evidence_export` records.

### Group 4 — evaluation, telemetry, retention, security, integrity

- **Evaluation (OD-21):** `evaluation_run` may read an exact immutable production index version (`index_access_mode`, `index_manifest_digest_snapshot`) read-only; datasets, runs, reports, results `data_classification='evaluation'`; case belongs to run dataset via composite FKs; production retrieval never references eval datasets.
- **Telemetry (OD-22):** tenant identity enforced at ingestion and query (authenticated credentials, not client labels); redaction state and policy version before persistence; gaps never zero.
- **Stored objects (OD-23):** encryption-at-rest policy, key id/version, digest verification, legal hold, GC safety, recoverable deletion and purge history.
- **Referential integrity (OD-24):** closed reference type lists, write-time validation, `integrity_check_run` daily/after recovery, `integrity_finding`, failure handling and Operations Console visibility.
- **Retention/governance:** `retention_policy` with proposed_default/configurable/governance_required states; ≥ 1 year audit retention explicitly marked illustrative placeholder; Q-013..Q-016 recorded (platform registry ownership, truncated prompt, retention, approval policy).

### Validation results (performed read-only after editing)

- Data-model document: 570 lines; no dangling FR or AC references; all 45 AC IDs cited; 75/156 FR IDs cited (remaining are behavioural/interface/test/NFR items mapped by group in §22); no duplicate entity definitions (98 entity rows); no malformed table rows.
- Structure checks: shared `snapshot_page` has no tenant document-version FK; `auto_expire` absent; `job_run.idempotency_key` absent; JSON `supporting_chunk_ids` array absent; five role codes present; `data_classification` and `environment` separated; capability/role/approval/quorum/binding entities present; retention_policy and Q-013..Q-016 present.
- Tracker: Q-013..Q-016 added, D-019 added, change log v0.12, step-2 row and roadmap state revision 0.3 awaiting approval.
- Phase log: Entry 008 appended.
- `doc_checks.py docs`: 45 AC IDs defined, 0 dangling in the seven root docs; zero whole-row [preserved] tags; table counts intact.
- Prompt verbatim match against `paste_19_183404.txt`: verified (16,152 chars).

### Outstanding questions and decisions

- Step 2 remains **Awaiting owner approval — revision 0.3**; DM-01..DM-16 NOT approved.
- Q-013 platform-source registry-change ownership open; Q-014 truncated Step 2 prompt bullets open; Q-015 retention/legal hold; Q-016 approval policy defaults; Q-001..Q-012 unchanged.
- Storage technology, DDL and physical FK mechanisms deferred to Step 4; Step 3 not started.

### Files changed

- `docs/architecture/2026-12-27-iter002-step2-data-model.md` (revision 0.3)
- `docs/iteration_tracker.md` (D-019, Q-013..Q-016, step approval row, roadmap, change log v0.12)
- `docs/phase_execution_log.md` (Entry 008)
- New: `docs/prompt_history/ITER-002/2026-12-27-04-step2-consolidated-revision-0-3.md`

### Confirmation of restrictions followed

No application code, no SQL DDL or migrations, no dependencies installed, no virtual environments, no documents or datasets downloaded or ingested, no seed data, Step 3 not started, no storage product selected, no Git initialisation, no commit or push, no unrelated files modified, Step 1 architecture unchanged. Prior prompt-history records not rewritten or deleted.
