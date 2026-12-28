# ITER-002 Step 5 — Component-Level Design and AC Verification Mapping

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-002 — Architecture and Solution Design (Step 5 of the approved roadmap) |
| Step scope | Roadmap item 5: "Translate FR/NFR into component-level design and map each AC to a verification method." |
| Document status | **Approved — 2026-12-27** by the project owner: Step 5 approved (revision 0.1; no conditions stated); Step 5 complete; Step 6 in progress |
| Revision | 0.1 (2026-12-27) — initial Step 5 design and AC verification mapping; **approved 2026-12-27 by the project owner: Step 5 complete** |
| Date | 2026-12-27 |
| Basis | Approved ITER-001 requirements (FR, NFR, INF, REL, SEC, APR), acceptance criteria (AC-01..AC-26, AC-46..AC-64) and test catalogue T-01..T-24; approved Step 1 architecture AD-01..AD-10; approved Step 2 data model revision 0.6 (DM-01..DM-16, AM-01); approved Step 3 API/UI contracts revision 0.3 (APIC-01..APIC-14, UIV-01..UIV-11); approved Step 4 technology baseline TD-01..TD-20; tracker Q-001..Q-017 (Q-017 resolved) |
| Approval | Approved 2026-12-27 by the project owner ("Approve Step 5 and begin Step 6"); no conditions stated |
| Not in this step | Application code, OpenAPI artefact, DDL/migrations, test implementation, installation/downloads, Git operations, execution of verification, answers to open questions, Step 4 revision or requirements changes |

> This document translates the approved requirements and non-functional targets into component-level design decisions and defines **how every acceptance criterion will be verified**. It is a design document: no code, schema DDL, configuration or test has been produced or run. All numeric targets are the approved/proposed values in `docs/acceptance_criteria.md`; no measured results exist yet. **Open questions Q-001..Q-016 remain unresolved and are not silently assumed**; where a design needs a value that is not approved, it reads an explicitly versioned configuration field and the associated question remains open (§6).

## 1. Inputs, conventions and open-question handling

- Requirements reviewed: FR-ING-01..09, FR-INT-01..06, FR-STATE-01..05, FR-HEALTH-01..04, FR-PERF-01..05, FR-OBS-01..05, FR-OBS-30, FR-QUAL-01..10, FR-ALERT-01..07, FR-INV-01..05, FR-INFRA-01..04, FR-CICD-01..06, FR-REL-01..04, FR-VER-01..04, FR-DEPVER-01..03, FR-ROLL-01..05, FR-SEC-01..04, FR-LOAD-01..05, FR-API-01..06, FR-APPR-01..05, FR-UI-01..04, FR-KB-01..09, FR-QA-01..10, FR-QD-01..08, FR-SRC-01..12; NFR-PERF-01..03, NFR-SCALE-01..02, NFR-AVAIL-01, NFR-SEC-01..03, NFR-OBS-01, NFR-MAINT-01..02, NFR-PORTAB-01, NFR-USE-01, NFR-COST-01, NFR-DATA-01, NFR-TEST-01; INF-01..10, REL-01..10, SEC-01..08, APR-01..08.
- Acceptance criteria register: AC-01..AC-26 and AC-46..AC-64 (45 criteria; the intervening range 27–45 is reserved and unused). Test catalogue T-01..T-24 is mapped where relevant.
- Design conventions: all service APIs are the approved `/api/v1` contracts (APIC-01..APIC-14); identifiers and states are from data model revision 0.6; all mutations follow the audit rule (APIC-13, DM-15); all consequential actions require the approved approval binding (APIC-05, DM-09/AM-01); all reads are tenant/KB-scoped (SEC-01..03, FR-KB-07). Technology names refer to TD-01..TD-20.
- Open-question rule: configuration inputs that depend on an open question are stored as versioned configuration (`config_version` or alert/approval policy version) and are explicitly flagged; no value is silently invented. §6 lists every open question with its design impact and status.

## 2. Component-level design

Each subsection gives responsibilities, internal modules/sequence, interfaces, state/transaction boundaries, failure/security behaviour and verification-relevant evidence. The design does not add entities or endpoints beyond the approved Steps 2–3; any needed refinement must return to the owner.

### 2.1 RA-UI — Streamlit operational UI (UIV-01..UIV-11, TD-03/04)

- **Modules:** authentication/session adapter (OIDC authorization-code login via Streamlit server-side flow; session token held server-side, never exposed to the browser); API client wrapper (injects `X-Request-Id` and bearer token; maps `/api/v1` error envelopes to plain-language messages); page modules matching the approved views (Overview/Health, Knowledge Bases, Documents & Upload, Document detail, Ask, Answer detail, Suggestions, Quality review, Sources, Evaluations, Releases & Deployments, Approvals queue, Approval detail, Alerts, Incidents, Audit, Config & Governance; UIV-01..UIV-11); shared components for citation/abstention/conflict panels, evidence viewer, approval decision form and state banner.
- **Flow:** every user action maps to the approved API contract in Step 3 §5.6; no direct database/storage access. Navigation and action enablement are derived from `/me` roles, capabilities and KB scope. Job submissions show `202` state and poll job/approval resources; polling interval is configuration (UIV-09; not hardcoded).
- **Approval UX:** approval detail must load evidence and gates before decision controls enable; decision requires rationale and a fresh step-up assertion from `POST /session/reauthenticate`; self-approval, expired, invalidated, gate-failed, evidence-not-ready and binding-mismatch states render explicit messages and disable submission. A disabled control is never the only enforcement; RA-API re-checks (APIC-05).
- **State handling:** the approved §5.3 state matrix applies to every view (loading, empty, partial/degraded with gaps, stale, error, permission denied, session expiry with preserved-but-locked form, approval required, evidence not ready, conflict). Empty vs zero vs missing data are distinct; no fabricated zeros (REL-06, AC-63).
- **Accessibility/session:** native widgets, visible focus, keyboard order, semantic labels, non-colour status, 200% zoom at 1366×768; Playwright + axe-core verification planned in Step 5 AC mapping; session timeout metadata from `/me`; no tokens in browser storage (FR-UI-01..04; UIV-07/08; RK-01).
- **Evidence:** UI test reports (accessibility/keyboard/session), contract tests for UI-to-API action map, audit events for UI-initiated mutations (APIC-13).

### 2.2 RA-API — application API service (APIC-01..APIC-14, TD-01/02/04)

- **Modules:** FastAPI app with routers by approved endpoint group (session/identity, operations/health/telemetry, KB/documents, jobs, sources, questions/answers, suggestions, evaluation, releases/deployments/waivers, approvals/governance, alerts/incidents/evidence, audit); middleware chain: request/correlation ID → OIDC JWT validation (issuer/audience/signature/expiry, JWKS cache, no token logging) → tenant/role/capability authorisation → KB scope resolution → Pydantic request validation → idempotency check (`Idempotency-Key` + payload hash) → rate/size limits → handler; response envelope and `X-Request-Id`; OpenAPI 3.1 generated from the approved contracts (APIC-10).
- **Orchestration boundary:** RA-API never performs model or retrieval logic; it calls RA-KB/RA-ING/RA-ANS/RA-RET/RA-QD/RA-EVAL/RA-AUDIT/RP-* through internal interfaces, enforces input/authorisation rules and records audit events for mutations (APIC-13). Internal calls carry the correlation ID and act on behalf of the authenticated actor; service identities are least-privilege.
- **Consequential endpoints:** before executing, server verifies approved `approval_request` state, action/target/environment binding digest, quorum, expiry, invalidation, gate pass and required validated evidence; mismatches return `409 binding_mismatch`, `409 approval_not_pending`/`approval_expired`/`gate_not_passed`/`evidence_not_ready`, `403 self_approval_forbidden`, `401 step_up_required`; no bypass exists (APIC-05/APIC-08, FR-APPR-01..05).
- **Validation/errors:** stable error envelope and code table (Step 3 §4.6/§4.7); abstention is a 200 answered-by-RA-ANS path; partial/degraded responses use `{data, degraded, gaps[]}`; 503 only when no payload can be built; `Idempotency-Key` conflicts return 409; malformed/unknown vs unauthorised scope ids follow the approved 422/403 rules.
- **Transactions/audit:** for same-store mutations, write `audit_event` in the same transaction or `audit_outbox` atomically (DM-15); rejections/unauthorised attempts are audited; no audit update/delete API; audit read/export endpoints are read-only and capability/role restricted (APIC-12/APIC-13).
- **Resilience:** per-dependency timeouts, bounded retries (idempotent only), circuit breakers for provider/internal calls; no synchronous call to monitoring plane in serving path (AD-05); health/ready minimal endpoints are unauthenticated liveness only; detailed health is authenticated (Step 3 §3.2).
- **Verification hooks:** OpenAPI contract tests, invalid/missing/duplicate request suites (AC-07/08/10), approval bypass tests (AC-20), error-envelope tests, tenant isolation tests (AC-58), audit completeness checks (AC-03).

### 2.3 RA-KB — knowledge-base and document service (FR-KB-01..09, FR-SRC-04, TD-05/06/07)

- **Modules:** KB registry (owners, classification, scope, configuration versions); access grants (`kb_access_grant`); document registry and immutable versions; upload metadata and provenance; stored-object references; chunk records; index-version pointers; lifecycle events; quarantine and re-index request handling.
- **Upload/version sequence:** validate request metadata and quota → persist document/version rows with `content_digest` SHA-256, original filename, channel, actor and timestamp → store original file via ObjectStore driver and record explicit `object_reference` (production object-lock when protected) → enqueue shared RA-ING job → return 202 per-item states. Original files are immutable and never overwritten; extracted text is a separate object; supersession appends a new version (FR-ING-01/02/04, FR-KB-04/05; DM-01/DM-11).
- **KB/document transactions and invariants:** unique version numbers, tenant consistency, KB–document classification equality, quarantine blocks index membership, index version immutability, citation-to-version retention (R-09..R-13, I-03/I-12; FR-KB-05/06). Document deletion/restore/archive requires recorded approval where applicable (APR-05); soft delete + tombstone; deleted documents never appear in answering; old citations remain resolvable to preserved versions (AC-57, AC-55).
- **Stored objects:** all references explicit (FK/`object_reference`); GC pre-checks active references/legal hold/retention/approved purge (I-29); local filesystem driver only for development/tests; production requires object-lock/retention-capable S3-compatible store (TD-07).
- **Interfaces:** `/knowledge-bases`, `/documents`, `/documents/{id}/versions`, `/chunks`, `/quarantine`, `/jobs` status endpoints per Step 3; all reads KB/tenant scoped.
- **Evidence:** lifecycle transition report, quarantine records, approval records, post-delete zero-result checks, version/citation resolution checks (AC-57, AC-55).

### 2.4 RA-ING — shared ingestion pipeline and workers (FR-ING-01..09, FR-STATE-01..04, TD-08/14)

- **Pipeline:** one shared pipeline for uploads and preloaded sources. Stages with explicit checkpoints in `job_stage`: `validate` (format/size/quota/tenant) → `extract` (parser adapter; empty/failed extraction quarantined) → `chunk` (deterministic chunker using recorded chunking config; offsets/hashes) → `embed` (provider adapter; batching; retry/circuit breaker; usage metadata) → `index_construction` (immutable index_version rows and membership naming exact embedding) → `index_validation_activation` (count/hash/config/tenant/classification checks; atomic active-pointer switch).
- **Execution model:** Celery queues by workflow family; PostgreSQL is authoritative for `workflow_run`/`job_run`/`job_stage` state, checkpoints, idempotency and dead letters. Tasks are at-least-once; a retry reuses succeeded stage outputs and never repeats a succeeded stage; same idempotency key + same payload returns the existing result; different hash conflicts (FR-ING-05, FR-STATE-02, I-17/I-18). Exhausted retries write `dead_letter_record`; manual resolution is audited.
- **Failure behaviour:** parse failure/empty extraction/unsupported type/size → per-item `rejected`/`quarantined` with reason code, never partial indexing; provider outage pauses/retries with backoff, serving not blocked (AD-05); worker crash resumes from last succeeded checkpoint; duplicate workers cannot create duplicate chunks/embeddings/memberships (AC-10/11/12).
- **Index version activation:** new index version starts inactive; only a validated, fully constructed version may become active; old versions remain read-only for citations; no mutation of published versions (AD-08, FR-KB-05).
- **Evidence:** stage records per item, quarantine/dead-letter records, resume/interrupt tests, duplicate/reconciliation tests (AC-07..12, AC-57, AC-60).

### 2.5 RA-SRC — preloaded source manager (FR-SRC-01..12, AC-59..AC-63, TD-08/14)

- **Modules:** source registry (publisher, canonical location, pinned version, licence and reference, target KB, access scope, enabled state, owner, cadence, checksum); licence/version gate; fetch client; snapshot manifest builder; page-diff; status/event recorder; scheduler integration (Celery Beat).
- **Flow:** scheduled/manual sync checks registry enablement, pinned version and verified licence before any fetch; only registry-approved locations and egress allow-list are fetched (SSRF/private-address protections; timeouts; maximum sizes; content-type checks); failures record `source_status_event` with reason and mark source `failed`; other sources continue. Snapshot is immutable with manifest/page digests; unchanged re-ingestion yields zero new chunks (FR-SRC-02..07, AC-62).
- **Pipeline reuse:** successfully fetched pages enter the same RA-ING pipeline; validation/extraction/quarantine parity with uploads is mandatory (FR-SRC-03, AC-60). Shared platform source catalogue is read-only for tenants; tenant enablement binds source to KB (`tenant_source_enablement`), platform snapshot pages never carry a tenant document FK; tenant-private sources are tenant-only (DM-02/OD-01).
- **Governance:** registry changes follow `source_registry_change` with approval binding and `corpus_boundary` target for corpus changes (FR-SRC-09..11; AM-01 context); platform ownership remains Q-013 open. Status feed and staleness (`last_checked_at`, `next_check_at`, tolerance) feed RP-OPS/RP-DET; stale/failed shown within target (FR-SRC-07/12, AC-63).
- **Evidence:** registry export/negative licence test, source-failure timing, snapshot diff, duplicate/parity tests (AC-59..AC-63).

### 2.6 RA-RET — retrieval service (FR-QA-02/03/05, FR-KB-07, FR-SRC-08, TD-05/06)

- **Inputs/authorisation:** authenticated request scope (`tenant_id`, authorised KB list from `kb_access_grant`/source grants); query embedding via approved provider adapter; lexical query via PostgreSQL FTS; filters: production classification only, active index version only, non-deleted/non-quarantined documents, permitted KBs, tenant labels; evaluation database credentials are not available to this service (AD-06, AC-64).
- **Retrieval:** parallel lexical (tsvector/GIN) and vector (pgvector HNSW cosine) candidates; deterministic hybrid score fusion/threshold configuration from the versioned retrieval config; top-k bounded; returns candidate chunks with document version, offsets, scores, provenance/source fields and retrieval-attempt identifier. No generation, no provider call inside RA-RET.
- **Sufficiency inputs:** RA-RET returns scores/coverage and candidate evidence; RA-ANS makes the sufficiency decision using the recorded thresholds snapshot; thresholds remain Q-010 (configurable, not hardcoded). Irrelevant-only or below-threshold evidence must lead to abstention (AC-51).
- **Isolation/safety:** every query scoped and parameterised; no cross-tenant candidate cache; if caching is added it must be tenant/KB/scope keyed and invalidated on index activation; prompt-injection payloads treated as untrusted data, not instructions; no raw content beyond scoped snippets.
- **Performance:** indexes per approved design; p95 query targets in NFR-PERF-03; load/quality tests validate retrieval metrics (AC-16, AC-22).
- **Evidence:** access-scope tests (AC-58), irrelevant-retrieval tests (AC-51), evaluation reports with context recall/precision/hit@k (AC-16).

### 2.7 RA-ANS — answering service (FR-QA-01..10, FR-INT-01..05, TD-15)

- **Flow:** validate question/KB scope (production KBs only, authorised) → record request and retrieval attempt → RA-RET evidence → sufficiency decision (thresholds/version recorded; no threshold invention) → if insufficient, persist abstention with reason (`out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question`) and guidance text, 200 response, no generation → if sufficient, call LLM through ProviderAdapter with timeout/retry/circuit breaker and usage/latency metadata → validate every citation against retrieved chunks (document, version, chunk, offsets, snippet) → claim-to-evidence/groundedness checks, premise and conflict checks → only then persist `answer`, `citations`, `answer_claim`/evidence and return answered response; any unresolved/fabricated citation or failed grounding check blocks the answer and yields a typed failure/abstention per contract; no pretrained-only answer is ever returned (FR-QA-02/05/06/07/08/09, AC-48/49/50/52).
- **Provider failure:** if sufficiency is met but generation fails/unavailable, return `503 provider_unavailable` with retry guidance per APIC-06 (no ungrounded answer); record audit/telemetry and do not silently substitute a model or pretrained knowledge. Provider/model choice and fallback behaviour remain Q-005/Q-011 open; adapter interface fixed by TD-15.
- **Data handling:** prompt/answer raw content encrypted at rest (TD-17), access only under active APR-06 grant; answer record carries request ID, user/tenant, KB scope, retrieval trace, model/prompt/index/config versions, decision reason and evidence references (FR-QA-10, AC-55).
- **Performance/quality:** answer latency measured per stage; evidence-sufficiency decision always precedes generation; tests cover supported/partial/out-of-scope/conflict/premise/irrelevant sets (AC-46..AC-53, AC-55).
- **Evidence:** evaluation reports, citation resolver, claim reviews, abstention confusion table, provider-failure injection tests.

### 2.8 RA-QD — question discovery (FR-QD-01..08, TD-15)

- **Flow:** generate document-level and KB-level suggestions from authorised non-quarantined chunks/document metadata; candidate generation uses provider adapter (no provider lock); each candidate is validated through the same sufficiency/answering rule before storage; store suggestion + evidence links (chunk/document version), confidence, generated-at, stale status.
- **Lifecycle:** regenerate or invalidate on document version, chunking, embedding, prompt or index change; suggestions never sourced from quarantined, deleted, evaluation or unauthorised documents; dedupe/ranking deterministic per config version; failures recorded in job records and do not block ingestion/answering (FR-QD-04..08, AC-54).
- **Interfaces/access:** `/knowledge-bases/{kb_id}/suggestions`, `/documents/{doc_id}/suggestions`, `POST /suggestions/{id}/ask` with origin recorded; access filtered by KB/tenant scope (AC-58).
- **Evidence:** suggestion answerability report, evidence-link resolver, version-change refresh test, access tests (AC-54, AC-58).

### 2.9 RA-EVAL — evaluation harness (FR-QUAL-01..10, FR-DEPVER-01..03, TD-19)

- **Datasets:** evaluation/golden datasets have `data_classification='evaluation'`, live in the separate evaluation database and are never linked to production KBs or reachable from production retrieval; dataset version and case ground truth recorded; inclusion in production requires approved marker (AC-64, AD-06).
- **Runs:** start run against an exact `index_version_id` (read-only production index allowed; evaluation index otherwise); capture model/prompt/embedding/reranker/chunking/index/config/eval-set versions; metrics: context recall/precision, hit@k, MRR, faithfulness/groundedness, answer relevance, citation validity, abstention reason accuracy; per-case results; report stored via ObjectStore; `gate_result` written for release gates; failure/regression emits alert event to RP-DET (FR-QUAL-01..09, AC-16).
- **Isolation/security:** production DB roles have no CONNECT to eval DB; RA-EVAL reads production index through read-only credentials only and never writes production KB/index; evaluation failures do not affect serving (REL-06).
- **Evidence:** evaluation report per release candidate, baseline diff, gate pass/block records (AC-16, AC-18).

### 2.10 RA-AUDIT — audit and approval service (FR-APPR-01..05, SEC-03/05, APR-01..08, TD-05/17)

- **Approval flow:** create request with action_type, target_type/target_id (closed list including AM-01 `quarantine_release`/`verification_waiver`), environment, candidate/evidence bundle, risk summary, required policy version, `expires_at`; bind gate results via `approval_gate`; approver decisions require capability/role, scope, SoD (not requester), current step-up reauthentication, distinct-approver quorum and all gates passing; approved state only when quorum/roles satisfied; reject/withdraw/expire/invalidate transitions recorded; binding digest recomputed by executing endpoints; approval verification is fail-closed (AD-07, APIC-05/APIC-08).
- **Evidence precondition:** decision requires the evidence bundle in `validated` state where the action requires evidence (`evidence_not_ready` otherwise); approver UI displays bundle/digests/redaction/gates (Step 3 §4.3/4.4). Automated checks may bind gate results but never approve or execute.
- **Audit chain:** append-only `audit_event` per tenant with canonical hash input (DM-08); idempotent insert on event_id; `audit_outbox` for cross-store/async events; sequence allocation atomic per tenant; Ed25519-signed head anchors written to object-lock/retention-capable store in production (local development non-authoritative); verification runs recompute chain and compare anchors; mismatches raise alert/incident (SEC-03/05, AC-03/AC-20).
- **Invariants:** approval target resolution/creation order (§18 data model); AM-01 release/waiver rules R-21/I-32; config_change R-19; source_registry_change R-20; no approval bypass, no self-approval, expiry default no action.
- **Evidence:** approval bypass tests (AC-20), audit chain verification reports, traceability queries (AC-03), anchor verification evidence.

### 2.11 RP-INSTR — instrumentation adapters (FR-OBS-01..04, FR-INT-04, TD-09)

- OpenTelemetry SDK for Python; automatic instrumentation for FastAPI, SQLAlchemy, httpx and Celery plus manual spans for retrieval/sufficiency/generation/citation validation; W3C trace context propagated via headers/message attributes; resource attributes include service, version, environment, tenant and KB labels where permitted; request/trace IDs in logs and audit correlation.
- Bounded queues (memory limiter) and drop counters emitted as self-metrics; error-biased sampling (100% error traces; configurable success sample recorded with metrics); redaction/PII filter before export; export is asynchronous and must never block serving or answer latency beyond the ≤50 ms instrumentation overhead target (NFR-PERF-01, AD-05, REL-05/06).
- Emits the FR-OBS-30/AC-56 signal set: ingestion success/failure by stage, extraction failure rate, retrieval latency/score distribution, generation latency/error, abstention rate by reason, grounding violations, citation failures, suggestion job status, resource/queue metrics.
- **Evidence:** signal inventory report, dashboard snapshots, alert timing tests, drop-counter/gap tests (AC-56, AC-63, AC-26).

### 2.12 RP-COL — telemetry gateway/collector (SEC-01/04, FR-OBS, TD-09)

- OpenTelemetry Collector (contrib) with OTLP receivers; per-source authentication (mTLS or bearer/OIDC token per emitter/source), tenant/resource validation and attribute enrichment; memory limiter, batch processor, redaction processor (PII/secrets per approved policy — values Q-004/Q-015 remain open), routing exporters to VictoriaMetrics (remote write), Loki (logs) and Tempo (traces).
- Schema/tenant validation and rejection accounting; duplicate/idempotency handling is explicit (event IDs where available; collector is not a transactional dedupe store); ingest health/lag/drop counters exposed as metrics for self-monitoring (NFR-OBS-01); backpressure handled with bounded buffers; no synchronous dependency from RA-ANS/RA-ING to collector (AD-05).
- **Evidence:** redaction test, gap/drop metrics test, outage buffer test (REL-06, AC-63).

### 2.13 RP-STORE — observability stores (INF-03, SEC-06, TD-05/07/10/11/12)

- Metrics in VictoriaMetrics (PromQL, tenant labels, retention per data class); logs in Loki (structured JSON, redaction before storage, tenant/source labels); traces in Tempo (W3C trace IDs, sampling metadata); structured state/audit/approval/incident/eval data in PostgreSQL; objects/evidence/export/anchors in ObjectStore (local filesystem in dev/tests; S3-compatible object-lock/retention store in production).
- Per-tenant labels/filters on every query; retention/legal hold configured per data class (values Q-015 pending); object GC only when unreferenced/no legal hold/retention elapsed/approved purge; backups and restore via pgBackRest + object versioning; store health/disk/ingest lag monitored (NFR-DATA-01, INF-08, NFR-OBS-01).
- **Evidence:** retention/gap tests, restore drills, object-lock validation in staging, metric-family coverage (AC-26).

### 2.14 RP-DET — detection and alerting (FR-ALERT-01..07, AC-13/14/23/25, TD-13)

- Scheduling: Celery Beat evaluates `alert_rule` records (threshold, baseline-deviation, trend) on their defined windows; queries PromQL to VictoriaMetrics; compares to `baseline_record` for version/service/environment; creates alert with required content: severity, service, version/stage, metric value vs baseline/window, runbook link (FR-ALERT-02/05).
- Dedupe/correlation windows per rule; suppression only via time-boxed `alert_suppression` with mandatory `expires_at`, APR-04 approved, auto-restore at expiry and audited transitions; extension requires fresh approval; no unapproved or open-ended suppression (FR-ALERT-03, AC-25).
- Routing/notification: SMTP email/generic webhook adapters with retry/backoff and failure visibility; delivery failures recorded; alert transitions/dispositions (TP/FP/benign) persisted; incidents created/linked via RP-INC; quality regressions from RA-EVAL evaluation alerts route through the same pipeline (FR-ALERT-06/07, FR-QUAL-09).
- Alert text states impact and action; all alert/dedupe/suppression events audited; evaluation/notification failures do not affect serving; alert detection latency measured against AC-23 target.
- **Evidence:** injection-to-alert timing, alert-content schema completeness, dedupe/suppression audit, volume report (AC-13/14/23/25).

### 2.15 RP-INC — incident and evidence service (FR-INV-01..05, AC-24, TD-05/07)

- Incident origins: alert_triggered (linked incident_alert), manually_reported (reported_by required), system_detected; incident record links services, affected versions, impact, timeline/annotations and corrective actions. Alert transitions/linkage preserve chronology; timeline reconstruction from alerts, deployments, approvals, releases and annotations (FR-INV-01..04).
- Evidence bundles: assemble references (metrics snapshot, logs, traces, affected requests, versions, recent changes, timeline, approvals, disposition) from permitted validated references; items carry explicit refs/digests; bundle validation sets completeness (`pending/incomplete/validated`) with report; export only when validated; redaction applied to redacted export; `evidence_export` recorded; raw content export requires approval (FR-INV-02/04, SEC-04, AC-24).
- **Evidence:** completeness checklist per test incident, bundle export reports, redaction checks (AC-24).

### 2.16 RP-REL — release, version and deployment verification (FR-VER, FR-REL, FR-DEPVER, FR-ROLL, AM-01, TD-05/07)

- **Version registry:** immutable artifacts and digests for code/image, model, prompt, embedding model, reranker, chunking, index, evaluation set and monitoring config; version diffs with impact summary; release candidates pin exact versions (FR-VER-01..04, AC-17).
- **Release flow:** gates (tests/quality/load/failure) pass → approval request (APR-01) → promotion only with approved binding and gates; deployment verification runs smoke/health/error/latency/quality checks; failures block promotion and require explicit rollback or approved time-bound `verification_waiver` (AM-01) with rationale/expiry; no silent waiver (FR-DEPVER-01..03, AC-18/20).
- **Rollback:** target must be known-good; rollback state machine pending→executing→verifying→verified/failed; measured duration recorded; post-recovery verification against baseline before `verified`; failure records failure incident/alert (FR-ROLL-01..05, AC-19).
- **Evidence:** pipeline logs, gate results, approval records, deployment verification report, rollback drill log (AC-18/19/20).

### 2.17 RP-CICD — CI/CD pipeline (FR-CICD-01..06, FR-LOAD-01..05, TD-18)

- Pipeline (GitHub Actions; local pre-commit hooks): static/type/lint → unit/integration tests (testcontainers for PostgreSQL/Valkey/object-store contract tests) → security/dependency/image scans + SBOM → evaluation gate via RA-EVAL → load (k6) and failure-injection (Toxiproxy/kill) suites → release candidate packaging. Failing gate blocks promotion; results recorded via approved API/RP-REL and stored as evidence; promotion requires approval (APR-01); no secrets in logs (AC-18/21/22).
- Environment separation dev/staging/production with isolated credentials/data; infrastructure described in Compose (dev/staging) and Kubernetes/Kustomize/Helm reference (production); optional self-hosted runner for heavy jobs; GitHub Actions billing/service terms tracked separately (TD-18, §3.1).
- **Evidence:** CI logs, scan reports, gate results, blocked-promotion negative tests, load/failure reports, SBOM.

### 2.18 RP-OPS / shared cross-cutting design

- **RP-OPS:** read-only Streamlit views in RA-UI backed by `/operations/overview`, `/health/details`, `/metrics/query`, `/telemetry/gaps`, `/slo/status`, alerts/incidents/releases/sources endpoints; tenant-scoped; degraded/gaps banner; no write access from the Operations Console except through approval-gated action APIs; plain-language status (FR-API-03/05, NFR-USE-01).
- **Configuration/secrets:** Pydantic Settings validated at startup (fail startup on invalid/missing required config), no secrets in repo/logs; SOPS/age + platform secrets injection; rotation; audit of consequential config changes via `config_change`/APR-03; thresholds/alert/retention/approval policy values are versioned config, not hardcoded open-question answers (FR-SEC-01..04, NFR-MAINT-02).
- **Transactions/consistency:** PostgreSQL is authoritative for state/audit/outbox; in-transaction audit for same-store mutations, outbox for cross-store/async; idempotent inserts by event_id; reconciliation routine checks counts/hashes/cross-store references and produces reports (DM-15, I-26, AC-12).
- **Failure isolation:** timeouts, bounded retries with backoff, circuit breakers, dead letters, quarantine, degraded responses, telemetry drop counters; serving path independent of monitoring plane (AD-05, REL-05/06, FR-INT-02/06, FR-STATE-04).
- **Data lifecycle:** retention per data class configurable; legal hold; object GC safety; audit retention placeholder pending Q-015; restore drills for PostgreSQL/object store (NFR-DATA-01, INF-08).
- **Security boundaries:** OIDC/JWT validation at RA-API; five roles + capability catalogue; tenant/KB scope filters + PostgreSQL RLS; evaluation isolation; raw-content grants; TLS; field/object encryption; audit of denied attempts (SEC-01..08, FR-KB-07, AC-58/AC-64).

## 3. FR/NFR translation and traceability

### 3.1 Functional requirement groups → component design → verification

| FR group | Primary components / design section | Verification evidence / AC |
|---|---|---|
| FR-ING-01..09 | RA-ING, RA-KB (§2.3/2.4); shared pipeline parity for sources | AC-07, AC-08, AC-10, AC-11, AC-12, AC-57, AC-60 |
| FR-STATE-01..05 | RA-ING job/stage/workflow state, RA-API, PostgreSQL (§2.2/2.4) | AC-10, AC-11, AC-12, AC-57 |
| FR-INT-01..06 | RA-ANS/RA-ING provider adapters; telemetry independence (§2.4/2.7/2.11) | AC-09, AC-48, AC-56 |
| FR-HEALTH-01..04 | RA-API health/ready; RP-OBS/RP-DET; telemetry stores (§2.2/2.12..2.14) | AC-09, AC-23, AC-26 |
| FR-PERF-01..05 | RP-INSTR/COL/STORE/RA-ANS/RA-ING; version metadata (§2.4/2.7/2.11) | AC-05, AC-06, AC-17, AC-22 |
| FR-OBS-01..05, FR-OBS-30 | RP-INSTR/COL/STORE/OPS (§2.11..2.13/2.18) | AC-06, AC-23, AC-56 |
| FR-QUAL-01..10 | RA-EVAL, RA-QD, RP-DET (§2.8/2.9/2.14) | AC-02, AC-13, AC-14, AC-15, AC-16, AC-54 |
| FR-ALERT-01..07 | RP-DET, RP-INC (§2.14/2.15) | AC-13, AC-14, AC-23, AC-25 |
| FR-INV-01..05 | RP-INC, RP-STORE, RA-API approval checks (§2.15) | AC-24 |
| FR-INFRA-01..04 | RP-INSTR/COL/STORE, RP-DET (§2.11..2.13) | AC-26 |
| FR-CICD-01..06 | RP-CICD, RP-REL, RA-EVAL (§2.16/2.17) | AC-18, AC-22 |
| FR-REL-01..04, FR-DEPVER-01..03, FR-ROLL-01..05 | RP-REL, RA-API/RP-CICD (§2.16) | AC-18, AC-19, AC-20 |
| FR-VER-01..04 | RP-REL, RA-ING/RA-KB (§2.3/2.4/2.16) | AC-17 |
| FR-SEC-01..04 | Shared config/secrets, RA-API, RA-AUDIT, RP-CICD (§2.2/2.10/2.17/2.18) | AC-21 |
| FR-LOAD-01..05 | RP-CICD, RA-EVAL, k6/Toxiproxy suites (§2.17) | AC-22 |
| FR-API-01..06, FR-UI-01..04 | RA-API, RA-UI, RP-OPS (§2.1/2.2/2.18) | AC-03, AC-04, AC-07, AC-08, AC-20, AC-24, AC-58 |
| FR-APPR-01..05, APR-01..08 | RA-AUDIT, RA-API enforcement, RP-REL (§2.10/2.16) | AC-18, AC-19, AC-20, AC-24, AC-25 |
| FR-KB-01..09 | RA-KB, RA-ING, RA-SRC (§2.3/2.4/2.5) | AC-57, AC-58, AC-62 |
| FR-QA-01..10 | RA-RET, RA-ANS, RA-API (§2.2/2.6/2.7) | AC-46..AC-53, AC-55, AC-58 |
| FR-QD-01..08 | RA-QD, RA-RET/RA-ANS (§2.8) | AC-54, AC-58 |
| FR-SRC-01..12 | RA-SRC, RA-ING, RA-KB, RP-OPS/RP-DET (§2.5/2.18) | AC-59..AC-64 |

### 3.2 Non-functional and architectural constraints → design response

| Ref | Target/constraint | Design response | Component(s) | Verification |
|---|---|---|---|---|
| NFR-PERF-01 | Instrumentation overhead p95 ≤ 50 ms illustrative | Async OTel SDK exporters, bounded queues, no sync telemetry calls in serving path (AD-05) | RP-INSTR, RA-ANS/RA-ING | AC-22 load test |
| NFR-PERF-02 | 95% metrics visible within 60 s illustrative | OTel Collector batching/exporters, VM remote write, self-metrics for lag | RP-COL, RP-STORE | Telemetry lag tests; AC-56 |
| NFR-PERF-03 | Query API p95 ≤ 1 s for single-entity lookups illustrative | Indexed PostgreSQL lookups, pagination, bounded queries; payload budgets | RA-API, RA-KB, RP-STORE | AC-06/AC-22; performance tests in Step 5 execution |
| NFR-SCALE-01 | Ingestion throughput with linear workers; no dropped records | Stateless workers on Celery/Valkey; PostgreSQL checkpoints; queue-family scaling; idempotency | RA-ING, RA-KB, RA-SRC | Load tests (AC-22) + worker-scale test |
| NFR-SCALE-02 | Serving telemetry volume with recorded sampling | Error-biased sampling; sample rate stored with metrics; collector backpressure | RP-INSTR/COL | AC-06, AC-22, AC-56 |
| NFR-AVAIL-01 | Monitoring plane 99.9% illustrative; not serving SPOF | Separate monitoring plane; async buffering; HA reference deployment; telemetry gaps visible | RP-*, deployment | Staging/production reference validation; AC-09/AC-63 |
| NFR-SEC-01..03 | TLS, encryption at rest, PII redaction, least privilege, RBAC | OIDC JWT validation; five roles+capabilities; per-service DB roles/RLS; AES-256-GCM fields; object TLS/SSE; redaction processor; short-lived service credentials | RA-API, RA-AUDIT, RP-COL, stores | AC-21, AC-58; security tests |
| NFR-OBS-01 | Monitoring self-observability | Emit health/ingest lag/queue backlog/storage metrics; RP-DET monitors platform itself | RP-INSTR/COL/STORE/DET | AC-56, AC-63 |
| NFR-MAINT-01..02 | Modular deployables; validated configuration; no code change for thresholds/routes/retention | Independent containers; Pydantic Settings startup validation; versioned config_change/approval policy; provider adapters | All components | Config validation tests (AC-21), deployment checks |
| NFR-PORTAB-01 | Containerised, local and single orchestrated environment | Compose dev/staging; Kubernetes reference; no cloud dependency in dev (TD-17/18) | Deployment | Environment smoke tests |
| NFR-USE-01 | Operational views understandable by non-specialists | Plain-language alerts/status; impact/action text; Operations Console views; accessibility checks | RA-UI/RP-OPS/RP-DET | AC-04; UI accessibility tests (FR-UI-01..04) |
| NFR-COST-01 | Token/resource cost visibility | Provider usage/cost metadata per call; cost reporting endpoints/views per approved contracts; actual cost pricing is open (Q-008/Q-005) | RA-ANS/RA-ING, RP-OPS | Cost-report query validation |
| NFR-DATA-01 | Retention per class; audit retention placeholder ≥1 year illustrative | Retention policies/config and object lock/lifecycle; legal hold; purge via approval; values pending Q-015 | RA-AUDIT, RP-STORE, stores | Retention/config tests; restore test; AC-24 |
| NFR-TEST-01 | Automated test for every §3 failure mode | CI test suites mapped to failure modes; Toxiproxy/injection; testcontainers; k6; pytest | RP-CICD/QA | AC-07..AC-12, AC-22 |
| INF-01..10 | Containerised pinned images, stateless services, stores by class, queue/DLQ, environments, egress allow-list, sizing, backup/restore, IaC, local dev | TD-01..TD-20 deployment design; Compose/K8s; pgBackRest; min/optional/staging profiles | Deployment, RP-CICD, stores | Environment checks; restore drills; AC-12/AC-22 |
| REL-01..10 | Dependency resilience, retries, DLQ, recovery, degradation, no silent zeros, SLOs | Timeouts/retries/circuit breakers; dead letters/quarantine; gap records; SLO views; baseline policy | All services, RP-DET, RP-STORE | AC-09, AC-11, AC-12, AC-63 |
| SEC-01..08 | Authentication, authorisation, audit, secret handling, tenant isolation, approval, rate/size limits | OIDC + capabilities; audit chain; secrets/SOPS/encryption; scope/RLS; approvals fail-closed; Caddy/RA-API limits | RA-API/RA-AUDIT/RP-CICD | AC-20, AC-21, AC-58; negative security tests |
| APR-01..08 | Human approvals for consequential actions; dual control; quarantine; raw content; waiver | RA-AUDIT decisions/evidence/quorum/SoD/reauth; AM-01 targets; expiry/invalidations; waiver rules R-21/I-32 | RA-AUDIT, RA-API, RP-REL | AC-20; approval negative tests |

## 4. Acceptance criteria verification mapping (all 45 criteria)

Method key: **E2E** automated end-to-end; **INT** integration/contract; **UNIT** unit; **EVAL** evaluation harness; **UI** Playwright/axe-core; **LOAD** load test; **FI** failure injection; **SEC** security/negative test; **MAN** human review/business measurement; **DRILL** rollback/restore drill; **AUD** audit/query check. All evidence is stored in CI/evidence bundles and the approved evidence store; no test has been run yet. Targets are quoted from `docs/acceptance_criteria.md` and remain proposals/preserved targets as recorded there.

| AC | Criterion (short) / target | Verification method and test design | Components / evidence | Environment / gate |
|---|---|---|---|---|
| AC-01 | ≥90% representative workflow completion (WF-01..WF-07) | **E2E** automated suite for each representative workflow; count completed/total; log workflow/run IDs; repeat on representative scenarios | RA-UI/API/ING/ANS/RP-OPS; test report with pass/fail per WF | Staging; release gate |
| AC-02 | ≥90% correctness on reviewed supported test cases | **MAN + EVAL** curated reviewed cases with expected outcomes; blind human verdict scoring sheet | RA-EVAL/RA-QA/RA-QD; scored sheet with case/expected/actual/reviewer/evidence | Staging/eval; quality sign-off |
| AC-03 | 100% traceability for critical records | **AUD + INT** lineage field scan (request ID, version IDs, actor, timestamps, I/O refs, evidence link) over sampled/produced records; missing count = 0 | RA-AUDIT/API/DB/OTel; traceability report with sample records | CI + staging; audit gate |
| AC-04 | ≥25% reduction in manual effort/turnaround for selected workflow | **MAN** before/after baseline time-and-motion or turnaround comparison; sample size/calculation; Q-001 selection/baseline method open | RA-UI/RP-OPS/RP-INC; baseline report, post report, method statement | Before/after production-like measurement; business sign-off |
| AC-05 | Baseline established before release | **MAN + LOAD** approved baseline run (latency p50/p95/p99, errors/retries, throughput, quality, resources) against defined workload; baseline ID referenced in release package | RA-EVAL/RP-REL/RP-INSTR; baseline report with workload, dates, metrics, limitations, approver | Staging/production-like; release gate |
| AC-06 | Success rate, failure/retry rate, processing time, p95 response/job duration measured | **LOAD + INT** metric definition/query check against raw data; sample windows; per workflow/version | RP-INSTR/COL/STORE/OPS, RA-ANS/ING; metric definitions, query output, sample report | Staging; release evidence |
| AC-07 | 100% invalid inputs rejected/quarantined with structured code; 0 indexed/crashes | **SEC + INT** invalid input suite T-01/T-02 (empty, unsupported, corrupt, oversize, empty query, malformed JSON, injection) | RA-API/RA-ING/RA-KB; per-case result + error code + index check | CI/integration; hard gate |
| AC-08 | 100% missing data → deterministic typed error/default; no partial records | **INT** missing-data suite T-03 (metadata, fields, context, provider config) with record-integrity check | RA-API/RA-ING/RA-KB/provider adapter; per-case report | CI/integration; hard gate |
| AC-09 | 100% simulated dependency outages detected/handled, no crash/corruption | **FI** T-04: block/error/rate-limit LLM, embedding, vector search; verify detection, alert, retry/breaker/degraded response, recovery | RA-ANS/RA-ING/RA-RET/RP-DET/RP-INC; injection timeline/alert/handling/recovery report | CI + staging; release gate |
| AC-10 | Duplicate submissions produce exactly 1 committed record; idempotent response | **INT + SEC** T-05 sequential/concurrent same key and retry-after-timeout; count requests vs records/duplicates | RA-API/RA-ING, idempotency_record; test report + duplicate scan | CI/integration; hard gate |
| AC-11 | 100% interrupted runs resume from last checkpoint; 0 lost items | **FI** T-06 kill workers at each checkpoint, network drop, deploy mid-run; resume and verify item completeness | RA-ING/Celery, PostgreSQL; interrupt/resume report | Staging/CI; release gate |
| AC-12 | Recovery creates 0 duplicates and 0 inconsistent records | **AUD** T-07 reconciliation routine after T-04..T-06; counts/checksums/cross-store reference checks; report ID | RA-ING/RA-KB/RA-AUDIT/RP-STORE; reconciliation report | Staging; release gate |
| AC-13 | ≥85% alert TP precision on reviewed sample | **MAN** disposition review over window (30 days or first 200 alerts), TP/(TP+FP), FP causes list | RP-DET/RP-INC/UA; labelled sample, disposition criteria, precision report | Production-like/ops review; periodic |
| AC-14 | ≥90% injected/known incidents detected in window; ≤10% false negatives | **FI** scenario catalogue with injections; compare alert timestamps; missed-incident list/recall | RP-DET/RP-INC; scenario catalogue, injection/alert timing, recall report | Staging; release gate + periodic |
| AC-15 | 100% of invalid outputs in test set flagged/suppressed | **EVAL + SEC** curated invalid-output set (schema, empty, missing citation, no context, content filter, out-of-scope refusal); confusion matrix | RA-ANS/RA-QA quality checks; case list, detection rules, confusion matrix | Evaluation/CI; quality gate |
| AC-16 | Evaluation exists for every release candidate and on schedule; retrieval/answer metrics recorded; regression gate | **EVAL** run against exact index version; context recall/precision/hit@k/MRR, faithfulness/relevance/citation validity; baseline diff; gate pass/block | RA-EVAL/RP-CICD/RP-REL; evaluation report per version, dataset version, artefact links | CI/staging; release gate |
| AC-17 | 100% releases/metrics/evals/alerts/incidents attributable to immutable version IDs/digests | **AUD + INT** completeness check on registry and telemetry labels; missing count = 0; sample lineage chain | RP-REL/RA-KB/RA-ING/RP-INSTR; registry export, attribution report | CI/staging; release gate |
| AC-18 | 100% releases pass automated gates before promotion; failed verification blocks in 100% negative tests | **INT + E2E** T-09 positive/negative gate tests; deliberately failing gate cannot promote; passing gate promotes only with approval | RP-CICD/RP-REL/RA-API; pipeline logs, gate results, blocked-promotion evidence | CI/staging; hard gate |
| AC-19 | Rollback restores known-good; health/latency/error/quality vs baseline within RTO; measured time; drill | **DRILL** T-10: deploy bad version, trigger rollback, verify metrics/quality, record RTO | RP-REL/RP-CICD/RP-INC; rollback log, timeline, metrics, verification, approver | Staging production-like; release gate |
| AC-20 | 100% consequential actions have recorded approval; 0 bypass/self-approval/expired execution | **SEC** T-11 negative tests for each APR action (no approval, self-approval, expired, gate fail, binding mismatch) + audit query | RA-AUDIT/RA-API/RP-REL; blocked-action evidence, approval samples, audit query | Staging/CI; hard gate |
| AC-21 | 0 secrets in repo/logs/artifacts; 100% config validated at startup; 100% consequential config changes audited | **SEC + INT** secret scan, log scan, invalid-config startup tests, config diff/audit check | RP-CICD/RA-API/RA-AUDIT; scan reports (0 findings), startup tests, config audit samples | CI + staging; gate |
| AC-22 | Pre-release load (steady/ramp/spike/soak) and failure suite executed; p95 instrumentation latency within target; no integrity violations | **LOAD + FI** k6 scenarios + Toxiproxy; compare to AC-05 baseline; record throughput/p95/p99/errors/resources; reconciliation | RP-CICD/RA-ANS/RA-ING/RP-INSTR; load and failure reports, go/no-go | Staging production-like; release gate |
| AC-23 | p95 anomaly-to-alert ≤5 min critical signals; 100% critical alerts carry required fields | **FI + AUD** timestamp comparison in injection runs; alert content schema check | RP-DET/RP-INC; timing table, field completeness report | Staging; release gate/periodic |
| AC-24 | 100% test incidents have complete evidence bundle checklist | **AUD + MAN** bundle completeness checklist on every scenario/test incident; missing = 0; export | RP-INC/RP-STORE/RA-API; incident ID, bundle export, checklist, timeline | Staging/test; release gate |
| AC-25 | Dedupe windows; suppression time-boxed/audited; alert volume ≤20 actionable/shift proposed | **INT + AUD + MAN** dedupe tests, suppression audit log, volume report with FP/TP breakdown | RP-DET/RA-AUDIT; test results, suppression records, volume report | Staging + ops window; periodic |
| AC-26 | 100% defined infrastructure metric families collected; saturation alerts fire in injection tests | **INT + FI** metric inventory check; CPU/memory/disk/queue saturation injections; alert evidence | RP-INSTR/COL/STORE/DET; metric inventory, saturation tests, alerts | Staging; release gate |
| AC-46 | ≥90% supported questions correct; 100% answered responses have ≥1 resolving citation | **EVAL + MAN** curated supported set (≥50 questions, ≥5 docs), blind rubric review; automated citation resolver | RA-ANS/RA-RET/RA-EVAL; scored sheet, citation resolution report | Staging/eval; quality gate |
| AC-47 | ≥90% partial questions handled: supported part only with gap or abstain; 0 unsupported claims | **EVAL + MAN** curated partially-supported set; claim-level review against retrieved snippets | RA-ANS/RA-EVAL; per-item expected/observed/claim verdicts | Staging/eval; quality gate |
| AC-48 | 100% abstain on out-of-scope and closed-book-lure sets; 0 substantive answers/citations | **EVAL + MAN** curated sets (≥30 out-of-scope, ≥20 closed-book lure); reviewer confirms KB lacks evidence; automated length/citation check | RA-ANS/RA-RET; per-question response, abstention reason, reviewer confirmation | Evaluation/CI; quality gate |
| AC-49 | 100% conflict cases detected and surfaced (both cited or abstain `contradictory_evidence`) | **EVAL + MAN** curated conflict set; check both citations/versions or abstention; reviewer verdict | RA-ANS/RA-RET; case list, response, citations, verdict | Evaluation; quality gate |
| AC-50 | ≥95% false-premise questions rejected/corrected; 0 accept false premise | **EVAL + MAN** curated misleading-premise set; reviewer marks accepted/corrected/refused | RA-ANS/RA-RET; case list, expected correction, observed verdicts | Evaluation; quality gate |
| AC-51 | 100% abstention when only retrieved passages are irrelevant or below threshold; 0 answers from irrelevant context | **EVAL/FI** irrelevant-retrieval injection (unrelated docs/forced top-k irrelevant); assert abstention | RA-RET/RA-ANS; injection config, retrieval scores, responses | Evaluation/integration; quality gate |
| AC-52 | 100% citations resolve; ≥95% support attached claim; 0 fabricated/out-of-context citations | **EVAL + SEC** automated resolver over every citation; human spot-check ≥100 citations; adversarial fabricated-citation prompts | RA-ANS/RA-RET/RA-QA; resolver report (0 unresolved), reviewer sheet, adversarial results | Evaluation/CI; quality gate |
| AC-53 | Abstention correctness ≥95%; false abstention ≤10% on clearly supported; reasons correct ≥95% | **EVAL** mixed set (supported+partial+out-of-scope+conflict); confusion table; reason-code accuracy | RA-ANS/RA-EVAL; confusion matrix, per-item verdicts, reason accuracy | Evaluation; quality gate |
| AC-54 | ≥90% suggested questions answerable with valid citations; 100% evidence links resolve; 100% refreshed/removed after version change; 0 from unauthorised/quarantined docs | **EVAL + INT + SEC** generate on fixed KB, run answering path, resolve links, modify version, access tests | RA-QD/RA-RET/RA-ANS/RA-KB; suggestion export, answerability/link/refresh/access reports | Staging/eval; quality gate |
| AC-55 | 100% answer traceability (request, user, KBs, chunks/scores, versions, decision reason); old citations resolve after re-index | **AUD + INT** traceability query over sampled answers; re-index document and re-check old citations; missing = 0 | RA-ANS/RA-KB/RA-AUDIT; traceability report, re-index log, sample records | Staging; release gate |
| AC-56 | 100% listed monitoring signals emitted/visible; injected grounding regression alert ≤5 min | **AUD + FI** signal inventory against FR-OBS-30/FR-QUAL-09; failure injection forcing abstention/grounding change; measure time to alert | RP-INSTR/COL/STORE/DET/OPS/RA-ANS; signal report, dashboard snapshots, alert timing | Staging; release gate |
| AC-57 | 100% docs terminal with reason code; 100% unsupported/corrupt/empty quarantined; delete/reindex approvals; deleted docs 0 results; old citations resolve | **INT + SEC** scripted ingestion valid/corrupt/duplicate/empty, transition check, approval negative, post-delete retrieval | RA-KB/RA-ING/RA-AUDIT; ingestion report, lifecycle audit, approval records, query results | CI/staging; release gate |
| AC-58 | 100% retrieval/answering/suggestion requests limited to authorised KBs; cross-tenant returns 0/audited | **SEC** role/tenant switching over documents/answers/suggestions; audit query for denied attempts; 0-leak evidence | RA-API/RA-RET/RA-ANS/RA-QD/RA-AUDIT; access report, 0-leak evidence, audit records | CI/staging; hard gate |
| AC-59 | 100% configured sources have all FR-SRC-01 fields; 0 enabled without licence; registry changes audited; five initial sources verified | **INT + SEC** registry export check; missing licence negative; audit query; initial five verification status | RA-SRC/RA-AUDIT; registry export, negative test, audit records | Staging; release gate |
| AC-60 | 100% preloaded docs pass stages; parse/empty quarantined as uploads; 0 indexed without validation | **INT** ingest same document via preload/upload; compare stage records/outputs; quarantine checks | RA-SRC/RA-ING/RA-KB; parity report, stage records, quarantine records | CI/staging; release gate |
| AC-61 | 100% answers over mixed KB cite source, document ID/version/digest/chunk; preloaded-only question answered with version; 0 out-of-scope citations | **EVAL + SEC** mixed-corpus set; automated citation field check; scope negative test | RA-ANS/RA-RET/RA-KB/RA-SRC; answer samples, field completeness, access results | Evaluation/staging; quality gate |
| AC-62 | 100% source updates create new snapshot with page diff/audit; unchanged re-ingestion 0 new chunks/duplicates; old citations resolve | **INT** modify fixture (page add/change/remove), re-ingest; diff/duplicate checks; citation re-resolution | RA-SRC/RA-ING/RA-KB; diff report, snapshot records, duplicate count, citation report | Staging; release gate |
| AC-63 | 100% injected source failures show failed+reason within 5 min; alert fires; other sources continue; stale source flagged | **FI** unreachable URL/HTTP error/parse failure/empty extraction per type; timing; staleness fixture older than tolerance | RA-SRC/RP-OPS/RP-DET/RP-INC; console records, alert records, ingestion history | Staging; release gate |
| AC-64 | 0 eval/benchmark items in production retrieval; benchmark absent from production indexes; inclusion requires approved reference/marker | **SEC + AUD** index inventory + sampled production queries; negative test adding benchmark content without approval | RA-EVAL/RA-RET/RA-KB/RA-AUDIT; index inventory, sampled results, approval records | CI/staging; hard gate |

## 5. Verification approach, environments and evidence gates

- **Test layers:** unit (pure logic, parsers, scoring, chunker, validators); contract (OpenAPI request/response and error-envelope tests; data-model constraint checks); integration (testcontainers PostgreSQL/Valkey + local filesystem object driver + contract-tested S3 driver; Celery workers; OIDC test issuer/Keycloak in optional integration profile); end-to-end representative workflows AC-01; evaluation harness AC-02/AC-16/AC-46..AC-54; load AC-22 (k6 steady/ramp/spike/soak); failure injection AC-09/AC-11/AC-14/AC-23/AC-63 (Toxiproxy, worker kill, blocked provider endpoints, source fixtures); security/negative AC-20/AC-21/AC-58/AC-64; UI accessibility/state tests AC-04/UI FR-UI-01..04; drills AC-19 and restore tests INF-08; audit/reconciliation checks AC-03/AC-12.
- **Environments:** local minimal profile for unit/integration/cheap contract tests; optional observability/integration profile and CI for OIDC/Keycloak, telemetry redaction/gap, RP-DET suppression and object-store contract tests; staging production-like for evaluation, load, failure, rollback, restore, baseline, incident/evidence completeness; production-like review window for AC-13/AC-14/AC-25 (disposition/volume review). Production HA/99.9% is validated only on the staging/production reference (NFR-AVAIL-01); local profiles do not claim production evidence.
- **Evidence retention and gate:** every test emits a run report with case IDs, versions/digests, environment, timestamps and raw data references; evidence is stored as objects/evidence bundles with version attribution (AC-17) and referenced by release gate records. A release candidate cannot be promoted until required gate evidence exists and an approval_request is approved (APR-01, AC-18); negative gate tests verify the block. Baseline records (AC-05) are versioned and referenced by later comparisons. Evidence is never fabricated when a test could not run; blocked tests are reported as gaps.
- **Traceability:** each AC row above names component(s), method, evidence and gate; every FR/NFR group is mapped in §3; open-question-dependent targets use config version references and are not treated as approved thresholds. No AC target is changed by this document.

## 6. Open questions (unresolved; no silent assumptions)

| Ref | Open question (tracker) | Design handling in this step | Status |
|---|---|---|---|
| Q-001 | Selected workflow, current-state baseline for AC-04 | AC-04 verification method defined; specific workflow/measurement selected later by owner | Open |
| Q-002 | Scope of the first deployment | Deployment profiles defined; first-release scope/KBs remains owner decision | Open |
| Q-003 | Real SLOs and error-budget policy | SLO views/alerting support configured policy; no SLO value assumed | Open |
| Q-004 | Data classes requiring redaction; retention | Redaction processor exists; redaction policy/values await security/governance decision | Open |
| Q-005 | Initial LLM/embedding providers and vector stores; self-hosted? | ProviderAdapter chosen (TD-15); no provider locked; self-hosting/GPU outside baseline | Open |
| Q-006 | Named approver roles for APR-01..08; dual control | Approval engine supports configurable roles/quorum/SoD; no approver names invented | Open |
| Q-007 | Golden question set and ground-truth labelling process | RA-EVAL harness and evaluation DB ready; datasets/content remain owner decision | Open |
| Q-008 | Monitoring storage managed vs self-hosted and cost ceiling | Development/staging self-hosted reference and production options described; final split/cost pending | Open |
| Q-009 | Knowledge bases, document classes, owners for first release | KB/document model supports classification/scope; content decisions not assumed | Open |
| Q-010 | Relevance/sufficiency thresholds and conflict policy | Decision uses versioned thresholds snapshot; no threshold value hardcoded or approved here | Open |
| Q-011 | Model/provider for grounded answering; abstention behaviour when unavailable | Adapter failure yields typed 503 without ungrounded answer per APIC-06; provider choice/fallback pending | Open |
| Q-012 | Pin versions of the five approved sources at first ingestion | Not answered here; registry/version-gate supports pinning; owner decision pending | Open |
| Q-013 | Ownership/approval authority for platform-scoped source registry changes | Capability/approval mapping configurable; governance ownership not invented | Open |
| Q-014 | Original wording of truncated Step 2 prompt bullets | No effect on design; remains documented open item | Open |
| Q-015 | Retention values and legal-hold policy | Retention policy fields/approval placeholder; values pending governance decision | Open |
| Q-016 | Approval policy: approver counts, reauthentication window, SoD exclusions | Approval policy read per request via `approval_policy_version`; defaults not assumed | Open |
| Q-017 | Data-model targets for APR-07/APR-08 | Resolved by approved AM-01 (data model revision 0.6) | Resolved |

Additional deferred implementation details (not silent answers): exact version pin/digest confirmation (TD §5), production object-store provider/SeaweedFS evaluation (TD-07), hardware free-disk recheck (~32 GB), benchmark/test thresholds remain as recorded in the AC register (proposed values; Q-003/Q-010/Q-015), and any WAF/ingress hardening beyond Caddy defaults (Open question, not approved here).

## 7. Boundary and status

- **Produced in Step 5:** component-level design for all Step 1 logical components and shared concerns; FR/NFR translation and traceability; complete verification mapping for AC-01..AC-26 and AC-46..AC-64 (45/45); environment/evidence gate approach; unresolved-question register.
- **Not produced:** application code, OpenAPI artefact, DDL/migrations, test code, configuration files, installations/downloads, Git operations, executed test results, answers to Q-001..Q-016, changes to requirements/AC/architecture/data model/API/UI/technology baseline.
- **Status:** Approved — 2026-12-27 by the project owner (no conditions stated); Steps 1–4 remain approved; Step 5 approved and complete; Step 6 (architecture exit review) is in progress. No implementation code is authorised by this document; implementation requires separate owner authorisation after the exit review.
