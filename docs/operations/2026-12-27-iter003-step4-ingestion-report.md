# ITER-003 Step 4 — Knowledge Base, Documents and Shared Ingestion Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 Implementation Phase 1 — **Step 4 only** (knowledge base, documents and shared ingestion) |
| Document status | **Approved — 2026-12-27** by the project owner: Step 4 accepted with explicit deferral of quarantine release and new document-version replacement to Step 7 of ITER-003; both remain tracked as outstanding mandatory FR/API obligations (not complete) |
| Revision | 0.1 (2026-12-27) — Step 4 services, migration 0004, local ObjectStore, parser registry, shared pipeline, Celery/Valkey task configuration, KB/document/job/quarantine/reindex APIs, tests; **0.2 (2026-12-27) — owner approval and explicit deferral register added; recorded reindex/delete/bulk-reindex/Celery limitations preserved unchanged** |
| Date | 2026-12-27 |
| Approval of prior step | Step 1 approved 2026-12-27; Step 2 approved 2026-12-27; **Step 3 approved 2026-12-27**; **Step 4 approved 2026-12-27 with explicit deferral to Step 7**; Step 5 started only per owner instruction "Approve Step 4 with explicit deferral ... Begin Step 5 only." |
| Basis | ITER-003 plan Step 4; approved data model revision 0.6; approved API/UI contracts revision 0.3 (upload/job/version/quarantine KB APIs); FR-KB/FR-ING/FR-STATE; AC-07, AC-08, AC-10, AC-11, AC-12, AC-57 applicable subset; Step 2/3 security controls |

> Step 4 only has been implemented. No Step 5 retrieval/answering, Step 6 sources/evaluation, Step 7 UI, production embedding provider, production OIDC or full Reliability Platform work. No new dependencies were installed; all parser adapters use the existing stdlib/locked environment (deviation and rationale in §7). No Docker pruning/cleanup, no Git operations, no unrelated files. Q-001..Q-016 remain unresolved and Q-012/Q-016 are not invented.

## 1. Files changed

Created:
- `backend/services/object_store.py` — `ObjectStore` interface + `LocalFilesystemObjectStore` (atomic writes, sha256 digest, key-safe path resolution rejecting traversal/absolute keys).
- `backend/services/parsers.py` — parser registry with deterministic stdlib adapters for TXT, Markdown, HTML, CSV, JSON, DOCX, simple PDF text streams; structured `ParserError` codes.
- `backend/services/ingestion.py` — `IngestionService`: upload job/item creation, validation → extraction → chunking → embedding → index construction → index validation/activation stages, per-stage PostgreSQL checkpoints, deterministic test embeddings, local object storage, document metadata/lifecycle, quarantine, DLQ, interruption resume, recovery reconciliation and single-document reindex.
- `rag/celery_app.py` — Celery application using configured Valkey broker URL (queue `ingestion`, JSON serialization, acks_late, prefetch 1, eager switch).
- `backend/services/celery_tasks.py` — `rag.ingestion.process_item` task wrapper; PostgreSQL remains authoritative for state/checkpoints.
- `backend/api/ingestion_routes.py` — Step 4 HTTP routes and raw multipart upload parser (no new multipart dependency); permission/capability/KB-scope checks; idempotent upload; job polling/resume/reconcile; documents/chunks/reindex; quarantine list.
- `backend/db/sql/0004_ingestion_schema.sql`, `backend/db/migrations/versions/0004_ingestion_schema.py` — Alembic revision `0004_ingestion_schema` (down_revision `0003_api_roles`) adding:
  - `document_metadata`, `document_lifecycle_event` (append-only trigger) and `reconciliation_record` tables;
  - tenant RLS policies on all three new tables;
  - narrow `rag_app` SELECT/INSERT/UPDATE grants on the new tables only (no new approval-writer privilege).
- `tests/unit/test_step4_parsers_storage.py`
- `tests/integration/test_step4_ingestion_api.py`

Modified:
- `backend/api/app.py` — optional `ingestion_service` and `ingestion_dispatcher` wiring; registers Step 4 routes.
- `rag/config.py` — added `ingestion_eager` local development switch (default false; no production default behavior change).
- `configs/local.env.example` — unchanged in Step 4 (no new secrets/settings exposed).
- `scripts/export_openapi.py` — docstring generalised; artefact regenerated with 19 implemented paths (Step 3 + Step 4).
- `docs/api/openapi-3.1-draft.json` — regenerated Step 3+4 draft.
- `tests/integration/test_step2_data_approval_audit.py` — expected migration head `0004_ingestion_schema`.
- Reports/tracker/log/plan/README updates (this report; Step 3 approval record; tracker D-039/D-040 and v0.32/v0.33; phase log Entry 026; prompt record `2026-12-27-07-…`).

Unchanged: 0001/0002/0003 SQL/migrations; approved requirements/architecture/data model/API contracts; installed packages/requirements.lock; all Step 2/3 security controls; existing tests except migration head assertion.

## 2. Migration 0004 details

- New tables match the approved data model: `document_metadata` (per-version metadata), `document_lifecycle_event` (audit-style lifecycle transitions), `reconciliation_record` (records checked/duplicates/missing/inconsistencies/report object/status).
- `document_lifecycle_event` has a BEFORE UPDATE/DELETE trigger rejecting mutation (append-only).
- RLS enabled on all three tables:
  - `document_metadata` via document_version → document tenant;
  - `document_lifecycle_event` via document tenant;
  - `reconciliation_record` direct `tenant_id = app_current_tenant()`.
- `rag_app` receives only SELECT/INSERT/UPDATE on these three tables; `rag_approval_writer` receives no new privileges (evidence/approval writer boundary from Step 3 unchanged).
- Head revision is `0004_ingestion_schema`; downgrade removes only the three new tables/grants.

## 3. Step 4 implementation

1. **Knowledge base/document/version APIs and services:**
   - KB list/get/create/quota, KB document list, document detail (versions + lifecycle + metadata), document chunks, single-document reindex.
   - Upload accepts the approved multipart shape (`title`, `doc_type`, `metadata` JSON object, optional `version_label`, one or more file parts) with `Idempotency-Key` support; a custom stdlib multipart parser avoids installing `python-multipart`.
   - Validation rejects malformed metadata/unsupported formats/empty files/size quota and creates structured quarantine records; successful uploads create document/document_version/document_kb/document_metadata and lifecycle events.
   - KB access uses authenticated `Principal.authorized_kb_ids`; cross-tenant/unauthorised KB attempts return 403/404 without leaking existence; permissions require `upload_document`/`manage_document`/`manage_kb`/`manage_quarantine` capabilities and KB grants (KB create also requires `kb_admin` or `tenant_admin` role).
   - `LocalFilesystemObjectStore` writes atomically to a configured root with digest verification and rejects path traversal/absolute/backslash keys; `stored_object` records use explicit `local_dev_only` policy/key marker (no false production encryption claim).

2. **Shared ingestion pipeline and checkpoints:**
   - Stages: validation → extraction → chunking → embedding (deterministic test provider labelled `deterministic-test-embedding-model`/`test-v1`) → index_construction → index_validation_activation.
   - Every stage runs in its own RLS-scoped `rag_app` transaction and records `job_stage` attempt/idempotency key/checkpoint; one succeeded stage row per item/stage via unique index. Failed attempts record `supersedes_stage_id` and retain prior succeeded checkpoints.
   - Extraction persists extracted text, parser name/version, page/char counts and warnings; chunking persists offset-preserving chunks with heading paths and text objects; embedding stores vectors through object storage; index construction creates per-document immutable `index_version` + `index_version_chunk` rows; activation validates non-empty members, tenant/doc ownership and no open quarantine, then supersedes prior active versions before activating the new one (preserves the one-active index unique constraint).
   - Document lifecycle events: received → validated → extracted → chunked → embedded → indexed; extraction/validation quarantine → quarantined. Terminal job item states index/quarantine/duplicate/failed; workflow/job completion recorded.
   - Quarantine: invalid validation (empty file, unsupported format, missing metadata, size/quota) and extraction failures (corrupt/empty extraction) create `quarantine_record` with reason codes and no active index; corrupt/empty extraction leaves document in `quarantined`.
   - Duplicate prevention: same content digest already present in the tenant/KB becomes item state `duplicate` with `duplicate_document`, referencing existing document/version and creating no new document/chunk/embedding/index; API idempotency additionally reuses the stored 202 result for same key+payload and returns `409 idempotency_conflict` for changed payload.
   - Failure/DLQ/recovery: injected/unknown failures mark item/workflow failed, increment attempts, create `dead_letter_record` after `max_attempts`, and leave no active index; resuming skips succeeded stages (verified single succeeded row per stage), retries only the failed/later stage, resolves DLQ on success, creates a `reconciliation_record` with `trigger='recovery'`, and records workflow `resume_count`. Manual reconcile endpoint creates `trigger='manual'` records and stores report JSON.
   - Re-index: single-document reindex creates a new active `index_version` while marking the old superseded; old chunks/objects and old index memberships remain resolvable (AC-57 re-index subset).

3. **Celery/Valkey queue configuration:**
   - `rag/celery_app.py` builds a Celery app from `Settings.valkey_url` with default queue `ingestion`, JSON serializer, acks_late, prefetch 1, retry-on-startup, configurable eager mode.
   - `backend/services/celery_tasks.py` registers `rag.ingestion.process_item`; API upload dispatches item IDs after the authoritative job transaction commits; tests inject a deterministic in-process dispatcher (or `ingestion_eager=true`). No worker/broker process is started by the local API; PostgreSQL remains authoritative for state, checkpoints and idempotency.

4. **OpenAPI:** draft regenerated from the app (19 paths, now including KB/document/job/quarantine/reindex routes); bearer security scheme retained; no secrets.

## 4. Tests and actual verification results

Unit tests (`tests/unit/test_step4_parsers_storage.py`, 4 tests):
- ObjectStore roundtrip/digest/missing delete/path traversal rejection;
- parser adapters TXT/MD/HTML/CSV/JSON/DOCX/simple PDF, invalid encoding/corrupt/unrecognized format errors;
- chunking offsets/overlap/heading paths/empty text;
- Celery app queue/broker/eager/worker-loss config and task name.

Integration tests (`tests/integration/test_step4_ingestion_api.py`, 6 tests):
- happy path upload→index: 6 succeeded stages, metadata, extracted text object, chunks offsets/objects, embeddings, active index validation report, six lifecycle states, job/workflow completion, audit;
- invalid inputs + corrupt/empty extraction: four quarantine reason codes, zero chunks/active indexes for quarantined docs, workflow/job terminal;
- duplicate content no-op (same digest, new request) creates no new document/chunk/index and marks item duplicate;
- interruption/resume/DLQ/reconciliation: failure at activation leaves prior stages succeeded and no active index; second failure creates DLQ; final resume activates index, one succeeded row per stage, chunk/embedding counts unchanged, reconciliation `recovery/pass` zero findings, DLQ resolved, workflow resume_count 2;
- reindex: new active index version 2, old superseded, old chunk memberships/text objects preserved, audit event;
- API upload/polling/idempotency/quarantine/permissions plus KB list/quota/docs, chunks, jobs/stages/resume/reconcile/reindex, cross-tenant 403, missing token 401, no-capability 403, idempotency replay 202 same job and payload conflict 409.

Final verification run — `scripts/run_checks.sh --integration` run once after the last code change:
- ruff check: All checks passed
- ruff format --check: **92 files already formatted**
- mypy: Success — no issues found in **34 source files**
- pytest unit: **18 passed**
- pytest integration: **28 passed** (2 Step 1 + 14 Step 2 + 6 Step 3 + 6 Step 4)
- exit code 0; only the pre-existing Starlette TestClient anyio deprecation warning appeared. No new dependencies installed; no Docker pruning/cleanup; no Git operations.

## 5. Acceptance / requirement coverage (applicable Step 4 subset)

- AC-07/FR-ING-02 invalid/corrupt/empty/unsupported files rejected or quarantined with structured reason codes and 0 indexed artifacts — covered by service + API tests.
- AC-08 non-production/test embedding provider isolation — deterministic test provider used; no production provider claimed; evaluation/test KB isolation rules remain open for later steps.
- AC-10/AC-11 upload→index happy path, interruption does not cause partial indexing, retry/resume reuses succeeded stages and creates no duplicate work — covered.
- AC-12 reconciliation after recovery reports zero duplicates/missing/inconsistencies and persists report record — covered.
- AC-57 applicable lifecycle/reindex subset — document lifecycle events, terminal states, quarantine, and old-version resolvability after re-index covered; approval-bound delete/bulk re-index and UI presentation remain later work.
- FR-KB-08 quota hooks implemented as explicitly configured service limits (no production quota values invented; test limits only); quota endpoint reports configured/null limits and counts.

## 6. Remaining risks / open items

### 6.1 Owner-approved deferrals (2026-12-27) — outstanding mandatory obligations, NOT complete

| Deferred item | Target | Mandatory references | Status |
|---|---|---|---|
| `POST /quarantine/{id}/release` — quarantine release endpoint | Step 7 of ITER-003 | FR-ING-07 (M; AC-07, AC-24), FR-KB-06 (M; AC-57), APR-07, approved API contracts §3.3 (lines 106–107) and §4 approval bindings (`quarantine_release` targeting `quarantine_record`, line 287) | **Open — outstanding mandatory FR/API obligation; do not mark complete** |
| `POST /documents/{doc_id}/versions` — new document-version replacement upload (prior version retained) | Step 7 of ITER-003 | FR-KB-06 (M; AC-57), FR-ING-04 (M; AC-10..12), approved API contracts §3.3 (line 99) and action map (line 384) | **Open — outstanding mandatory FR/API obligation; do not mark complete** |

- Both obligations are tracked in `docs/iteration_tracker.md` under Outstanding Mandatory Obligations and in D-041; Step 7 must implement and verify them, or the owner must approve a formal scope/contract amendment.
- Recorded Step 4 limitations remain unchanged and preserved: single-document re-index only (no approval-bound delete/bulk re-index); no live Celery worker/Valkey broker integration test (in-process dispatcher used; PostgreSQL authoritative); parser stdlib deviation due to no unapproved dependency installation; local filesystem storage with `local_dev_only` marker; no encryption at rest in Step 4.
- The quarantine-list endpoint and single-document re-index are implemented; the release action and replacement-version upload are not implemented and are not marked complete.

- **Parser dependency deviation:** The approved Step 4 plan named pypdf/python-docx/trafilatura/markdown-it-py/tiktoken. Those packages are not in the approved Step 1 lock, and no new dependencies may be installed without approval. Step 4 uses stdlib adapters behind the registry contract. PDF extraction supports simple text streams (uncompressed/FlateDecode); complex/scanned/encrypted PDFs may quarantine as `empty_extraction`/`corrupt_document`. DOCX support is basic WordprocessingML text; HTML is stdlib parser; token counts are whitespace words, not tiktoken. Owner approval is needed before installing the pinned parser dependencies for broader format fidelity.
- **Local storage only:** Object storage is local filesystem with `local_dev_only` metadata; no encryption at rest/S3/KMS integration in Step 4 (encryption hook remains planned later; do not treat local files as production-encrypted).
- **Queue:** Celery task and Valkey broker config exist, but the verified test path uses an in-process dispatcher/eager mode; no live Celery worker/Valkey broker end-to-end test was run in this step. PostgreSQL job/stage tables are authoritative.
- **API gaps within the broader approved catalogue:** Quarantine release endpoint is not implemented in Step 4 (remains approval-bound/future; the writer role received no new privilege in migration 0004). New document version replacement (version_no > 1 upload) is not implemented; reindex creates new index versions for the current document version. Delete/bulk reindex approval workflows and UI presentation remain later steps. Session logout/revocation from Step 3 remains unimplemented.
- **Config/Q-001..Q-016:** Chunking size/overlap, embedding dimensions and test model are explicit test/local configuration, not production policy; quota limits are configuration hooks with no invented production values. Q-001..Q-016 (including quotas/retention/provider/evaluation isolation) remain unresolved.
- **Concurrency/scale:** Deterministic embedding provider and synchronous stage work are local-profile appropriate; real worker concurrency/outbox/retry scheduling and performance targets are Step 5/7 scope. No bulk/parallel load test.
- **Deleted/malformed doc refs / unrelated:** Pre-existing `docs/phase_execution_log.md` malformed table at line 118 and historical dangling refs remain out of scope.

## 7. Boundary and status

- **Done:** Step 4 KB/document/version/quarantine/job APIs and services, local ObjectStore, parser registry, six-stage ingestion pipeline with checkpoints/idempotency/DLQ, deterministic test embeddings, index activation/supersede, duplicate prevention, lifecycle/metadata/reconciliation records, Celery/Valkey configuration, OpenAPI draft update, unit + integration tests.
- **Not done:** Step 5 retrieval/answering, Step 6 source connectors/evaluation, Step 7 UI, production embedding provider, parser library installation, quarantine release endpoint, multi-version replacement uploads, approval-bound delete/bulk reindex, full production identity/logout.
- **Status:** Step 1, Step 2, **Step 3 approved/completed**; **Step 4 approved 2026-12-27 with explicit deferrals of quarantine release and new document-version replacement to Step 7 (both open, mandatory, not complete)**; **Step 5 complete — awaiting owner review**; Steps 6–7 not authorised. Q-001..Q-016 remain unresolved.
