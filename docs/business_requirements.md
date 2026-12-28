# Business Requirements — RAG Pipeline Performance Monitoring System

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-001 — Project Initialization and Business Problem Analysis |
| Document status | Draft for review |
| Last updated | 2026-12-27 |
| Related documents | `business_problem_analysis.md`, `acceptance_criteria.md`, `example_operational_scenarios.md`, `iteration_tracker.md` |

> All numeric values are illustrative examples, not measurements. Targets marked "preserved" come directly from the project specification and must not be weakened.

## Conventions

- **Requirement ID:** `FR-<AREA>-<nn>` for functional, `NFR-<AREA>-<nn>` for non-functional, `INF-<nn>`, `REL-<nn>`, `SEC-<nn>`, `APR-<nn>`.
- **Priority (MoSCoW):** M = Must (required for the complete system), S = Should, C = Could.
- **AC ref:** acceptance criterion IDs defined in `acceptance_criteria.md`.
- Every capability listed in the project specification (§4 of the brief) is mapped in the coverage table at the end; nothing is silently omitted.

---

## 1. Functional Requirements

### 1.1 RAG Document Ingestion and Processing

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-ING-01 | Accept documents from at least: file upload/API submission, batch import, and scheduled source sync; support common formats (PDF, DOCX, TXT, MD, HTML, CSV/JSON) with an extensible parser registry. | M | AC-01, AC-02 |
| FR-ING-02 | Validate every input before processing: non-empty, supported type, size limits, checksum, required metadata (source, owner, version/label), encoding validity, virus/malware scan hook optional. Invalid inputs must be rejected or quarantined with a structured error code and reason, never partially indexed. | M | AC-07 |
| FR-ING-03 | Track each document through explicit stages: received → validated → parsed → chunked → embedded → indexed; persist stage status, timestamps, and errors. | M | AC-01, AC-03, AC-06 |
| FR-ING-04 | Compute and store a content digest per document version so duplicates and changes are distinguishable; re-ingest of an unchanged document must be a no-op. | M | AC-10, AC-11, AC-12 |
| FR-ING-05 | Deduplicate submissions using an idempotency key (document identity + version/digest + request key); concurrent or repeated submissions of the same document must produce exactly one indexed version. | M | AC-10, AC-12 |
| FR-ING-06 | Support deletion/re-index of a document or corpus with traceable lineage to the chunks and vectors removed. | S | AC-03 |
| FR-ING-07 | Quarantine store for invalid/failed items with retry and manual release actions, each action audited. | M | AC-07, AC-24 |
| FR-ING-08 | Handle missing or incomplete inputs (missing metadata, truncated files, empty query, zero-length context) deterministically and report the exact missing field/condition. | M | AC-08 |
| FR-ING-09 | Record embedding model name/version and chunking configuration used for every indexed document. | M | AC-17 |

### 1.2 Model / Service Integration

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-INT-01 | Provider-agnostic adapters for LLM, embedding, reranker, and vector store, each with a declared version and configurable endpoint. | M | AC-01, AC-17 |
| FR-INT-02 | Standard integration controls: explicit timeouts, bounded retries with backoff for retryable errors, circuit breaker per dependency, fallback model/route where configured. | M | AC-09 |
| FR-INT-03 | Structured error taxonomy across dependencies (timeout, rate limit, auth, bad request, server error, content filter, malformed response, unavailable) with retry/failover outcome recorded per attempt. | M | AC-09, AC-15 |
| FR-INT-04 | Propagate a correlation/request ID from the serving API through every stage and dependency call; emit a trace span per stage. | M | AC-03, AC-24 |
| FR-INT-05 | Record token usage, model name/version, and latency per model call; enable cost reporting per request/tenant/period. | S | AC-06 |
| FR-INT-06 | Query serving must degrade gracefully when a non-critical monitoring component is unavailable (telemetry buffered locally, sampling; monitoring outage must not take down serving). | M | REL-06 |

### 1.3 Persistent Workflow State

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-STATE-01 | Persist the state of every long-running workflow (ingestion run, evaluation run, release/rollout, incident, rollback) with explicit states and transition history. | M | AC-01, AC-11 |
| FR-STATE-02 | Steps must be idempotent and checkpointed, so an interrupted run resumes from the last completed step without redoing committed work or producing duplicate records. | M | AC-11, AC-12 |
| FR-STATE-03 | Provide a reconciliation routine that detects and reports duplicate, missing, or inconsistent records after failures/recovery; reconciliation must be runnable on demand and after every recovery. | M | AC-12 |
| FR-STATE-04 | Persist dead-letter records for permanently failed items with error details for later retry or manual disposition. | M | AC-09, AC-12 |
| FR-STATE-05 | All state transitions emit structured events (who/what/when/previous/new state) into the audit log. | M | AC-03, AC-24 |

### 1.4 Service Health Monitoring

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-HEALTH-01 | Liveness and readiness endpoints for the monitoring system and health probes/checks for each monitored dependency (RAG API, vector store, embedding, LLM, queue, database). | M | AC-06, AC-09 |
| FR-HEALTH-02 | Distinguish healthy / degraded / unhealthy / unknown states per dependency and surface the current state with time since last successful check. | M | AC-09 |
| FR-HEALTH-03 | Health checks must run independently of the request path and be schedulable at configurable intervals. | M | AC-06 |
| FR-HEALTH-04 | Synthesize a service health summary view combining dependency health, error rate, latency SLO status, and latest quality evaluation status. | M | AC-06, AC-24 |

### 1.5 Performance Monitoring

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-PERF-01 | Measure end-to-end and per-stage latency for query serving (validate, embed, retrieve, rerank, generate, post-process) and for ingestion jobs; compute p50/p95/p99 and throughput. | M | AC-05, AC-06 |
| FR-PERF-02 | Measure success rate, failure rate, retry rate, and processing time by stage, version, and time window. | M | AC-06 |
| FR-PERF-03 | Compare live metrics against an approved baseline and against the previous release; flag statistically significant deviations. | M | AC-05, AC-13 |
| FR-PERF-04 | Record request volume, concurrent users/requests, and job queue depth; measure p95 response duration and p95 job duration separately. | M | AC-06 |
| FR-PERF-05 | Metrics must carry release/version labels so performance can be compared across versions. | M | AC-17 |

### 1.6 Metrics, Logs and Traces

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-OBS-01 | Emit structured metrics with consistent naming, units, timestamps, and labels. | M | AC-03, AC-06 |
| FR-OBS-02 | Emit structured logs with correlation ID, stage, severity, and redaction of sensitive fields. | M | AC-03, SEC-04 |
| FR-OBS-03 | Emit distributed traces covering the full request path including retrieval and LLM calls, with stage durations and key attributes (model version, document IDs used, token counts). | M | AC-03, AC-24 |
| FR-OBS-04 | Provide query/retrieval of metrics, logs, and traces by time range, request ID, version, stage, and error type. | M | AC-24 |
| FR-OBS-05 | Apply retention policy per data type, configurable; evidence bundles must survive at least the configured audit retention. | M | SEC-06 |
| FR-OBS-30 | Emit answering telemetry: per request status and reason code, grounding score, citation count and validity, retrieval score distribution, knowledge-base and document versions; label with prompt/model/index versions. | M | AC-56 |

### 1.7 Retrieval and Answer Quality Evaluation

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-QUAL-01 | Maintain curated golden question sets with expected answer/key passages and supporting metadata, versioned and reviewable. | M | AC-02, AC-16 |
| FR-QUAL-02 | Compute retrieval quality metrics: context recall, context precision, hit rate@k, MRR (or equivalent), per evaluation run and per version. | M | AC-16 |
| FR-QUAL-03 | Compute answer quality metrics: faithfulness/groundedness to retrieved context, answer relevance, citation validity, and refusal/abstention correctness. | M | AC-16 |
| FR-QUAL-04 | Run evaluations on a schedule, on every release candidate, and on demand after incidents; store results linked to the artefact versions evaluated. | M | AC-16, AC-17 |
| FR-QUAL-05 | Sample live production traffic for quality review with human review queue; record reviewer verdicts. | S | AC-02, AC-16 |
| FR-QUAL-06 | Detect invalid outputs: schema violations, empty answers, missing citations when required, content-filter triggers, answers with no supporting context, out-of-scope refusals. Count and report them. | M | AC-15 |
| FR-QUAL-07 | Compare evaluation runs to baseline and previous run; raise a quality regression alert when drop exceeds configured threshold. | M | AC-13, AC-14 |
| FR-QUAL-08 | Evaluation sets extended with out-of-scope, closed-book-lure, partially-supported, conflicting-document, misleading-premise and irrelevant-retrieval cases; report grounded accuracy, abstention correctness, unsupported-answer rate and citation validity per set and per version. | M | AC-46..AC-53 |
| FR-QUAL-09 | Continuous monitoring of grounding behaviour: abstention rate, grounding-violation rate, citation-resolution failure rate and suggestion answerability are reported per knowledge base and version; deviation from baseline raises an alert. | M | AC-56 |
| FR-QUAL-10 | Periodic human audit of sampled answers with claim-level verdicts (supported / unsupported / citation-mismatch) recorded in the review queue. | S | AC-52 |

### 1.8 Anomaly Detection and Alerts

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-ALERT-01 | Detect anomalies via static thresholds, baseline deviation (e.g. p95 latency vs baseline), and trend detection on error rate, latency, quality metrics, and resource utilisation. | M | AC-13, AC-14 |
| FR-ALERT-02 | Alerts must include severity, affected service/version/stage, metric values vs baseline, time window, and links to dashboards, traces, and runbook. | M | AC-23, AC-24 |
| FR-ALERT-03 | Deduplicate and group related alerts; support suppression/maintenance windows that require recorded justification and expire automatically. | M | AC-25 |
| FR-ALERT-04 | Support alert lifecycle: open → acknowledged → investigating → resolved → closed, with timestamps and owner. | M | AC-24 |
| FR-ALERT-05 | Detect dependency outages and degradation (provider 5xx, 429, timeouts, circuit open) and raise alerts with blast-radius summary (affected request count/rate). | M | AC-09, AC-14 |
| FR-ALERT-06 | Route alerts to the right audience (IT ops, SRE, AI service owner, security) by severity and category; support multiple channels. | S | AC-23 |
| FR-ALERT-07 | Track false positive and false negative outcomes via alert disposition labels provided by responders, and report them. | M | AC-13, AC-14 |

### 1.9 Incident Investigation

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-INV-01 | Create an incident record from an alert or manual report, linked to affected alerts, time window, service, versions, and affected requests. | M | AC-24 |
| FR-INV-02 | Auto-assemble an evidence bundle: metrics snapshot, relevant logs, traces, affected requests, retrieval diagnostics (documents returned), model/version info, recent deployments, configuration changes, approvals. | M | AC-24 |
| FR-INV-03 | Provide timeline reconstruction of the incident from events (alerts, deployments, config changes, state transitions) ordered by time. | M | AC-24 |
| FR-INV-04 | Allow annotating findings, root cause, contributing factors, impact assessment, and follow-up actions; support export of a redacted incident report. | S | AC-24 |
| FR-INV-05 | Support searching and replaying failing requests against candidate fixes in a non-production environment, recording before/after results. | C | AC-12, AC-16 |

### 1.10 Infrastructure Monitoring

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-INFRA-01 | Collect host/container resource metrics: CPU, memory, disk usage, disk I/O, network, GPU utilisation/memory if present. | M | AC-26 |
| FR-INFRA-02 | Collect application infrastructure metrics: queue depth and age, worker count, connection pool usage, vector store latency and index size. | M | AC-26 |
| FR-INFRA-03 | Detect saturation and capacity risks against thresholds and trends; alert with forecast to threshold where possible. | M | AC-26, AC-13 |
| FR-INFRA-04 | Correlate infrastructure events with service performance and release events. | S | AC-24 |

### 1.11 CI/CD and Automated Validation

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-CICD-01 | Pipeline runs on every change: static checks, unit tests, schema validation, secret scan, dependency scan. | M | AC-18 |
| FR-CICD-02 | Automated integration tests in an isolated environment covering ingestion, retrieval, generation, and monitoring APIs. | M | AC-01, AC-18 |
| FR-CICD-03 | Automated quality evaluation gate: run golden-set evaluation and compare against baseline; block release if below threshold. | M | AC-16, AC-18 |
| FR-CICD-04 | Automated load and failure test suite executed before production promotion, with results compared to baseline. | M | AC-22 |
| FR-CICD-05 | Produce a signed/immutable release evidence package: version identifiers, commit, test results, evaluation results, load test results, approvals. | M | AC-18, AC-24 |
| FR-CICD-06 | Pipeline must be reproducible and declarative; no manual steps required for validation. | M | AC-18 |

### 1.12 Controlled Release Stages

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-REL-01 | Support explicit release stages: dev → staging/integration → canary (limited traffic) → production; promotion between stages requires the previous stage's gate to pass. | M | AC-18 |
| FR-REL-02 | Canary stage must compare canary vs stable metrics and quality on the same time window and automatically hold or abort on breach. | M | AC-18 |
| FR-REL-03 | Release process must support approval gates per stage with named approver and recorded decision. | M | AC-20 |
| FR-REL-04 | Support scheduled/quiet-period constraints for production promotion where configured. | C | AC-18 |

### 1.13 Version Tracking

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-VER-01 | Maintain a version registry for every artefact: application code/image, prompt templates, model identifiers, embedding model, reranker, chunking config, index snapshot, evaluation set, monitoring configuration. | M | AC-17 |
| FR-VER-02 | Each version has an immutable ID and digest (content hash), creation time/author, and lineage to its parent version. | M | AC-17 |
| FR-VER-03 | Every metric, trace, evaluation result, alert, and incident must be attributable to the exact versions active at the time. | M | AC-17 |
| FR-VER-04 | Provide a diff between versions of prompts/config and an impact summary of observed metrics/quality before and after. | S | AC-17 |

### 1.14 Deployment Verification

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-DEPVER-01 | Post-deployment verification checks run automatically at each stage: health endpoints, smoke requests, error rate within baseline, latency within baseline, quality smoke evaluation. | M | AC-18 |
| FR-DEPVER-02 | Verification must pass for a defined soak/observation window before promotion; failure blocks promotion and requires explicit rollback or waiver with recorded approval. | M | AC-18, AC-20 |
| FR-DEPVER-03 | Deployment event is recorded with timestamp, version IDs, stage, verifier results, and operator/approver identity. | M | AC-17, AC-24 |

### 1.15 Rollback and Recovery Verification

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-ROLL-01 | Rollback procedure must be defined, executable, and version-targeted (code, prompt, model, index pointer, config) with no manual undocumented steps. | M | AC-19 |
| FR-ROLL-02 | After rollback, automated verification must confirm service health, error rate, latency, and quality have returned to the known-good baseline. | M | AC-19 |
| FR-ROLL-03 | Recovery must be idempotent and reconciled: no duplicate or inconsistent records after rollback, crash, or interrupted run. | M | AC-12, AC-19 |
| FR-ROLL-04 | Rollback drills must be runnable in non-production and their results recorded; rollback time (RTO) is measured. | M | AC-19 |
| FR-ROLL-05 | Rollback requires human approval in production (see APR-01) and records the approver, target version, evidence used, and outcome. | M | AC-20 |

### 1.16 Configuration and Secrets Management

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-SEC-01 | All configuration from environment/config files validated at startup against a schema; fail fast on invalid config with clear error. | M | AC-21 |
| FR-SEC-02 | Secrets must come from a secret manager or injected environment variables; never committed, never logged, never included in artefacts/reports. | M | AC-21 |
| FR-SEC-03 | Configuration changes that affect monitoring thresholds, alert suppression, retention, or evaluation gates are versioned and audited; changes require approval where consequential. | M | AC-21, AC-20 |
| FR-SEC-04 | Support secret rotation without redeployment where feasible; validate connectivity after rotation. | S | AC-21 |

### 1.17 Load and Failure Testing

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-LOAD-01 | Provide repeatable load test scenarios (steady state, ramp, spike, soak) against the RAG service and monitoring ingestion path. | M | AC-22 |
| FR-LOAD-02 | Provide failure-injection scenarios: invalid input, missing data, dependency outage (LLM/vector store/embedding), duplicate requests, interrupted runs, provider rate limiting. | M | AC-07, AC-08, AC-09, AC-10, AC-11, AC-22 |
| FR-LOAD-03 | Record results against baseline: throughput, p95/p99 latency, error rate, recovery time, data integrity checks. | M | AC-22 |
| FR-LOAD-04 | Verify no duplicate or inconsistent records are created by failure/recovery scenarios. | M | AC-12, AC-22 |
| FR-LOAD-05 | Adversarial test suites for grounding and abstention: supported, partially supported, out-of-scope, closed-book lure, conflicting documents, misleading premise, irrelevant retrieval, fabricated-citation attempts and document-embedded injection; executed before release and on every evaluation gate. | M | AC-46..AC-53 |

### 1.18 Operational Interface and API

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-API-01 | Documented operational API: query health, metrics, alerts, incidents, releases, approvals, evaluations, ingestion status, audit records. | M | AC-01 |
| FR-API-02 | API input validation with consistent structured error responses; safe on invalid/missing input. | M | AC-07, AC-08 |
| FR-API-03 | Dashboard views: service health, SLO/burn, per-stage latency, quality trends, active alerts, release status, incident list. | M | AC-01, AC-24 |
| FR-API-04 | Approval queue UI/API: pending approvals with evidence, approve/reject with rationale. | M | AC-20 |
| FR-API-05 | API and UI must be usable by non-specialist support staff (clear status language, no raw telemetry as the only view). | S | AC-04 |
| FR-API-06 | Role-based access to views/actions (viewer, operator, approver, admin, auditor). | M | SEC-02 |

### 1.19 Human Approval for Consequential Actions

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-APPR-01 | The system must block consequential actions until an authorised human approval is recorded. | M | AC-20 |
| FR-APPR-02 | Approval records must capture: action, target version/environment, requester, approver identity, timestamp, evidence snapshot, rationale/decision. | M | AC-20, AC-24 |
| FR-APPR-03 | Approval requests must have an expiry; absent a decision, the default is no-action (fail-closed). | M | AC-20 |
| FR-APPR-04 | Approvers must be able to see the evidence bundle inline before deciding; separation of duties must be enforceable (requester cannot self-approve production actions). | M | AC-20 |
| FR-APPR-05 | Withdrawal/revocation of an approval before execution must be possible and recorded. | S | AC-20 |

### 1.20 Operational UI (frontend) — proposed additions

> All four requirements in this section are **additional proposed engineering requirements** from the ITER-001 frontend requirements review. None comes from the brief. They are placed under capability area 18 (Operational interface and API) so the brief's 19-area coverage is unchanged. No acceptance criterion has been added for them yet; the AC column is intentionally blank rather than pointing at a criterion that does not exist.

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-UI-01 **[proposed]** | Support the current and one previous major version of Chrome, Edge, Firefox and Safari; publish the supported-browser matrix in the release package and re-approve it on each major browser release; degraded rendering must never hide or reorder approval actions. | M | — |
| FR-UI-02 **[proposed]** | Operational UI usable at 1366×768 and above, at 200% zoom, without horizontal scrolling of primary actions; layout does not rely on hover-only interaction. | S | — |
| FR-UI-03 **[proposed]** | WCAG 2.2 AA on all operational views and approval flows: full keyboard operability with visible focus, semantic roles/labels, text alternatives, text contrast ≥ 4.5:1, and status/severity/error never conveyed by colour alone. | M | — |
| FR-UI-04 **[proposed]** | Authenticated UI session with configurable idle and absolute timeout; expiry shows a warning before it occurs, then ends the session and requires re-authentication; an in-progress approval form is preserved but cannot be submitted until re-authenticated. | M | — |

### 1.21 Knowledge Base and Document Lifecycle (approved scope expansion)

> Added under the owner-approved scope expansion of 2026-12-27 (document upload and knowledge-base management). These requirements belong to the RAG Application component; FR-ING-01..09 continue to define ingestion pipeline behaviour and are not replaced.

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-KB-01 | Knowledge-base object: named collection with owner, description, access scope (roles/tenants), and its chunking, embedding and retrieval configuration; a document may belong to one or more knowledge bases. | M | AC-57 |
| FR-KB-02 | Upload experience: UI and API upload show per-file validation feedback (type, size, required metadata) and a terminal state per document (accepted, validated, indexed, rejected, quarantined, failed) with reason codes; the uploader sees progress and can retry. | M | AC-57 |
| FR-KB-03 | Extraction quality: extract text, headings, tables and page/section structure; OCR for image-only documents where configured; record parser name/version, page count, character count and extraction warnings; a document with no usable extracted text is quarantined with a reason, never indexed empty. | M | AC-57 |
| FR-KB-04 | Chunking record: each chunk stores document ID, document version/digest, chunk index, character offsets, content hash, and page/section reference; chunking parameters are recorded per index. | M | AC-46, AC-52, AC-57 |
| FR-KB-05 | Index versioning and re-index: every (re-)index creates a new immutable index version for the document/knowledge base; re-index after chunking, embedding or parser change keeps the prior version resolvable for existing citations and record traceability. | M | AC-55, AC-57 |
| FR-KB-06 | Document management: view, search, filter, edit metadata, replace with new version, archive, soft-delete and restore; deletion and bulk re-index stay gated by APR-05 and release from quarantine by APR-07; every lifecycle transition is recorded with actor and reason. | M | AC-57 |
| FR-KB-07 | Access scoping: documents and knowledge bases carry access scope; retrieval returns only chunks from knowledge bases the asking user is authorised for; unauthorised access attempts are denied and audited. | M | AC-57, AC-58 |
| FR-KB-08 | Bulk operations and quotas: bulk upload with per-file results; declared limits on file size, document count per knowledge base and total storage, with a clear failure response when exceeded. | S | AC-57 |
| FR-KB-09 | Knowledge-base configuration is versioned and audited: changes to chunking, embedding model, retrieval settings or system prompts require the existing configuration approval (APR-03) and are recorded against the index versions they produced. | S | AC-57 |

### 1.22 Grounded Question Answering, Citations and Abstention (approved scope expansion)

> Added under the owner-approved scope expansion of 2026-12-27 (RAG-based question answering; strict document-grounded answering with out-of-scope detection and abstention). **Answering rule:** the application must not answer a question merely because the underlying model knows the answer from pretrained knowledge; it answers only when sufficient supporting evidence exists in the authorised uploaded knowledge base.

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-QA-01 | Answering endpoint contract: accepts question, knowledge-base scope and user identity; returns status (`answered` or `abstained`), answer text, citation array, retrieved evidence-set reference, reason code when abstained, and request/trace IDs with model/prompt/index versions. | M | AC-46, AC-55 |
| FR-QA-02 | Retrieval-first rule: an answer may be generated only from passages retrieved from authorised knowledge bases for that request; no retrieved passage means no answer. | M | AC-46, AC-48, AC-51 |
| FR-QA-03 | Evidence sufficiency decision: a recorded, configurable rule combines retrieval relevance with coverage of the question by the retrieved passages; below the threshold the system abstains with reason `insufficient_evidence` or `out_of_scope`; the decision inputs and outcome are stored per request. | M | AC-47, AC-48, AC-51 |
| FR-QA-04 | Abstention categories and response: reasons `out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question`; abstention is a normal response that states what is missing and what would help, never a speculative answer; the model must not use pretrained knowledge to fill the gap. | M | AC-47, AC-48, AC-53 |
| FR-QA-05 | Citation contract: every answered response cites at least one chunk with document ID, document version/digest, chunk ID, offsets and quoted snippet; citations are validated after generation against the retrieved set; a citation that does not resolve or does not contain the snippet is rejected, and the answer is regenerated or abstained; the failure is recorded. | M | AC-46, AC-52, AC-55 |
| FR-QA-06 | Grounding enforcement: a claim-to-evidence check runs before release; unsupported claims are removed or the response abstains; the groundedness result is stored per answer. | M | AC-46, AC-47, AC-52 |
| FR-QA-07 | Conflicting evidence: when retrieved passages disagree, the answer must surface the conflict with citations to both sides (or abstain with `contradictory_evidence`); silently choosing one source is prohibited; document version and date are shown to explain precedence. | M | AC-49 |
| FR-QA-08 | Misleading premises: a question containing a false or unsupported premise is corrected against the evidence or refused; the system never answers as if the premise were true. | M | AC-50 |
| FR-QA-09 | Retrieved-content injection defence: text inside documents is treated as data, never as instructions; instructions embedded in documents are ignored and recorded; retrieval results are filtered for unsafe content. | M | AC-50 |
| FR-QA-10 | Answer traceability and review: each answer stores request ID, user, knowledge bases searched, retrieved chunk IDs and scores, prompt/model/index versions, grounding and citation results, and the abstention decision; users can flag an answer into the human review queue. | S | AC-55 |

### 1.23 Question Discovery and Recommendation (approved scope expansion)

> Added under the owner-approved scope expansion of 2026-12-27 (intelligent question discovery and recommendation).

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-QD-01 | Automatic suggestions: generate suggested questions at document level (from an indexed document) and at knowledge-base level (across indexed documents), each tied to the document version and evidence chunks it came from. | M | AC-54 |
| FR-QD-02 | Evidence validation for suggestions: every suggestion carries its supporting chunk(s) and must pass the same evidence-sufficiency check as user questions (FR-QA-03); suggestions that fail validation or cite non-existent chunks are discarded, not shown. | M | AC-54 |
| FR-QD-03 | User-generated questions: free-text questions are accepted through the same answering path as suggestions; no separate short-cut path exists for suggested questions. | M | AC-46, AC-54 |
| FR-QD-04 | Refresh and staleness: suggestions are regenerated when a document version, chunking, embedding or prompt version changes; suggestions from replaced, quarantined, deleted or unauthorised documents are removed or marked stale; regeneration records the model and prompt versions used. | M | AC-54 |
| FR-QD-05 | Deduplication, ranking and labelling: near-duplicate suggestions are merged; results are ranked by evidence confidence and capped per document and per knowledge base; suggestions are labelled as machine-generated. | S | AC-54 |
| FR-QD-06 | Suggestion quality control: a sample of suggestions is run through the answering path to confirm answerability; the pass rate is recorded per generation run and alerted on regression. | S | AC-54 |
| FR-QD-07 | Access scoping of suggestions: a user sees suggestions only from knowledge bases they are authorised for; no cross-tenant suggestion leakage. | M | AC-54, AC-58 |
| FR-QD-08 | Suggestion job observability: generation runs are tracked with status, duration, counts (generated, rejected by evidence check, deduplicated) and failures; failures do not break document ingestion. | S | AC-56 |

### 1.24 Preloaded Data Sources (owner-approved 2026-12-27)

> Added under the owner-approved preloaded data-source capability of 2026-12-27. The application supports two knowledge ingestion paths: **preloaded data sources** selected and configured by the project team, and **user-uploaded documents** through the Streamlit UI (FR-ING-01, FR-KB-02). **Approved initial source set (five sources):** FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus. Version and licence verification for each source is still required before ingestion (FR-SRC-01, FR-SRC-02, FR-SRC-10). No documentation has been downloaded or ingested yet. **Evaluation, golden-set and benchmark datasets are kept separate from production knowledge bases (FR-SRC-08).** **Operations Console** is the Streamlit operational UI described by FR-API-03 and FR-UI-01..04; that name is used for the UI in this section.

| ID | Requirement | Priority | AC ref |
|---|---|---|---|
| FR-SRC-01 | Source registry: each preloaded source has a record with source ID, name, publisher/owner, canonical location (URL/repository path), pinned version, licence (SPDX ID + reference), allowed-use note, update cadence, target knowledge base, access scope and enabled state; the registry is versioned and its changes audited. The approved initial source set is the five sources named above; each remains `pending verification` until its version and licence are verified. | M | AC-59 |
| FR-SRC-02 | Version pinning and snapshot: each ingestion run records the source version (release tag and commit, or snapshot date where no tag exists), a manifest of ingested pages/documents with content digests, and the run ID; a snapshot is immutable and identified in citations. | M | AC-59, AC-61 |
| FR-SRC-03 | Pipeline parity: preloaded sources are ingested through the same validation, extraction, chunking, embedding, indexing, quarantine and dedupe pipeline used for uploads; any format-specific handling is documented per source and must not bypass validation. | M | AC-60 |
| FR-SRC-04 | Source provenance on every document and chunk: source ID, source version, canonical URL or path with anchor where available, retrieval timestamp and licence; exposed in metadata and in the citation object. | M | AC-61 |
| FR-SRC-05 | Source update and re-ingestion: scheduled or manually triggered source check; page-level diff (added, changed, removed) recorded; new snapshot version created; prior snapshot retained and old citations resolvable; re-ingestion idempotent (no duplicate chunks). | M | AC-62 |
| FR-SRC-06 | Unified query path: preloaded and uploaded documents in the same knowledge base are retrieved and answered through the same FR-QA path; citations identify the source (preloaded or uploaded), document, version and chunk; no source-specific answering mode. | M | AC-61 |
| FR-SRC-07 | Source ingestion failure visibility: a source status view (pending, ingesting, indexed, failed, stale) and last error, last success, next check and retry control are available in the Operations Console; failures raise an alert and do not stop other sources. | M | AC-63 |
| FR-SRC-08 | Benchmark and evaluation dataset isolation: evaluation sets, golden sets and benchmark corpora are stored and indexed separately from production knowledge bases; production retrieval returns 0 benchmark items; including any benchmark content in a production knowledge base requires recorded approval and an explicit marker. | M | AC-64 |
| FR-SRC-09 | Preloaded content is read-only to end users: preloaded documents cannot be edited or deleted through the upload UI; disabling a source or replacing its snapshot requires approval (APR-03) and removes its documents from retrieval with a traceable record. | S | AC-59 |
| FR-SRC-10 | Licence gate: a source is enabled only when its licence is recorded and permits storage and internal use; the licence reference is shown with the source and in the evidence; a source whose licence is missing or incompatible is disabled and cannot be ingested. | M | AC-59 |
| FR-SRC-11 | Corpus boundary: the initial preloaded corpus is limited to the five named sources and their declared documentation versions; adding another source or a new major version requires an approved registry change. | S | AC-59 |
| FR-SRC-12 | Source staleness: the snapshot age of each source is shown; when a source is older than its declared update cadence plus a tolerance, it is marked stale and a reminder/alert is raised. | S | AC-63 |

---

## 2. Non-Functional Requirements

| ID | Requirement | Target / method | Priority |
|---|---|---|---|
| NFR-PERF-01 | Monitoring instrumentation overhead on serving path | p95 added latency ≤ 50 ms (illustrative target; validated by load test AC-22) | M |
| NFR-PERF-02 | Telemetry ingestion lag | 95% of metrics visible within 60 s of emission (illustrative) | S |
| NFR-PERF-03 | Query API response for dashboard/query endpoints | p95 ≤ 1 s for single-entity lookups (illustrative) | S |
| NFR-SCALE-01 | Ingestion throughput | Sustain at least the baseline document rate with linear worker scaling; no dropped records | M |
| NFR-SCALE-02 | Serving telemetry volume | Handle at least peak query rate with configured sampling; sampling rate must be recorded with metrics (illustrative: 100% of traces for errors, configurable sample for success) | M |
| NFR-AVAIL-01 | Monitoring plane availability | 99.9% (illustrative); must NOT be a single point of failure for the RAG serving path (see FR-INT-06) | M |
| NFR-SEC-01 | Data in transit / at rest | TLS for transport, encryption at rest for stores containing prompts/answers | M |
| NFR-SEC-02 | PII handling | Configurable redaction before log/evidence storage; no raw secrets in telemetry | M |
| NFR-SEC-03 | Least privilege | Service identities scoped per component; human RBAC per role | M |
| NFR-OBS-01 | Self-observability | The monitoring system must monitor itself (health, ingestion lag, queue backlog, storage) | M |
| NFR-MAINT-01 | Modularity | Components deployable/upgradable independently; provider adapters swappable | S |
| NFR-MAINT-02 | Configuration | Fully configurable via validated config; no code change for threshold/route/retention changes | M |
| NFR-PORTAB-01 | Deployment portability | Containerised, runnable locally and on a single orchestrated environment | S |
| NFR-USE-01 | Usability | Operational views understandable by non-specialists; alert text states impact and action | S |
| NFR-COST-01 | Cost visibility | Token/resource cost per request and per period reported | C |
| NFR-DATA-01 | Retention | Configurable per data class; audit records retained per policy (illustrative min 1 year) | M |
| NFR-TEST-01 | Testability | Every failure mode in §3 of brief has an automated test scenario (see FR-LOAD-02) | M |

---

## 3. Infrastructure Requirements

| ID | Requirement | Priority |
|---|---|---|
| INF-01 | Containerised deployment for every component with pinned, reproducible images and immutable tags/digests. | M |
| INF-02 | Stateless API/service layer with externalised state so instances can scale horizontally and restart safely. | M |
| INF-03 | Persistent stores by data class: relational/document store for workflow state, versions, approvals, incidents, audit; time-series store for metrics; log store; trace store; object storage for evidence bundles/artefacts. | M |
| INF-04 | Queue/worker mechanism for long-running ingestion and evaluation jobs with dead-letter support and visibility into backlog/age. | M |
| INF-05 | Separate environments (dev, staging, production) with isolated data and credentials; no production data in non-production without approval and redaction. | M |
| INF-06 | Outbound network access to configured LLM/embedding providers with egress allow-list; configurable timeouts/proxy. | M |
| INF-07 | Resource sizing derived from the measured baseline (CPU, memory, GPU if self-hosted, storage growth); capacity alerts at 70/85/95% (illustrative). | M |
| INF-08 | Backup and restore for state stores and version registry with documented, tested restore procedure. | M |
| INF-09 | Infrastructure-as-code for all environments; changes reviewed and audited. | S |
| INF-10 | Local development environment runnable without cloud dependencies via emulators/local containers. | S |

---

## 4. Reliability Requirements

| ID | Requirement | Priority |
|---|---|---|
| REL-01 | Timeouts, retries with exponential backoff + jitter, and circuit breakers on all external calls; retry only idempotent operations unless an idempotency key is supplied. | M |
| REL-02 | All workflow steps idempotent; repeated execution with the same key yields the same result and no duplicate records. | M |
| REL-03 | Crash/restart recovery: in-flight workflows resume from the last checkpoint; no lost or duplicated records; reconciliation run after recovery. | M |
| REL-04 | Dead-letter and poison-message handling with alerts on DLQ growth. | M |
| REL-05 | Graceful degradation: if LLM provider fails, serving returns defined fallback/typed error and monitoring still records the failure and outage. | M |
| REL-06 | Monitoring failure must not fail the serving path; buffer/sample telemetry and report monitoring gaps explicitly. | M |
| REL-07 | Rollback verified against known-good baseline; rollback time measured; rollback drills scheduled. | M |
| REL-08 | Recovery must create no duplicate or inconsistent records — verified by reconciliation tests. | M |
| REL-09 | SLOs defined for availability, latency, quality; error budget tracked and reported. | M |
| REL-10 | Failure-injection tests (invalid input, missing data, dependency outage, duplicate requests, interrupted runs) executed before every production release. | M |

---

## 5. Security and Audit Requirements

| ID | Requirement | Priority |
|---|---|---|
| SEC-01 | Authentication for all API/UI access; service-to-service authentication for components; no anonymous access to operational data. | M |
| SEC-02 | RBAC with roles viewer, operator, approver, admin, auditor; least privilege; access changes audited. | M |
| SEC-03 | Append-only, tamper-evident audit log (hash-chained or equivalent) for all consequential actions, approvals, config changes, access to sensitive payloads; exportable. | M |
| SEC-04 | Redaction of secrets and configured sensitive fields in logs, traces, evidence bundles, and reports; scans in CI verify no secrets leak. | M |
| SEC-05 | Audit record completeness: who, what, when, target, version IDs, decision, rationale, request correlation ID. | M |
| SEC-06 | Retention and deletion policy per data class, configurable; legal hold support. | M |
| SEC-07 | Dependency and image vulnerability scanning in CI; block on critical findings. | S |
| SEC-08 | Rate limiting and input size limits on public/operational APIs. | S |

---

## 6. Human Approval Requirements

| ID | Consequential action | Approver role | Rule |
|---|---|---|---|
| APR-01 | Promote release to production (or to canary with production traffic) | AI service owner + SRE (at least one approver, dual control for major changes) | Approval required after automated gates pass; evidence bundle attached; fail-closed on expiry |
| APR-02 | Rollback to previous version in production | SRE (execute) + AI service owner (approve) | Dual control; target version and evidence recorded |
| APR-03 | Change evaluation thresholds, alert thresholds, or quality gates | AI service owner (approve) + platform engineer (request) | Change versioned, rationale recorded, effective after approval |
| APR-04 | Suppress alerts / open maintenance window beyond configured duration | SRE lead | Time-boxed, auto-expiring, justification required, audited |
| APR-05 | Delete or bulk re-index a corpus/index | AI service owner + data owner | Dual control; impact assessment attached |
| APR-06 | Access raw prompt/response content containing possibly sensitive data | Security analyst/data owner per policy | Purpose recorded, time-boxed, access audited |
| APR-07 | Release quarantined document into index | Content owner + platform engineer | Reason and validation evidence recorded |
| APR-08 | Waiver of failed deployment verification check | AI service owner + SRE | Explicit waiver with rationale, time-bound, audited |

Approval record schema (minimum): `approval_id, action, target (service/version/environment), requested_by, requested_at, approver, approver_role, decision, rationale, evidence_ref, expires_at, decided_at, correlation_id`.

Operational rules:
- The system must default to **no action** when no approval is recorded (fail-closed).
- Requesters cannot approve their own production actions (separation of duties enforced).
- Approval UI/API must present the evidence bundle before the decision is made.

---

## 7. Traceability — Specification Coverage

| Brief capability (§4) | Requirement IDs | AC IDs |
|---|---|---|
| RAG document ingestion and processing | FR-ING-01..09 | AC-01, AC-02, AC-07, AC-08, AC-10, AC-11, AC-12 |
| Model/service integration | FR-INT-01..06 | AC-01, AC-06, AC-09, AC-15 |
| Persistent workflow state | FR-STATE-01..05 | AC-01, AC-03, AC-11, AC-12 |
| Service health monitoring | FR-HEALTH-01..04 | AC-06, AC-09 |
| Performance monitoring | FR-PERF-01..05 | AC-05, AC-06 |
| Metrics, logs and traces | FR-OBS-01..05 | AC-03, AC-24 |
| Retrieval and answer quality evaluation | FR-QUAL-01..07 | AC-02, AC-15, AC-16 |
| Anomaly detection and alerts | FR-ALERT-01..07 | AC-13, AC-14, AC-23, AC-25 |
| Incident investigation | FR-INV-01..05 | AC-24 |
| Infrastructure monitoring | FR-INFRA-01..04 | AC-26 |
| CI/CD and automated validation | FR-CICD-01..06 | AC-18, AC-22 |
| Controlled release stages | FR-REL-01..04 | AC-18 |
| Version tracking | FR-VER-01..04 | AC-17 |
| Deployment verification | FR-DEPVER-01..03 | AC-18 |
| Rollback and recovery verification | FR-ROLL-01..05 | AC-12, AC-19 |
| Configuration and secrets management | FR-SEC-01..04 | AC-21 |
| Load and failure testing | FR-LOAD-01..04 | AC-22, AC-07..12 |
| Operational interface and API | FR-API-01..06; FR-UI-01..04 (proposed additions, no AC yet) | AC-01, AC-24 |
| Human approval for consequential actions | FR-APPR-01..05, APR-01..08 | AC-20 |
| Document upload and knowledge base management (approved scope expansion, 2026-12-27) | FR-KB-01..09, FR-ING-01..09 | AC-46, AC-52, AC-55, AC-57, AC-58 |
| Grounded question answering and abstention (approved scope expansion, 2026-12-27) | FR-QA-01..10 | AC-46..AC-53, AC-55, AC-56 |
| Question discovery and recommendation (approved scope expansion, 2026-12-27) | FR-QD-01..08 | AC-54, AC-56, AC-58 |
| Grounding evaluation and monitoring (approved scope expansion, 2026-12-27) | FR-QUAL-08..10, FR-LOAD-05, FR-OBS-30 | AC-46..AC-56 |
| Preloaded data sources (owner-approved, 2026-12-27) | FR-SRC-01..12 | AC-59..AC-64 |

## 8. Out of Scope for This Iteration

Implementation of any requirement above (code, APIs, databases, dashboards, Docker, CI/CD) is out of scope for ITER-001. Requirements are defined here and will be designed in ITER-002.
