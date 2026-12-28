# Business Problem Analysis — RAG Pipeline Performance Monitoring System

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Category | MLOps & AI Infrastructure Engineering |
| Iteration | ITER-001 — Project Initialization and Business Problem Analysis |
| Document status | Draft for review |
| Last updated | 2026-12-27 |
| Related documents | `business_requirements.md`, `acceptance_criteria.md`, `example_operational_scenarios.md`, `iteration_tracker.md` |

> All numeric values in this document are illustrative examples, not measurements of any live system.

---

## 1. Executive Summary

Retrieval-Augmented Generation (RAG) services have become production dependencies: they answer customer, operational, and compliance questions using enterprise documents combined with large language model (LLM) inference. Unlike a conventional API, a RAG service is a chain of interdependent stages — ingestion, parsing, chunking, embedding, indexing, retrieval, reranking, prompt assembly, LLM inference, and post-processing — each of which can degrade independently without the service returning a hard error.

The result is a monitoring blind spot. An answer can be returned in 1 second with HTTP 200 and still be wrong because retrieval stopped returning the right passages after an index rebuild. Conversely, latency can double after a routine model upgrade with no error in logs. Operations, SRE, security, and service-owner teams currently learn about these problems from users, not from telemetry.

This document defines the business problem, the stakeholders affected, the operational challenges of today, the proposed solution, and the business workflows the complete system must support. It is the basis for the functional and non-functional requirements in `business_requirements.md` and the measurable acceptance criteria in `acceptance_criteria.md`.

---

## 2. Business Context

Organisations operate one or more RAG services that combine:
- A document corpus maintained by business teams (policies, manuals, tickets, reports).
- A vector index and retrieval layer.
- One or more LLM providers or self-hosted model endpoints.
- A serving API consumed by internal tools, support agents, and customer-facing assistants.

The RAG service is owned by an AI service owner, operated by platform/SRE teams, used daily by support and operations staff, monitored for security concerns by security analysts, and depended on by service managers who report on service performance.

A dedicated **RAG Pipeline Performance Monitoring System** is required to observe the end-to-end pipeline, measure both performance and quality, detect anomalies, support investigations, and govern changes with evidence, approvals, and safe rollback.

---

## 3. Business Problem Statement

> The organisation cannot reliably answer, with evidence, whether its RAG services are healthy, whether answers are still correct, whether a recent change caused a regression, or what happened during an incident. Performance, quality, dependency, and change events are observed in disconnected tools or not at all, incident evidence is assembled manually, and deployments and rollbacks are executed without verified release gates or complete audit records.

This problem has **ten concrete manifestations**, analysed in Section 6.

The business needs the system to answer seven questions at any time:

| # | Question | Primary consumer |
|---|---|---|
| Q1 | Is the RAG service available and responding within its latency objective right now? | IT operations, SRE, service managers |
| Q2 | Are retrieval and answers still accurate compared with the approved baseline? | AI service owners, service managers |
| Q3 | Which stage of the pipeline (ingest, embed, retrieve, rerank, generate) is the bottleneck or failure point? | AI platform engineers, SRE |
| Q4 | Did a model, prompt, index, or configuration change cause this regression? | AI platform engineers, AI service owners |
| Q5 | What is the full evidence trail for this incident, and who approved what? | Security analysts, auditors, service managers |
| Q6 | Is it safe to promote this release, and can we roll back and prove recovery if it fails? | AI service owners, SRE, approvers |
| Q7 | What was the business impact in volume, time, and affected users? | Service managers, IT operations |

---

## 4. Stakeholders

### 4.1 Primary stakeholders

| Stakeholder | Role in the system | What they need | Decisions they make | Current pain |
|---|---|---|---|---|
| IT operations teams | First-line monitoring and triage | Real-time health, actionable alerts with context, runbook links, clear escalation ownership | Acknowledge, triage, escalate, open incident | Alerts lack stage-level detail; no distinction between "slow" and "wrong" |
| Service managers | Accountability for service performance and user impact | SLA/OLAs, trend reports, incident summaries, impact quantification, release history | Accept risk, prioritise remediation, report to business | Cannot state service health or business impact with evidence |
| Security analysts | Assurance over data handling, access, and misuse | Access audit trail, prompt/response traceability, PII handling evidence, anomaly signals for unusual access or data flows | Investigate, restrict access, open security incident | No tamper-evident record of who accessed what data or changed what configuration |
| Technical support staff | Daily users and front-line reporters | Fast explanation of failures, safe workarounds, ability to flag bad answers for review | Report issues, use fallback process | Learn about bad answers from customers; reporting is ad hoc |
| AI platform engineers | Build and operate the RAG pipeline and its changes | Stage-level metrics, traces, retrieval/answer evaluation results, version lineage | Fix pipeline, tune config, propose releases | Root cause requires manual log archaeology across services |
| SRE / LLMOps teams | Reliability, SLOs, automation, incident management | SLOs/error budgets, anomaly detection, automated verification gates, runbooks, rollback proof | Declare incidents, approve or block releases, trigger rollback | Manual checks before/after deploy; rollback unverified; noisy or missing alerts |
| AI service owners | Own the service outcome and release decisions | Quality scorecards, regression evidence, approval workflow, release and rollback history | Approve release, approve rollback, approve threshold changes | No defensible quality gate before release |

### 4.2 Secondary stakeholders

| Stakeholder | Interest |
|---|---|
| Internal audit / compliance | Complete, retained, tamper-evident records of critical operations and approvals |
| Data governance / privacy office | Evidence that sensitive content is handled, redacted, and retained per policy |
| Finance / capacity owners | Cost and resource utilisation visibility (tokens, GPU/CPU, storage growth) |
| End users / customers | Correct, timely answers; predictable service |
| Engineering leadership | Delivery velocity with controlled risk; fewer change-induced incidents |

---

## 5. Business Impact

Illustrative impact if the problem is not addressed (values are examples for scoping, not measured baselines):

| Impact area | Effect without monitoring | Illustrative scale |
|---|---|---|
| Service availability | Outages and degradations detected by users, extending mean time to detect | Detection delayed by hours instead of minutes |
| Answer quality | Silent retrieval/answer regressions erode trust and cause wrong business decisions | A single index rebuild can reduce retrieval recall for days before anyone notices |
| Incident response cost | Engineers spend hours reconstructing timelines from scattered logs | 3–6 engineer-hours per significant incident |
| Change risk | Deployments proceed without quality or performance gates; rollbacks are improvised | Higher change failure rate, longer restore time |
| Compliance & audit | No defendable record of access, changes, approvals, or data handling | Audit findings; manual evidence collection per request |
| Operational cost | Excess capacity to absorb unknown degradation; repeated re-processing after failed jobs | Wasted tokens, duplicate ingest work |
| Team productivity | Manual status reporting, manual verification, repeated triage | Routine reporting and checks per release |

### 5.1 Value of the proposed system

1. **Earlier detection** — anomalies in latency, error rate, and quality are detected from measured signals rather than user complaints.
2. **Faster, evidence-based diagnosis** — each alert carries stage-level metrics, correlated logs and traces, and affected request samples.
3. **Safer change** — releases pass automated performance, quality, and failure tests plus explicit human approval before promotion; rollback is rehearsed and verified.
4. **Accountability** — every consequential action, approval, and configuration change is recorded and traceable.
5. **Measurable improvement** — a ≥25% reduction in manual effort or turnaround time for the selected operational workflow (see AC-04), against a baseline captured before release.

---

## 6. Current Operational Challenges (Ten Business Problems)

For each problem: how it shows up today, why current tooling fails, and what the system must provide.

### BP-01 RAG service latency degradation
- **Symptom:** p95 response time rises after a model change, traffic growth, index growth, or provider-side slowdown; users report slowness without errors.
- **Why current tooling fails:** total request latency hides which stage degraded (retrieval vs rerank vs generation vs embedding). No stage-level baselines, no trend vs release correlation.
- **Required capability:** per-stage latency and throughput metrics, baseline comparison, anomaly detection on p95/p99, correlation with deployments. → FR-PERF, FR-OBS, FR-ALERT, FR-VER.

### BP-02 API and model failures
- **Symptom:** HTTP 5xx, rate limits (429), timeouts, provider errors, malformed responses, vector store unavailability.
- **Why current tooling fails:** errors are logged per service; no end-to-end request outcome view; no retry/fallback visibility; alerting is fragmented.
- **Required capability:** dependency-aware health checks, structured error taxonomy, success/failure/retry rates by stage and dependency, circuit breaker state, alerting. → FR-INT, FR-HEALTH, FR-PERF, FR-ALERT.

### BP-03 Infrastructure resource pressure
- **Symptom:** GPU/CPU saturation, memory growth, queue backlog, vector store connection exhaustion, storage filling from indices and logs.
- **Why current tooling fails:** infrastructure dashboards are not correlated with RAG service behaviour or with incident timelines.
- **Required capability:** infrastructure telemetry (CPU, memory, GPU, disk, network, queue depth, connection pools), saturation alerts, correlation with request-level metrics. → FR-INFRA, FR-ALERT.

### BP-04 Retrieval and answer quality degradation
- **Symptom:** relevant documents are no longer retrieved (low recall/precision), answers become ungrounded or stale, citations are missing, hallucinated content increases.
- **Why current tooling fails:** conventional APM has no concept of retrieval relevance or answer faithfulness. Failures are silent — HTTP 200 with a wrong answer.
- **Required capability:** offline and online quality evaluation (context recall/precision, faithfulness, answer relevance, groundedness), golden question sets, scheduled evaluation runs, regression comparison per release, invalid-output detection. → FR-QUAL, FR-ALERT, FR-VER.

### BP-05 Model/application version regressions
- **Symptom:** performance or quality drops after a model, prompt, chunking, embedding, reranker, index, or configuration change; difficult to attribute.
- **Why current tooling fails:** no unified version registry tying artefacts to observed metrics; release identity not attached to telemetry.
- **Required capability:** version tracking of all artefacts with immutable identifiers, metric annotations on deployment events, evaluation comparison between versions, regression gate. → FR-VER, FR-QUAL, FR-CICD.

### BP-06 Incomplete or invalid inputs
- **Symptom:** empty files, unsupported formats, corrupted PDFs, oversized documents, empty queries, prompt-injection attempts, missing metadata, duplicate submissions.
- **Why current tooling fails:** failures occur deep in workers, partially processed documents enter the index, or bad requests reach the LLM and incur cost.
- **Required capability:** input validation with structured error reasons, quarantine of invalid inputs, duplicate detection and idempotency, dead-letter handling, structured error reporting in API. → FR-ING, FR-INT, FR-STATE.

### BP-07 Insufficient incident investigation evidence
- **Symptom:** during and after incidents, staff cannot reconstruct the request path, the documents used, the model version, or the timeline; evidence is assembled by hand from multiple systems.
- **Why current tooling fails:** logs are unstructured, traces are not linked to evaluation results or releases, no evidence bundle or retention policy.
- **Required capability:** end-to-end trace correlation (request → retrieval → prompt → model → answer), structured event log, immutable evidence bundle per incident, timeline assembly, searchable by request/tenant/version. → FR-OBS, FR-INV, FR-AUDIT.

### BP-08 Manual and inconsistent deployment processes
- **Symptom:** deployments performed by hand or ad hoc scripts; pre-release checks skipped under time pressure; inconsistent environments.
- **Why current tooling fails:** no automated validation stage, no standard release procedure, no environment parity checks.
- **Required capability:** CI/CD pipeline with automated validation gates (schema, unit, integration, load, quality, failure tests), controlled release stages (dev → staging → canary → production), release checklist captured as code, approval gates. → FR-CICD, FR-REL, FR-APPR.

### BP-09 Unreliable recovery and rollback
- **Symptom:** rollbacks are attempted without verification of the restored state; recovery after a crash duplicates or loses records; the previous version may not be restorable from backup.
- **Why current tooling fails:** state is kept in memory or fragile queues; rollback steps are not rehearsed or verified; no reconciliation.
- **Required capability:** persistent workflow state with checkpoints, idempotent steps, resumable runs, documented and automated rollback, post-rollback verification and reconciliation, rollback drills. → FR-STATE, FR-ROLL, FR-DEPVER.

### BP-10 Missing traceability and audit records
- **Symptom:** cannot prove who changed what configuration, who approved a release, what data was accessed, or what the system did at a given time.
- **Why current tooling fails:** audit is spread across CI logs, chat approvals, and terminal history; no canonical append-only record.
- **Required capability:** append-only audit log for all consequential actions and approvals, identity attribution, artefact digests, retention, export for auditors. → FR-AUDIT, FR-APPR, FR-SEC.

### BP-11 No trusted way to ask the document corpus
- **Symptom:** users cannot ask the knowledge base a question and get an answer they can verify; answers arrive from general assistants with no link to the organisation's own documents.
- **Why current tooling fails:** chat assistants answer from pretrained knowledge; there is no retrieval against uploaded documents, no citation to document version or chunk, and no record of what evidence was used.
- **Required capability:** RAG-based question answering over uploaded, authorised documents with mandatory citations to document, version and chunk. → FR-QA, FR-KB, FR-QUAL.

### BP-12 Users cannot discover what the knowledge base can answer
- **Symptom:** users do not know which questions the corpus supports, so most questions are phrased blindly and answered badly or not at all.
- **Why current tooling fails:** nobody browses a vector index; search boxes need a query the user already has; there is no automatic suggestion of answerable questions from documents.
- **Required capability:** automatic document-level and knowledge-base-level question suggestions, each backed by evidence and refreshed when documents change. → FR-QD, FR-QA.

### BP-13 Manual, unversioned knowledge-base and document management
- **Symptom:** documents are added ad hoc, replaced in place, and re-indexed without version records; nobody owns a collection, and stale indexes stay live after a configuration change.
- **Why current tooling fails:** ingestion scripts overwrite files and indexes; there is no knowledge-base object with owner and access scope, no extraction quality check, no re-index policy.
- **Required capability:** knowledge-base and document lifecycle management with extraction validation, versioned indexes, access scoping and approved re-index/delete. → FR-KB, FR-ING, FR-STATE, FR-APPR.

### BP-14 Unsupported or fabricated answers erode trust
- **Symptom:** an assistant answers confidently outside the documents, invents citations, or hides that two documents disagree; users cannot tell a grounded answer from a guess.
- **Why current tooling fails:** generation is not constrained to retrieved evidence; citations are not validated against chunks; contradictions and false premises are not handled; out-of-scope questions are answered from model pretraining.
- **Required capability:** strict document-grounded answering: evidence-sufficiency decision, abstention reasons, validated citations, conflict and premise handling, and adversarial evaluation. → FR-QA, FR-QUAL, FR-LOAD.

### BP-15 No curated technical-documentation corpus
- **Symptom:** answers about the platform stack depend on whatever a user happens to upload, and users cannot rely on a maintained set of authoritative technical references (FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus).
- **Why current tooling fails:** documentation is read on external websites with no version or licence record; nothing ingests it through the same validated pipeline, nothing tracks updates, and failures are invisible.
- **Required capability:** a governed preloaded-source path with a source registry (pinned version, licence, provenance), snapshot-based re-ingestion with diffs, source status and failure visibility in the Operations Console, and the same query and citation path as uploads. → FR-SRC, FR-ING, FR-KB, FR-QA.

---

## 7. Proposed Solution

A monitoring and reliability control plane for RAG pipelines, consisting of the following logical capability groups (detailed in `business_requirements.md`):

| Capability group | What it does |
|---|---|
| Ingestion & processing observability | Tracks every document through ingest → parse → chunk → embed → index with validation and quarantine |
| Service & model integration | Versioned adapters for LLM/embedding/reranker/vector store with timeouts, retries, circuit breakers |
| Durable workflow state | Persists state for every ingestion, evaluation, deployment, and investigation workflow so runs are resumable and idempotent |
| Health & performance monitoring | Liveness, readiness, dependency health, stage-level latency, throughput, error, retry rates |
| Observability data platform | Structured metrics, logs, and traces with correlation IDs |
| Quality evaluation | Retrieval and answer quality scoring against golden sets and sampled live traffic |
| Anomaly detection & alerting | Threshold, baseline-deviation, and trend-based detection with dedupe, suppression, and severity routing |
| Incident investigation | Evidence bundles, timelines, queryable traces, root-cause support |
| Infrastructure monitoring | Host/container/GPU/queue/storage telemetry with saturation alerts |
| Release management | CI/CD automated validation, staged rollout, version tracking, deployment verification, verified rollback |
| Security, config & audit | Secrets management, RBAC, append-only audit trail, PII-safe logging |
| Load & failure testing | Repeatable test suites for load, spike, dependency failure, and recovery |
| Operational interface & API | Queryable API, dashboards, alert views, approval queue |
| Human approval workflow | Explicit approval for consequential actions with recorded identity, evidence, and rationale |
| Document upload and knowledge-base management (approved scope expansion) | Versioned knowledge bases, upload validation, extraction, chunking, indexing and re-indexing, document lifecycle and access scoping |
| RAG question answering (approved scope expansion) | Grounded answers over uploaded documents with validated citations, or abstention with a reason code |
| Intelligent question discovery (approved scope expansion) | Automatic document-level and knowledge-base-level question suggestions with evidence validation |

**Non-goals (for the complete system):** building a general-purpose LLM observability product, evaluating subjective creativity of free-form generation, and enterprise-wide document management beyond the knowledge-base scope. **Scope note (owner-approved expansion, 2026-12-27):** the project now delivers two named components — the **RAG Application** (document upload, knowledge-base management, grounded question answering, question discovery) and the **Reliability/Monitoring Platform** that observes it. The earlier non-goal "replacing the RAG serving system itself" is withdrawn; the platform still monitors any conforming RAG service, and the distinction between monitored workload and monitoring platform is maintained.

---

## 8. Business Workflows

Each workflow lists trigger, steps, outputs, who performs them, and which requirements support it.

### WF-01 Document Ingestion and Indexing
- **Trigger:** new/updated document submitted or scheduled sync.
- **Steps:** validate input and metadata → register document with checksum and idempotency key → parse → chunk → embed → upsert to index → record run state and metrics → publish ingest metrics and quality checks.
- **Output:** indexed document with lineage, or quarantined item with structured error.
- **Actors:** content owner (submit), system (process), AI platform engineer (investigate failures).
- **Requirements:** FR-ING, FR-STATE, FR-OBS, FR-QUAL.

### WF-02 Query Serving and Performance Monitoring
- **Trigger:** every end-user query to the RAG service.
- **Steps:** receive request with request ID → validate query → embed → retrieve → rerank → assemble prompt → call LLM → post-process → return answer with trace ID → record stage latency, token usage, retrieval diagnostics → attach to live quality sampling.
- **Output:** answer plus telemetry record; anomalies raised when thresholds or baselines are breached.
- **Actors:** system; IT ops / SRE on alert.
- **Requirements:** FR-INT, FR-PERF, FR-OBS, FR-ALERT.

### WF-03 Release: Validate, Stage, Promote
- **Trigger:** candidate release (code, prompt, model, config, index version).
- **Steps:** CI validation (lint/unit/schema) → integration tests against a non-production environment → quality evaluation against golden set vs baseline → load and failure tests → produce release evidence package → staged rollout (dev → staging → canary → production) → automated deployment verification → human approval at each gate → promote or block.
- **Output:** release record with version identifiers, test results, approval decisions, and verification evidence.
- **Actors:** AI platform engineer (author), CI system (validate), approver/AI service owner (approve), SRE (verify).
- **Requirements:** FR-CICD, FR-REL, FR-VER, FR-DEPVER, FR-QUAL, FR-LOAD, FR-APPR, FR-AUDIT.

### WF-04 Incident Detection and Investigation
- **Trigger:** alert fired or user report received.
- **Steps:** alert created with severity and routing → auto-attach context (metrics window, recent releases, dependency status) → investigator opens incident → queries traces/logs/quality samples for affected requests → builds timeline → determines root cause and impact → records findings and evidence bundle → closes with post-incident review.
- **Output:** incident record with evidence bundle, timeline, root cause, impacted requests, and actions.
- **Actors:** SRE (incident commander), AI platform engineer (diagnosis), service manager (impact), security analyst (if data/access involved).
- **Requirements:** FR-INV, FR-OBS, FR-ALERT, FR-AUDIT.

### WF-05 Rollback and Recovery
- **Trigger:** deployment verification fails, or production regression confirmed.
- **Steps:** rollback proposed with target version → approval (dual control for production) → execute rollback of service/config/index pointer → verify restored version health and quality against known-good baseline → reconcile in-flight records → record rollback outcome and evidence.
- **Output:** restored service proven against baseline; reconciliation report showing no duplicates or inconsistent records.
- **Actors:** SRE (approve/execute), AI service owner (approve), system (verify/reconcile).
- **Requirements:** FR-ROLL, FR-DEPVER, FR-STATE, FR-APPR, FR-AUDIT.

### WF-06 Continuous Quality Evaluation
- **Trigger:** schedule (e.g. periodic), on every release, or on-demand after an incident.
- **Steps:** run golden question set and/or sample live requests → compute retrieval and answer quality metrics → compare to baseline and previous runs → raise quality regression alert if thresholds breached → store results linked to version.
- **Output:** quality scorecard per version/run with artefacts; alerts on regression.
- **Actors:** system; AI service owner and platform engineers consume.
- **Requirements:** FR-QUAL, FR-VER, FR-ALERT, FR-OBS.

### WF-07 Operational Review and Reporting
- **Trigger:** periodic (daily/weekly) or on demand.
- **Steps:** aggregate SLOs, error budget, incident summary, release history, alert quality (false positive/negative review), quality trends → produce report.
- **Output:** service health report for service managers and IT operations.
- **Actors:** service manager, SRE, AI service owner.
- **Requirements:** FR-PERF, FR-OBS, FR-ALERT, FR-QUAL, FR-AUDIT.

### WF-08 Document Onboarding and Knowledge-Base Management
- **Trigger:** user uploads one or more documents, or edits/replaces/deletes a document or knowledge base.
- **Steps:** select knowledge base → upload → validate type, size and metadata → extract text → chunk → embed → index → record versions; later re-index, replace, archive, delete or restore.
- **Output:** document in an explicit state with reason codes; versioned index; chunk records with offsets; audit record of lifecycle changes.
- **Actors:** content owner, AI platform engineer, service manager; approver for delete/bulk re-index (APR-05) and quarantine release (APR-07).
- **Requirements:** FR-ING, FR-KB, FR-STATE, FR-SEC, FR-APPR, FR-PERF.

### WF-09 Grounded Question Answering
- **Trigger:** user asks a question (typed) or selects a suggested question.
- **Steps:** resolve authorised knowledge bases → retrieve passages → decide evidence sufficiency → generate answer only from passages → validate citations against chunks → enforce claim-level grounding → answer with citations or abstain with a reason code.
- **Output:** answer with citations (document, version, chunk, snippet) or abstention reason; stored request record with evidence set and versions.
- **Actors:** end user (support staff, service manager, analyst); reviewer for flagged answers.
- **Requirements:** FR-QA, FR-KB, FR-QUAL, FR-OBS, FR-API.

### WF-10 Question Discovery and Recommendation
- **Trigger:** document indexed or updated, knowledge base changed, or user opens the discovery view.
- **Steps:** generate candidate questions at document and knowledge-base level → validate each against supporting chunks (same sufficiency rule as user questions) → deduplicate and rank → present with evidence → refresh or remove when documents change.
- **Output:** ranked suggested questions with evidence links and generation metadata.
- **Actors:** end user; content owner reviews suggestions.
- **Requirements:** FR-QD, FR-QA, FR-VER, FR-STATE, FR-OBS.

### WF-11 Preloaded Source Onboarding and Update
- **Trigger:** project team configures a preloaded source (initial set: FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus) or a scheduled/ manual update check runs.
- **Steps:** verify version and licence → register source with metadata and target knowledge base → ingest pinned snapshot through the shared pipeline → record manifest and snapshot → on update, diff pages, ingest new snapshot, keep old snapshot for citations; failures surface in the Operations Console.
- **Output:** source status (`pending verification`, `indexed`, `failed`, `stale`), snapshot records with page diffs, updated citations.
- **Actors:** AI platform engineer, content owner; approver for registry change, disable or snapshot replacement (APR-03).
- **Requirements:** FR-SRC, FR-VER, FR-ING, FR-STATE, FR-API.

---

## 9. Scope of ITER-001

**In scope:** business problem analysis, requirements definition, acceptance criteria, example operational scenarios, iteration tracking, project directory initialisation.

**Explicitly out of scope for ITER-001 (per instruction):** application code, APIs, databases, dashboards, Docker configuration, CI/CD implementation. No runtime artefacts are created in this iteration.

## 10. Assumptions and Constraints

1. The project delivers a reference RAG service (document upload, knowledge-base management, grounded question answering, question discovery) that is the primary monitored workload; the monitoring platform must also remain able to integrate with an existing external RAG service rather than replacing it.
2. Model providers may be external APIs or self-hosted; the design must remain provider-agnostic.
3. Numeric targets and example values in these documents are illustrative and will be confirmed against a measured baseline (AC-05) before being treated as commitments.
4. The system must not increase request latency materially in the serving path; telemetry collection should be asynchronous where possible.
5. Human approval is mandatory for the consequential actions listed in `business_requirements.md` §7; the system must be able to operate in "propose-only" mode.
6. Regulatory retention and privacy requirements apply to stored prompt/response content; redaction and retention policies must be configurable.
