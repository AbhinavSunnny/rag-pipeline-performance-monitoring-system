# ITER-002 Step 1 — System Architecture, Data Flows, Trust Boundaries and Deployment Topology

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-002 — Architecture and Solution Design (Step 1 of the approved roadmap) |
| Step scope | Components, data flows, trust boundaries and deployment topology (roadmap item 1) |
| Document status | **Approved — 2026-12-27** by the project owner: AD-01..AD-10 approved as the baseline architecture; Step 1 complete. Approval conditions (tracker): AD-10 remains applicable (technology was deferred to Step 4 except Streamlit); architecture decisions may be refined in later steps when justified; material changes are documented and brought back for approval; open questions Q-002, Q-003 and Q-005..Q-012 remain visible and tracked |
| Date | 2026-12-27 |
| Basis | Approved ITER-001 requirements (`docs/business_requirements.md`), acceptance criteria (`docs/acceptance_criteria.md`), scenarios, tracker, and the authoritative six-section brief |
| Not in this step | Data model (Step 2), API contracts and UI views (Step 3), technology selection (Step 4), component-level FR/NFR design and AC verification mapping (Step 5) |

> This document defines **logical** structure. Product choices are deliberately not made here; where a technology decision is needed it is listed in §11 as a proposal for Step 4. The only fixed technology constraint is the owner-approved frontend: **Streamlit**. No application code has been written; the roadmap gate requires approval of the architecture before implementation.

## 1. Inputs reviewed before architecture decisions

- Requirements: FR-ING-01..09, FR-INT-01..06, FR-STATE-01..05, FR-HEALTH-01..04, FR-PERF-01..05, FR-OBS-01..05, FR-OBS-30, FR-QUAL-01..10, FR-ALERT-01..07, FR-INV-01..05, FR-INFRA-01..04, FR-CICD-01..06, FR-REL-01..04, FR-VER-01..04, FR-DEPVER-01..03, FR-ROLL-01..05, FR-SEC-01..04, FR-LOAD-01..05, FR-API-01..06, FR-APPR-01..05, FR-UI-01..04, FR-KB-01..09, FR-QA-01..10, FR-QD-01..08, FR-SRC-01..12.
- NFRs: NFR-PERF-01..03, NFR-SCALE-01..02, NFR-AVAIL-01, NFR-SEC-01..03, NFR-OBS-01, NFR-MAINT-01..02, NFR-PORTAB-01, NFR-USE-01, NFR-COST-01, NFR-DATA-01, NFR-TEST-01.
- Infrastructure, reliability, security and approval requirements: INF-01..10, REL-01..10, SEC-01..08, APR-01..08.
- Acceptance criteria: AC-01..AC-64 (including the new grounded-answering, suggestion and preloaded-source criteria) and test catalogue T-01..T-24.
- Brief rules: two components (RAG Application and Reliability Platform), complete workflow, traceability, human approval for consequential actions, monitoring platform useful when the workload is unhealthy, no silent zero for missing data, measurable criteria.

## 2. Architectural principles (derived from the requirements)

| # | Principle | Source |
|---|---|---|
| P-01 | Two separate planes: the **RAG Application** (document upload, knowledge-base management, grounded question answering, question discovery) and the **Reliability/Monitoring Platform** that observes it. The platform also monitors any conforming external RAG service | Brief rule 3; D-011 |
| P-02 | Strict evidence-bounded answering: an answer is generated only from retrieved passages of authorised knowledge bases; absence of sufficient evidence produces abstention, never a pretrained-knowledge answer | FR-QA-02, FR-QA-04, AC-48 |
| P-03 | Every critical record links input, processing run, versions and evidence | AC-03, FR-VER-03, FR-INT-04 |
| P-04 | Consequential actions fail closed without a recorded approval; approvals expire and separation of duties is enforced | FR-APPR-01..05, AC-20 |
| P-05 | Monitoring never sits in the synchronous serving path; its failure must not fail serving, and blind spots must be visible | FR-INT-06, REL-06, NFR-OBS-01 |
| P-06 | Shared ingestion pipeline for uploads and preloaded sources, with quarantine instead of partial indexing | FR-SRC-03, FR-ING-02, FR-ING-07 |
| P-07 | Isolation: tenants and knowledge-base scopes are enforced at retrieval; evaluation/benchmark datasets are kept outside production knowledge bases | FR-KB-07, FR-SRC-08, AC-58, AC-64 |
| P-08 | Missing telemetry or invalid input is never treated as success or zero | Brief rule 9; FR-OBS, FR-QA-03 |
| P-09 | Definitions and contracts before implementation; technologies selected with recorded trade-offs in Step 4 | Rule 10; ITER-002 roadmap |

## 3. System context

| Actor / system | Interaction with the architecture | Requirement anchor |
|---|---|---|
| Technical support staff, service managers, security analysts, IT operations | Use the Streamlit UI to upload documents, manage knowledge bases, ask questions, review suggestions, read answers and citations | FR-UI-01..04, FR-API-01..06 |
| Content owners | Upload, curate, approve quarantine release and re-index | FR-KB-06, APR-05/APR-07 |
| AI platform engineers, SRE / LLMOps | Configure preloaded sources, run evaluations, operate dashboards, respond to alerts and incidents | FR-SRC, FR-ALERT, FR-INV, FR-OBS |
| AI service owners and approvers | Approve promotions, rollbacks, threshold changes, re-index/delete, benchmark inclusion | APR-01..APR-08 |
| LLM / embedding / reranker providers (external) | Called by the answering and embedding paths; treated as untrusted external dependencies with timeouts, retries, circuit breakers and an egress allow-list | FR-INT-01..03, INF-06 |
| Preloaded documentation sources (network) | Fetched by the source manager under registry control; not user input | FR-SRC-01..05 |
| CI/CD system | Runs validation, evaluation and gate checks; produces release evidence | FR-CICD-01..06, AC-18 |

## 4. Component architecture

### 4.1 RAG Application plane

| Component | Responsibility | Key requirements |
|---|---|---|
| **RA-UI** — Streamlit operational UI (approved frontend) | Thin client: upload screens with per-file state, knowledge-base views, question/answer with citations and abstention display, suggestion panel, Operations Console views (source status, ingestion, alerts), approval queue and evidence view | FR-KB-02, FR-API-03..06, FR-QA-01, FR-UI-01..04, FR-SRC-07 |
| **RA-API** — application API service | Single authenticated contract for all UI actions and external callers; validates input, enforces role/KB scope, orchestrates calls to application services; never performs model or retrieval logic itself | FR-API-01..06, NFR-PERF-03, NFR-SEC-03 |
| **RA-KB** — knowledge-base and document service | Knowledge-base registry (owner, scope, chunking/embedding/retrieval config), document lifecycle and metadata, chunk records with offsets and hashes, index versions, delete/restore with approval gates | FR-KB-01..09, FR-ING-04/06, APR-05/APR-07 |
| **RA-ING** — ingestion pipeline service and workers | The single shared pipeline for both paths: validate → extract → chunk → embed → index; stage tracking, quarantine, dedupe, idempotency, dead-letter, checkpointed runs | FR-ING-01..09, FR-STATE-01..04, FR-KB-03..05, FR-SRC-03, FR-LOAD-01 |
| **RA-SRC** — preloaded source manager | Source registry (version, licence, owner, cadence, target KB, access scope), scheduled/manual update checks, snapshot manifests and diffs, per-source status for the Operations Console, retry; licence gate blocks ingestion | FR-SRC-01..12, AC-59, AC-62, AC-63 |
| **RA-RET** — retrieval service | Scoped retrieval over authorised knowledge bases only; relevance scoring and question coverage inputs for the sufficiency decision; blocks benchmark/evaluation stores from production retrieval | FR-QA-02, FR-QA-03, FR-KB-07, FR-SRC-08, AC-64 |
| **RA-ANS** — answering service | Evidence-sufficiency decision, generation orchestration, post-generation citation validation, claim-to-evidence check, conflict and premise handling, abstention reason codes, answer record | FR-QA-01..10, AC-46..AC-53, AC-55 |
| **RA-QD** — question discovery service | Document-level and KB-level suggestion generation, evidence validation via the same sufficiency rule, dedupe/ranking, refresh on document change, job records | FR-QD-01..08, AC-54 |
| **RA-EVAL** — evaluation harness | Runs curated golden sets (supported, partial, out-of-scope, closed-book lure, conflict, premise, irrelevant retrieval) and suggestion answerability checks; writes evaluation reports; gates releases | FR-QUAL-01..04, FR-QUAL-08, FR-CICD-03, AC-02, AC-16, AC-46..AC-54 |
| **RA-AUDIT** — audit and approval service | Append-only audit record, approval requests and decisions (APR-01..08), expiry/fail-closed enforcement, evidence references | FR-APPR-01..05, SEC-03/05, AC-20, AC-24 |

### 4.2 Reliability/Monitoring Platform plane

| Component | Responsibility | Key requirements |
|---|---|---|
| **RP-INSTR** — instrumentation layer (adapters) | Emits metrics, logs and spans from the RAG Application and platform components; propagates request/trace IDs; emits required resource metadata; bounded local buffer with drop counters when the telemetry path is down; error-biased sampling | FR-OBS-01..04, FR-OBS-30, FR-INT-04/05, FR-PERF-01..05, FR-VER-03 |
| **RP-COL** — telemetry gateway / collector | Receives or scrapes telemetry per source, authenticates per-source credentials, validates schema, dedupes, applies retention/redaction, exposes ingest health | FR-OBS, FR-SRC (reuse), NFR-SCALE-02, SEC-01, SEC-04 |
| **RP-STORE** — observability stores | Metrics store, log store, trace store, evidence/object store; retention and legal hold per data class | FR-OBS-05, SEC-06, INF-03, NFR-DATA-01 |
| **RP-DET** — detection and alerting engine | Threshold, baseline-deviation and trend detection; dedupe, suppression windows, severity routing; alert content with version/stage/metric vs baseline/runbook link | FR-ALERT-01..07, AC-13, AC-14, AC-23, AC-25 |
| **RP-INC** — incident and evidence service | Incident records, timeline reconstruction, evidence bundles (metrics, logs, traces, versions, changes, approvals), annotations, redacted export | FR-INV-01..05, FR-HEALTH-04, AC-24 |
| **RP-REL** — release, version and deployment verification service | Version registry (code, prompt, model, embedding, reranker, chunking, index, eval set, monitoring config), release stages, deployment verification, rollback tracking, release evidence package | FR-VER-01..04, FR-REL-01..04, FR-DEPVER-01..03, FR-ROLL-01..05, FR-CICD-05 |
| **RP-CICD** — CI/CD pipeline definition | Runs static checks, unit/integration tests, evaluation gate, load and failure suites; blocks promotion on failure; records results | FR-CICD-01..06, FR-LOAD-01..05, AC-18, AC-22 |
| **RP-OPS** — Operations Console (view inside RA-UI) | Operational views over platform data: service health, SLO status, alerts, incidents, release status, source ingestion status and failures | FR-API-03, FR-HEALTH-04, FR-OBS-04, FR-SRC-07 |

### 4.3 Shared concerns

| Concern | Components involved | Requirement anchor |
|---|---|---|
| Identity, roles and scope enforcement | RA-API (enforcement point), RA-AUDIT, stores (tenant-scoped data) | SEC-01..02, FR-KB-07, NFR-SEC-03 |
| Configuration and secrets | Configuration providers for both planes; secret injection from environment/secret manager; startup validation | FR-SEC-01..04, INF-01/05, NFR-MAINT-02 |
| Persistent state | Workflow-state store (runs, steps, checkpoints), document/index stores, audit store, evaluation store (isolated), telemetry stores | FR-STATE-01..05, INF-03, FR-SRC-08 |
| Correlation and versioning | Request/trace IDs, run IDs, version labels propagated across calls, events and citations | FR-INT-04, FR-VER-03, AC-03, AC-17 |

## 5. Data flows

| ID | Flow | Path | Notes |
|---|---|---|---|
| DF-01 | User document upload | RA-UI → RA-API (auth, scope) → RA-ING → RA-KB (versions) → index store; events to audit and telemetry | Shared pipeline; quarantine on invalid/empty extraction; citations reference resulting chunk IDs |
| DF-02 | Preloaded source sync | RA-SRC (registry, licence/version gate) → RA-ING (same pipeline) → RA-KB (snapshot, manifest, diff) → index store | Scheduled or manual; source status and failures to RA-AUDIT and Operations Console; nothing ingested without a registry record |
| DF-03 | Grounded question answering | RA-UI/API → RA-ANS → RA-RET (authorised KBs, exclude eval store) → RA-ANS (sufficiency decision → generate → citation validation → grounding check → answer or abstain) → answer record + audit | External LLM/embedding calls only inside RA-ANS/RA-ING with timeouts, retries, circuit breakers |
| DF-04 | Question discovery | RA-QD → (document/KB chunks) → candidate generation → RA-RET/RA-ANS sufficiency validation → suggestion store → RA-UI | Regenerated on document version, chunking, embedding or prompt change; failures do not block ingestion |
| DF-05 | Evaluation run | RA-EVAL (golden/benchmark sets, isolated store) → RA-RET/RA-QA path in test mode → report → release gate (RP-CICD) and quality alerts (RP-DET) | Benchmark content never enters production KBs (AC-64) |
| DF-06 | Telemetry collection | RA/RP components → RP-INSTR → RP-COL → RP-STORE | Async; bounded buffers; per-source authentication; redaction before storage; gap reporting |
| DF-07 | Detection to incident | RP-STORE → RP-DET → alert → RP-INC (bundle, timeline) → Operations Console; approvals where required | Alert content carries versions, baseline comparison, runbook link |
| DF-08 | Release, approval and rollback | RP-CICD gates → approval request (RA-AUDIT) → RA-UI approval queue → promotion → deployment verification → rollback if failed | Fail-closed; every step recorded with evidence package |
| DF-09 | Access-scope decision | Every read path (retrieval, suggestions, evidence view, audit) checks user role and KB/tenant scope before returning data | Denied attempts audited (AC-58) |

## 6. Trust boundaries

| Boundary | Inside | Outside | Controls |
|---|---|---|---|
| TB-01 | RAG Application services and stores | Users / browsers (Internet or corporate network) | Authentication on every UI/API call (SEC-01); role checks (SEC-02); input validation (FR-API-02); TLS (NFR-SEC-01); rate/size limits (SEC-08) |
| TB-02 | Each application service | Persistent stores | Service identity per component; least privilege; encryption at rest for prompt/answer data (NFR-SEC-01/03); tenant-scoped queries |
| TB-03 | RA-ANS / RA-ING | External LLM, embedding and reranker providers | Provider adapters with timeouts, retries, circuit breakers (FR-INT-02); egress allow-list (INF-06); no secrets in logs (FR-SEC-02); degrade gracefully (REL-05) |
| TB-04 | RAG Application and platform emitters | Telemetry gateway | Per-source authentication and namespace scoping (SEC-01, FR-OBS); schema validation; redaction (SEC-04) |
| TB-05 | Any operational user | Consequential action execution | Approval workflow with expiry and separation of duties (FR-APPR-01..05); re-authentication at decision time (FR-UI-04/05 pending); audit record (SEC-03/05) |
| TB-06 | Production knowledge bases | Evaluation / benchmark store | Logical and index-level separation; production retrieval cannot read eval store (FR-SRC-08, AC-64); inclusion only with recorded approval and marker |
| TB-07 | Tenant A | Tenant B in shared stores | Data partitioned by tenant/KB scope; every read path filtered; negative tests (AC-58) |

## 7. Deployment topology

### 7.1 Environments

| Environment | Purpose | Notes |
|---|---|---|
| Development | Local, runnable without cloud dependencies | INF-10; containers for each deployable unit; no production data |
| Staging | Release candidate validation, load and failure tests, evaluation gate, rollback drills | Mirrors production topology; isolated credentials/data (INF-05) |
| Production | Serving users and monitoring; approvals required for promotion | HA where required by NFR-AVAIL-01; separate data and credentials |

### 7.2 Logical deployment units (per environment)

```
                    ┌──────────── Users / Approvers / SRE ────────────┐
                    │              (browser, TLS)                     │
                    └───────────────────────┬─────────────────────────┘
                                            │ TB-01
                                   ┌────────▼─────────┐
                                   │  RA-UI (Streamlit)│
                                   └────────┬─────────┘
                                            │
                                   ┌────────▼─────────┐        ┌──────────────────┐
                                   │   RA-API (auth,   │◄──────►│  RA-AUDIT        │
                                   │   scope, routing) │        │  (audit, approvals)│
                                   └───┬───────┬──────┘        └──────────────────┘
                                       │       │
            ┌──────────────────────────┘       └────────────────────────────┐
            │                                                              │
   ┌────────▼────────┐   ┌─────────────┐   ┌──────────────┐   ┌───────────▼────────┐
   │ RA-ING workers  │◄──┤  RA-SRC     │   │  RA-ANS      │   │  RA-QD             │
   │ (shared pipeline)│  │ (registry,  │   │  (retrieve,  │   │ (suggestions)       │
   └────────┬────────┘   │  snapshots) │   │  sufficiency,│   └───────────┬────────┘
            │            └─────────────┘   │  grounding)  │               │
            │                              └──────┬───────┘               │
            ▼                                     ▼                       ▼
   ┌────────────────────────────────────────────────────────────────────────────┐
   │  Data layer: document/version store │ vector index │ object store (raw,     │
   │  evidence) │ job/state store │ audit store │ evaluation store (isolated)   │
   └────────────────────────────────────────────────────────────────────────────┘
            │                                        ▲
            │ TB-04 (telemetry, async)               │ external calls (TB-03)
            ▼                                        │
   ┌───────────────────────────────┐        ┌────────┴─────────┐
   │ Reliability Platform           │        │ LLM / embedding   │
   │ RP-COL → RP-STORE → RP-DET →   │        │ providers         │
   │ RP-INC ; RP-REL ; RP-CICD      │        └──────────────────┘
   │ Operations Console views in UI │
   └───────────────────────────────┘
```

### 7.3 Topology rules

1. **Serving path independence (REL-06, FR-INT-06):** telemetry emission is asynchronous; if RP-COL or RP-STORE is unavailable, RA-ING/RA-ANS continue to serve from bounded local buffers; gaps are reported, never zero.
2. **No platform in the synchronous answer path:** RA-ANS depends on retrieval, stores and the LLM provider only; alerting and incident services observe, they do not gate answers.
3. **Workers:** ingestion, source sync, suggestion generation and evaluation run as separate worker processes consuming a queue (INF-04), so long-running jobs cannot starve the API.
4. **Stores are split by data class (INF-03):** workflow/version/audit stores (relational/document), vector index, metrics/log/trace stores, object store for raw documents and evidence bundles. Product selection is Step 4.
5. **Evaluation isolation:** RA-EVAL reads from a separate evaluation/benchmark store and never writes to production KB indexes; production retrieval components are configured without access to that store.
6. **External access:** only RA-ANS and RA-ING make outbound provider calls, through a configured egress allow-list (INF-06); RA-SRC is the only component that fetches preloaded documentation, from registry-approved locations with a licence gate.
7. **Backups and restore:** state stores, version registry, audit store and SBOM/index metadata have backup with tested restore (INF-08); evaluation store and telemetry stores per retention policy.
8. **Environments:** dev, staging, production with isolated credentials and data (INF-05); IaC describes environments (INF-09); every component containerised with pinned digests (INF-01).

## 8. Cross-cutting behaviour

| Concern | Design position | Requirement |
|---|---|---|
| Correlation and identifiers | One request ID created at RA-API; trace/span IDs and run IDs propagated to workers, stores, audit and telemetry; every answer record holds the evidence-set reference and versions | FR-INT-04, FR-QA-10, AC-55 |
| Versioning | Document/index/snapshot versions are immutable; re-index creates a new version and old citations resolve; release and model versions recorded against telemetry | FR-KB-05, FR-VER-01..03, FR-SRC-02/05 |
| Approval gates | Any consequence (promotion, rollback, delete/bulk re-index, threshold change, source enable/disable, benchmark inclusion) goes through RA-AUDIT with expiry and dual control per APR-01..08 | FR-APPR, APR table, AC-20 |
| Failure isolation | Circuit breakers per dependency; retries with backoff and idempotency; dead-letter queues; quarantine for ingestion; buffered telemetry with drop counters | FR-INT-02, REL-01..04, FR-STATE-04, FR-ING-07 |
| Data protection | Redaction before storage in logs/traces/evidence; raw-content access under APR-06; retention per data class | SEC-04, SEC-06, FR-QA-10 |
| Self-monitoring | The platform monitors its own health, ingest lag and queue backlog; missing data raises data-quality signal | NFR-OBS-01, FR-SRC-07 |

## 9. Failure-mode walk-throughs (architecture checks)

1. **LLM provider outage:** RA-ANS returns typed degradation or abstains with `insufficient_evidence` when generation is impossible; RA-ING pauses embedding with checkpoint; alert raised via RP-DET; serving and monitoring stay up (REL-05, AC-09).
2. **Telemetry collector down:** emitters buffer within bounds and count drops; Operations Console flags the gap; no effect on answering latency (REL-06, NFR-OBS-01).
3. **Source fetch failure (e.g. site 503):** RA-SRC marks the source `failed` with reason, quarantines failed pages, continues other sources, shows status in the Operations Console (FR-SRC-07, AC-63).
4. **Conflicting documents:** RA-ANS returns both citations with versions or abstains with `contradictory_evidence`; never silently picks one (FR-QA-07, AC-49).
5. **Benchmark leak attempt:** production retrieval path has no route to the evaluation store; adding benchmark content to a production KB is blocked unless approved and marked (FR-SRC-08, AC-64).
6. **Re-index while users ask questions:** immutable index versions allow in-flight and historical citations to resolve; switch of the "current" pointer is atomic (FR-KB-05).

## 10. Component-to-requirement traceability (summary)

| Requirement group | Primary components |
|---|---|
| FR-ING-01..09, FR-STATE-01..05 | RA-ING, RA-KB |
| FR-KB-01..09 | RA-KB, RA-SRC |
| FR-SRC-01..12 | RA-SRC, RA-ING, RA-UI (Operations Console), RP-DET |
| FR-QA-01..10 | RA-ANS, RA-RET, RA-API |
| FR-QD-01..08 | RA-QD, RA-RET |
| FR-QUAL-01..10 | RA-EVAL, RP-DET |
| FR-PERF-01..05, FR-OBS-01..05, FR-OBS-30, FR-INT-01..06 | RP-INSTR, RP-COL, RP-STORE, RA-ANS, RA-ING |
| FR-HEALTH-01..04, FR-ALERT-01..07, FR-INV-01..05 | RP-DET, RP-INC, RP-OPS |
| FR-CICD-01..06, FR-REL-01..04, FR-DEPVER-01..03, FR-ROLL-01..05 | RP-CICD, RP-REL, RA-AUDIT |
| FR-VER-01..04 | RP-REL, RA-KB (document versions) |
| FR-SEC-01..04, SEC-01..08 | RA-API, all stores, RP-COL |
| FR-LOAD-01..05 | RP-CICD, RA-EVAL |
| FR-API-01..06, FR-UI-01..04 | RA-API, RA-UI |
| FR-APPR-01..05, APR-01..08 | RA-AUDIT, RA-UI |
| FR-INFRA-01..04, INF-01..10 | RP-INSTR, RP-COL, RP-STORE, deployment topology |

## 11. Approved Step 1 decisions (AD-01..AD-10 approved 2026-12-27)

| ADR | Decision | Rationale | Impact if rejected |
|---|---|---|---|
| AD-01 | Two-plane architecture (RAG Application and Reliability Platform) with shared data layer but separate runtime concerns | Brief rule 3; D-011; keeps P-05 isolation | Would need a single-plane design and re-derivation of failure isolation |
| AD-02 | Streamlit UI is a thin client; all logic and scope enforcement live in RA-API | Approved frontend; SEC-01/AC-58; avoids duplicated rules in the UI | Would require per-rule enforcement in UI |
| AD-03 | One shared ingestion pipeline (RA-ING) for uploads and preloaded sources | FR-SRC-03, FR-ING-02..09 | Separate pipelines would duplicate validation and divergence risk |
| AD-04 | Answering service decides sufficiency before generation and validates citations after; retrieval has no path to evaluation store | FR-QA-02..06, AC-46..AC-52, AC-64 | Weaker guarantee against unsupported answers |
| AD-05 | No platform component is in the synchronous answering path; telemetry is buffered and asynchronous | REL-06, FR-INT-06 | Monitoring outage could affect serving |
| AD-06 | Evaluation/benchmark store is logically separate and not reachable from production retrieval | FR-SRC-08, AC-64 | Benchmark leakage risk |
| AD-07 | Approval service is central (RA-AUDIT) and fail-closed for all consequential actions | FR-APPR, AC-20 | Approval logic scattered; audit gaps |
| AD-08 | Document/index/snapshot versions are immutable; re-index appends a version rather than mutating | FR-KB-05, AC-55 | Citations to old answers break |
| AD-09 | Ingestion, source sync, suggestion generation and evaluation run as queued workers, not in-request | INF-04, FR-STATE | Long jobs could block the API |
| AD-10 | Technology choices for API runtime, queue, stores and telemetry stack are deferred to Step 4; only Streamlit is fixed | Roadmap step 4; owner constraint | Premature lock-in |

## 12. Open questions affecting the architecture (tracker references)

- Q-002, Q-005, Q-009..Q-012: scope of the first deployment, providers, knowledge bases, thresholds, pinned source versions.
- Q-003, Q-006, Q-008: SLO policy, named approver roles, monitoring storage/cost ceiling.
- Q-007: golden-set process for evaluation (feeds RA-EVAL).

## 13. Boundary of this step and next steps

- **Done in Step 1:** logical components, data flows, trust boundaries, deployment topology, approved architecture decisions AD-01..AD-10 (approved 2026-12-27).
- **Deferred to Step 2:** data model (entities, states, relationships) for workflow state, versions, evaluations, alerts, incidents, approvals, audit.
- **Deferred to Step 3:** API contracts and operational UI views.
- **Deferred to Step 4:** technology choices per component with trade-offs (including runtime for the API, queue, stores, telemetry stack, and the vector index).
- **Deferred to Step 5:** component-level FR/NFR design and AC-to-verification mapping.
- No implementation code has been written; implementation remains subject to separate owner authorisation after the architecture exit review (roadmap exit criterion).
