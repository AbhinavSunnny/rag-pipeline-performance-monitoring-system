# ITER-003 — Implementation Phase 1 Plan: Local Core RAG Slice and Verification Harness

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-003 — Implementation Phase 1 (planning) |
| Document status | **Approved — 2026-12-27** by the project owner: ITER-003 plan approved; **Step 1 approved/completed**; **Step 2 approved/completed**; **Step 3 approved/completed**; **Step 4 approved with explicit Step 7 deferrals (outstanding mandatory obligations open, not complete)**; **Step 5 approved/completed**; **Step 6 approved/completed 2026-12-27**; **Step 7 approved/completed 2026-12-27 — ITER-003 closed** |
| Revision | 0.1 (2026-12-27) — initial ITER-003 plan; **approved 2026-12-27 by the project owner: ITER-003 plan approved; Step 1 started only**; Step 1 approved and Step 2 implemented 2026-12-27; Step 5 approved and Step 6 implemented 2026-12-27 |
| Approval | Approved 2026-12-27 by the project owner ("Approve ITER-003 plan and begin Step 1 only..."); Step 1 requirements confirmed 2026-12-27; Step 1 approved 2026-12-27; Step 2 approved 2026-12-27; Step 3 approved 2026-12-27; Step 4 approved 2026-12-27 with explicit deferral of quarantine release and new document-version replacement to Step 7 (open mandatory obligations, not complete); Step 5 approved 2026-12-27; Step 6 approved/completed 2026-12-27; Step 7 approved/completed 2026-12-27; ITER-003 closed 2026-12-27; no Step 8 |
| Date | 2026-12-27 |
| Basis | Approved ITER-001 requirements/acceptance criteria; approved ITER-002 architecture baseline — Steps 1–6 complete and ITER-002 approved 2026-12-27 (AD-01..AD-10; data model revision 0.6 incl. AM-01; API/UI revision 0.3 APIC-01..APIC-14/UIV-01..UIV-11; technology baseline revision 0.2 TD-01..TD-20; component design/AC verification mapping revision 0.1; exit review revision 0.1) |
| Not in this task | Implementation code, schema DDL/migrations, OpenAPI artefact, tests, Compose/Docker files, installs/downloads, Git operations, answering Q-001..Q-016, ITER-004 work |

> ITER-003 is proposed as **Implementation Phase 1**: a local, development-profile core slice of the RAG Application plane plus the shared governance/data/evaluation foundations and a verification harness. It is not the full Reliability Platform and not a production deployment; those are proposed for ITER-004. No code is written until this plan is approved and the owner authorises Step 1. All open questions Q-001..Q-016 remain unresolved and must be resolved by the owner where they block a step; this plan does not silently assume any value.

## 1. Objective and rationale

ITER-002 defined a complete architecture with no code. The next phase should reduce delivery risk by proving the hardest user-facing path end-to-end on the approved local profile before building the full monitoring platform and production hardening. ITER-003 therefore proposes to implement and test:

1. the shared local development foundation and pinned technology baseline;
2. the PostgreSQL data layer, audit chain, central fail-closed approval engine and configuration governance;
3. the Operational API foundation (auth, tenant/KB scope, errors, idempotency, pagination, audit rule, OpenAPI);
4. knowledge-base/document lifecycle and the shared ingestion pipeline with the local filesystem ObjectStore driver;
5. scoped hybrid retrieval and grounded answering with abstention, citations, claim/conflict/premise checks, and a provider adapter tested against a controlled test provider (no real provider selected);
6. preloaded-source registry/snapshot flow (fixture sources only), question suggestions, and the isolated evaluation harness;
7. the Streamlit operational UI slice for the implemented views, including approval/evidence and state-matrix behaviour;
8. verification evidence and an implementation exit review.

Why this split: the RAG Application plane is where the core correctness and safety risks live (grounded answering, citations, abstention, tenant isolation, approval enforcement, ingestion integrity, evaluation isolation). The Reliability Platform (metrics/logs/traces stack, detection/alerting, incidents/evidence, release/deployment verification/rollback) and production readiness remain fully in scope for architecture compliance but are proposed for ITER-004, so each phase can be reviewed and accepted without a single unreviewable change set. The approved architecture is unchanged; this is sequencing, not re-scoping requirements.

## 2. Proposed scope

### 2.1 In scope for ITER-003 (subject to owner approval)

- Local development profile only (TD-01..TD-07, TD-08, TD-14, TD-15, TD-17 local parts): Python 3.12 service foundation, FastAPI/Pydantic v2, PostgreSQL 17 + pgvector, Celery 5/Valkey 8, local filesystem ObjectStore driver with the same interface as the production S3-compatible driver, development OIDC test issuer, local Caddy optional.
- RAG Application components: RA-API, RA-UI, RA-KB, RA-ING, RA-RET, RA-ANS, RA-QD, RA-EVAL, RA-AUDIT, RA-SRC (fixture sources only).
- Shared foundations: data schema/migrations matching approved data model revision 0.6 (DM-01..DM-16, AM-01, R-01..R-21, I-01..I-32 as applicable), audit append-only chain/outbox, central approval workflow, configuration versioning, raw-content field encryption plumbing, OTel instrumentation hooks.
- Verification harness: pytest/contract/integration/E2E/evaluation/failure/security tests, testcontainers for PostgreSQL/Valkey, Playwright + axe-core baseline checks, synthetic test fixtures (never mistaken for approved golden sets), OpenAPI artefact authored from approved contracts, CI workflow definition.
- Documentation produced during implementation: implementation notes, API OpenAPI, migrations notes, test/verification reports, operational runbook draft for the local profile, phase execution log/prompt history.

### 2.2 Explicitly out of scope for ITER-003 (carried to ITER-004 or later owner authorisation)

- The complete Reliability Platform: OTel Collector pipeline hardening, VictoriaMetrics/Loki/Tempo stack, RP-DET alert evaluation, RP-INC incident/evidence workflow, RP-REL release/deployment verification/rollback/waiver, RP-CICD full gate/load/failure pipeline, RP-OPS full operations console.
- Staging/production deployment, Kubernetes manifests, S3-compatible production object storage with object-lock validation, HA, backup/restore drills, production scaling/load/soak tests.
- Real external provider selection/keys and real provider acceptance; real preloaded-source ingestion beyond test fixtures; final golden datasets and thresholds; real approval roles/quorum/reauthentication policy values.
- Any change to approved requirements, acceptance criteria, AD-01..AD-10, data model/API/UI/technology decisions; such changes require an approved amendment.
- ITER-003 acceptance of all 45 ACs: final AC sign-off is proposed for ITER-004 after the full platform and real provider/source decisions; ITER-003 verifies its implemented slice and reports pending/deferred ACs explicitly.

## 3. Prerequisites and owner decisions needed before or during the plan

No open question is answered by this plan. Gate 0 requires the owner to approve this plan and confirm which decisions are needed before Step 1; remaining questions stay tracked and block only the steps that depend on them.

| Ref | Decision still needed | When it matters in ITER-003 | Plan handling without a decision |
|---|---|---|---|
| Q-002, Q-009 | First-release scope, initial KBs/document classes/owners | Steps 4–7 (seed data, UI scope) | Build generic KB/document capabilities; do not invent seed KBs or content |
| Q-005, Q-011 | LLM/embedding/reranker provider and self-hosting; abstention when provider unavailable | Steps 5–6 and final quality tests | ProviderAdapter built; deterministic test provider/fake model allowed only for tests; no real provider assumed or configured; final provider-bound acceptance deferred |
| Q-006, Q-016 | Named approver roles, quorum/SoD, reauthentication window | Step 2–3 approval engine and Step 7 approval UI | Engine policy-configurable; tests use explicitly labelled test policy fixtures, not production defaults; approval of test policy needed if enforced beyond unit tests |
| Q-004, Q-015 | Redaction data classes, retention values, legal hold | Steps 2, 5, 7, 8 | Encryption/redaction hooks implemented; retention values/config left unset or test-only; no production retention claim |
| Q-007 | Golden question set/ground-truth process | Steps 6 and 8 evaluation | Synthetic fixtures only; reports clearly distinguish synthetic fixtures from approved golden sets; final AC-02/AC-16 acceptance deferred |
| Q-010 | Sufficiency/relevance thresholds and conflict policy | Steps 5–6 | Versioned test configuration values only; no production threshold assumed; ABSTAINS/answer tests use labelled test configs |
| Q-012 | Pinned versions of the five approved sources | Step 6 source fixtures | Fixture documents only; no ingestion of the five real sources until owner supplies pins/licences |
| Q-013 | Platform source registry ownership/governance | Step 6 fixture source changes | Tenant-scoped fixture sources only; no platform source ownership assumed |
| Q-008 | Monitoring managed vs self-hosted and cost ceiling | Deferred to ITER-004 | Only OTel instrumentation hooks in ITER-003; no observability stack cost decisions |
| Q-003, Q-001 | Real SLOs and selected efficiency workflow/baseline | Deferred to ITER-004 (AC-04/AC-22 etc.) | No SLO or efficiency targets invented |
| Q-014 | Historical prompt-truncation note | Not implementation-blocking | Remains tracker record only |
| Q-017 | Approval targets for APR-07/APR-08 | Already resolved by AM-01 | Use approved revision 0.6 data model |

Implementation-time checks from Step 4/5 also apply at Gate 0/Step 1: confirm free disk (~32 GB previously reported, recheck), verify linux/arm64 image support, pin exact patch versions/digests, confirm licence/SBOM review for any tooling introduced, and do not use production data or credentials.

## 4. Proposed ITER-003 steps and review gates

Each step is authorised only after owner review of the preceding step; the owner may group approvals or request changes. All steps preserve the approved architecture; any deviation is proposed to the owner first.

| Step | Scope | Deliverables / evidence | Exit/check before next step |
|---|---|---|---|
| **0. Plan approval and readiness** | Owner approves this plan, confirms scope for ITER-003, identifies decisions needed for Step 1, confirms environment/free disk and licence checks | Approved ITER-003 plan; decision log entries for resolved items (without resolving Q-001..Q-016 unless owner explicitly decides) | Plan approved; Gate 0 decisions recorded; explicit authorisation for Step 1 |
| **1. Local development foundation** | Repository/tooling foundation under the existing skeleton: Python 3.12 project metadata and pinned dependencies; pre-commit (Ruff/mypy/pytest); importable package layout for services; Compose minimal profile (PostgreSQL 17 + pgvector, Valkey 8, optional Caddy; local object directory); development config with Pydantic Settings; testcontainers setup; CI workflow skeleton; no business logic | Runnable local foundation; version lockfiles/digests; smoke test commands; README/local development note; security scan (no secrets) | Smoke tests pass on Apple M1/16 GB/arm64; no secrets; versions pinned and arm64 verified; free disk checked |
| **2. Data layer, audit and approval core** | Migrations/schema implementing approved data model revision 0.6 (core entities incl. source/document/version/chunk/index, jobs/workflow/stage/idempotency/dead letter, audit_event/audit_outbox, approval_request/approval_decision/approval_gate, evidence, verification_waiver, quarantine, config/change records); PostgreSQL roles/schema privileges and RLS foundation with transaction-local tenant context; append-only audit hash chain/outbox + Ed25519 anchor plumbing (local dev non-authoritative retention); central approval engine with binding digest, quorum/SoD/step-up hooks, expiry/invalidation/target resolution incl. AM-01; tests for constraints/invariants and approval negatives | SQL migrations + migration notes; repository/data-access tests; audit chain verification test; approval engine unit/integration tests (negative: bypass/self-approval/expired/gate-fail/binding mismatch); RLS/scope tests | Migrations match approved data model; constraint/approval/audit tests pass; no unapproved schema additions; owner review of schema diff |
| **3. API foundation and identity** | FastAPI app with approved `/api/v1` conventions: request/correlation ID, OIDC JWT validation against development test issuer (optional Keycloak in integration profile later), roles/capabilities/KB scope resolution, Pydantic validation, error envelope/typed errors including abstention semantics, idempotency (`Idempotency-Key`), pagination, audit write rule/outbox, rate/size limit hooks; generated OpenAPI 3.1 draft; health/ready endpoints | API skeleton with OpenAPI artefact draft; auth/scope/error/idempotency contract tests; audit-write tests; security tests for missing/invalid token and scope | Contract tests match approved APIC; negative auth/scope tests pass; audit rule enforced; no model/retrieval logic in RA-API |
| **4. Knowledge base, documents and shared ingestion** | KB/document/version/quarantine APIs and services; upload handling with metadata validation and local filesystem ObjectStore driver behind the ObjectStore interface; Celery/Valkey queues with PostgreSQL authoritative state/checkpoints/idempotency/DLQ; shared pipeline stages validate→extract→chunk→embed(test provider)→index build→validate→activate; parser adapters (pypdf/python-docx/trafilatura/markdown-it-py/tiktoken); immutable index versions and activation pointer; extraction quarantine; upload semantics and job polling | Service modules + API endpoints; worker pipeline; contract/integration tests for upload→index, quarantine, idempotency, interruption/resume, duplicate prevention, reconciliation; local ObjectStore contract tests | AC-07/08/10/11/12 and AC-57 applicable tests pass; shared pipeline parity hooks in place; no partial indexing; owner review of upload/job UX contract |
| **5. Retrieval and grounded answering** | RA-RET: tenant/KB/active-index-scoped hybrid retrieval (PostgreSQL FTS + pgvector HNSW) returning candidate evidence; RA-ANS: sufficiency decision with versioned test config, provider adapter with deterministic test provider only (no real provider), citation validation, claim/grounding checks, conflict/premise handling, abstention reasons, answer/citation persistence, raw-content encryption hook, audit/telemetry; API endpoints for ask/answer; no pretrained fallback; provider-failure typed handling | Retrieval + answering modules/endpoints; synthetic fixture corpus and tests for supported/partial/out-of-scope/conflict/misleading-premise/irrelevant, citations, abstention reasons, provider failure; evaluation-ready result records; security/scope tests | Grounded-answer/abstention/citation/scope tests pass on synthetic fixtures; all answers cite resolvable retrieved chunks; no answer on insufficient evidence; provider test adapter only; owner review of question/answer UX |
| **6. Sources (fixtures), suggestions and evaluation harness** | RA-SRC registry/licence-gate/fetch allow-list/snapshot manifest/page diff/status with fixture local server or files only; no real source ingestion; suggestions generation with evidence links/dedupe/stale refresh and ask integration; RA-EVAL separate evaluation database/roles, dataset/version/case records, metrics (context recall/precision, hit@k, MRR, faithfulness/groundedness, relevance, citation validity, abstention reason accuracy), report storage via ObjectStore, gate_result; synthetic fixtures | Source registry/snapshot/diff/status tests; suggestion tests; evaluation harness + synthetic run report; isolation tests (evaluation DB unreachable from production role) | AC-54 applicable tests, AC-59..AC-63 fixture tests, AC-64 isolation tests, AC-16 harness readiness (synthetic report) pass; no real sources or golden sets invented |
| **7. Streamlit UI slice and instrumentation hooks** | Streamlit app implementing approved views needed for the slice (Overview/Health minimal, KB, Documents & Upload, Document detail, Ask, Answer detail, Suggestions, Quality review, Sources, Evaluations, Approvals queue/detail, Audit, Config & Governance as applicable) with OIDC test login, server-side API calls, action map, 9-state matrix, citation/abstention/conflict display, approval rationale/reauth UI, session expiry, accessibility/keyboard/zoom checks; OTel SDK instrumentation hooks and optional local console/test exporter only (no full observability stack); raw-content grant and redaction-safe evidence display | Streamlit UI code; UI-to-API action mapping tests; Playwright + axe-core baseline checks for implemented views (record residual gaps); accessibility/keyboard report; manual review notes; OTel hook tests | Every implemented UI action has approved API support; approval controls enforce server-side checks; state/accessibility baseline passes or gaps documented; no tokens exposed in browser; owner review |

## 5. Verification and ITER-003 exit criteria

### 5.1 Verification target for ITER-003

Executed tests must produce evidence and honest status. Because Q-005/Q-007/Q-010/Q-011/Q-012 and the full Reliability Platform remain open/deferred, ITER-003 will report per-AC status rather than claiming final acceptance:

- **Targeted for execution within ITER-003 (subject to owner confirming decisions):** AC-03 (core traceability for implemented records), AC-07, AC-08, AC-10, AC-11, AC-12, AC-15 (synthetic invalid-output set), AC-17 (version attribution for implemented components), AC-20, AC-21, AC-54, AC-57, AC-58, AC-59, AC-60, AC-61, AC-62, AC-63, AC-64; AC-16 harness readiness; and AC-46..AC-53/AC-55 on synthetic fixtures with a test provider, clearly labelled provisional pending approved provider/golden-set decisions.
- **Deferred to ITER-004 (not silently marked passed):** AC-01, AC-02, AC-04, AC-05, AC-06, AC-09 full cross-platform, AC-13, AC-14, AC-16 final acceptance, AC-18, AC-19, AC-22, AC-23, AC-24, AC-25, AC-26, AC-56; final provider-bound AC-46..AC-55; full FR/NFR compliance and production readiness.
- No test result is fabricated: if an environment or decision is unavailable, the report records it as blocked/pending with reason.

### 5.2 Proposed ITER-003 exit criteria

1. Owner-approved plan exists and each executed step has been reviewed; no unapproved scope or architecture deviations.
2. Local minimal profile runs the implemented RAG core end-to-end from clean setup: documents ingest/quarantine/index with resumability and idempotency; scoped retrieval returns only authorised production KB evidence; answers either cite resolved evidence or abstain; suggestions and evaluation runs work on synthetic fixtures; approval-gated actions execute only with approved bindings.
3. Migrations match approved data model revision 0.6; API routes/contracts match approved Step 3; UI implemented views map to UIV contracts; no schema/API/UI drift; OpenAPI artefact generated and reviewed; audit/approval/tenant-isolation negative tests pass.
4. Verification report records test evidence, AC status (pass/partial/pending with reasons), unresolved issues and security/accessibility residual gaps; synthetic fixtures clearly distinguished from approved golden sets; open questions Q-001..Q-016 status reflected (any owner-resolved items recorded; others remain open).
5. Implementation exit review documented and approved by owner before ITER-004 planning; production deployment, full Reliability Platform and final AC sign-off remain unauthorised until then.

## 6. Risks and mitigations for ITER-003

| Risk | Mitigation |
|---|---|
| Scope creep into the full Reliability Platform/production | Plan explicitly separates ITER-003 (RAG core + foundations) from ITER-004 (platform + production readiness); owner gates per step |
| Open questions block real provider/source/golden-set acceptance | Use deterministic test provider and synthetic fixtures only; label provisional results; keep Q-001..Q-016 tracked; final acceptance in ITER-004 after owner decisions |
| Local environment limits (Apple M1 16 GB, 256 GB, ~32 GB free reported) | Minimal profile only; no Keycloak/heavy observability locally; recheck free disk; prune images/volumes; arm64 verification and pins at Step 1 |
| Data-model/API drift during implementation | Migrations and API contract tests derived from approved revisions; schema/API review at Steps 2–3; any change requires approved amendment |
| Grounding/approval shortcuts | Tests must include abstention/conflicting/false-premise/irrelevant cases, citation resolution, tenant-isolation negatives, approval bypass/self-approval/expired/binding-mismatch negatives |
| Synthetic fixtures mistaken for real acceptance | Explicit labels in reports/UI fixtures; final AC sign-off deferred; golden sets remain Q-007 |
| Streamlit accessibility limits (RK-01) | Playwright + axe-core baseline and recorded gaps; no claim of full WCAG compliance without checks |
| Time/estimation uncertainty | Each step delivered and reviewed separately; plan does not claim a calendar duration or delivery commitment |

## 7. Decisions requested from the owner

1. Approve ITER-003 scope as **Implementation Phase 1 — Local Core RAG Slice and Verification Harness**, with the full Reliability Platform and production readiness proposed for ITER-004.
2. Approve the step structure (Steps 0–7) and per-step owner gates; authorise Step 0/1 only after any required decisions are recorded.
3. Confirm which of Q-001..Q-016 must be answered before Step 4/5/6 (at minimum: Q-002/Q-009 scope/KBs, Q-005/Q-011 provider/test-provider permission, Q-006/Q-016 approval policy/test policy, Q-004/Q-015 redaction/retention handling, Q-007/Q-010 synthetic fixture/test thresholds, Q-012 source pins). Open questions not resolved remain tracked and blocking where stated; no silent assumptions.
4. Confirm environment free-disk recheck and permission to install development dependencies only when Step 1 is authorised (no installation in this planning task).

## 8. Boundary and status

- **Produced:** ITER-003 plan document (this document), tracker plan entry/status, phase execution log entry and prompt-history record for the planning/approval instructions; Step 1 requirements/disk confirmation report (`docs/iterations/2026-12-27-iter003-step1-foundation-requirements.md`).
- **Not produced:** implementation code, OpenAPI artefact, DDL/migrations, tests, Docker/Compose files, CI workflow files, installations/downloads, Git operations, answers to open questions, Step 2–7 or ITER-004 planning.
- **Status:** Approved — 2026-12-27 by the project owner; **Step 1 approved/completed**; **Step 2 approved/completed**; **Step 3 approved/completed**; **Step 4 approved 2026-12-27 with explicit Step 7 deferrals of `POST /quarantine/{id}/release` and `POST /documents/{doc_id}/versions` (outstanding mandatory FR/API obligations, not complete)**; **Step 5 approved/completed 2026-12-27**; **Step 6 approved/completed 2026-12-27**; **Step 7 approved/completed 2026-12-27 — ITER-003 closed**; Step 4 compatibility corrected to revision 0.3 (Kombu 5.5.x for Celery 5.5.x); ITER-002 remains approved/completed; open questions Q-001..Q-016 remain unresolved. Step 1 reports: `docs/iterations/2026-12-27-iter003-step1-foundation-requirements.md`, `docs/operations/2026-12-27-iter003-step1-foundation-report.md`; Step 2 report: `docs/operations/2026-12-27-iter003-step2-data-audit-approval-report.md` (revision 0.3); Step 3 report: `docs/operations/2026-12-27-iter003-step3-api-identity-report.md` (revision 0.2); Step 4 report: `docs/operations/2026-12-27-iter003-step4-ingestion-report.md` (revision 0.2); Step 5 report: `docs/operations/2026-12-27-iter003-step5-retrieval-answering-report.md` (revision 0.2); Step 6 report: `docs/operations/2026-12-27-iter003-step6-sources-suggestions-evaluation-report.md` (revision 0.1).
