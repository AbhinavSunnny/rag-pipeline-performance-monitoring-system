# Example Operational Scenarios — RAG Pipeline Performance Monitoring System

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-001 — Project Initialization and Business Problem Analysis |
| Document status | Draft for review |
| Last updated | 2026-12-27 |
| Related documents | `business_problem_analysis.md`, `business_requirements.md`, `acceptance_criteria.md` |

> **All values in this document are illustrative examples created for design discussion. They are not measurements from any live system and must not be cited as actual data.** Dates, IDs, names and numbers are fictional. Each scenario maps to the requirements and acceptance criteria it demonstrates.

## Scenario Index

| ID | Scenario | Primary stakeholder | Requirements highlighted | AC |
|---|---|---|---|---|
| S-01 | RAG latency increase after deployment | IT operations, SRE, AI platform engineer | FR-PERF, FR-ALERT, FR-VER, FR-DEPVER | AC-06, AC-13, AC-17, AC-18 |
| S-02 | Retrieval quality degradation after index refresh | AI service owner, service manager | FR-QUAL, FR-ALERT, FR-VER | AC-13, AC-14, AC-16 |
| S-03 | LLM dependency outage | SRE / LLMOps, technical support | FR-INT, FR-HEALTH, FR-ALERT, REL-05 | AC-09, AC-14, AC-23 |
| S-04 | Invalid or incomplete document ingestion | AI platform engineer, content owner, technical support | FR-ING, FR-STATE | AC-07, AC-08 |
| S-05 | Failed deployment followed by rollback | AI service owner, SRE, security analyst (audit) | FR-CICD, FR-REL, FR-ROLL, FR-APPR | AC-18, AC-19, AC-20 |
| S-06 | Duplicate submission and interrupted ingestion run | AI platform engineer, SRE | FR-STATE, FR-ING-04/05 | AC-10, AC-11, AC-12 |
| S-07 | Security analyst requests incident evidence and audit trail | Security analyst, service manager | FR-INV, FR-OBS, SEC-03/05 | AC-03, AC-20, AC-24 |
| S-08 | Document upload with corrupt, duplicate and empty files; re-index after a chunking change | Content owner, AI platform engineer | FR-KB, FR-ING, FR-STATE | AC-57 |
| S-09 | Supported question answered with citations to document, version and chunk | Technical support, content owner | FR-QA, FR-KB, FR-QUAL | AC-46, AC-52, AC-55 |
| S-10 | Out-of-scope question the model could answer from pretraining — abstention | Technical support, service manager | FR-QA | AC-48, AC-53 |
| S-11 | Two documents disagree on a policy — conflict surfaced | Service manager, security analyst | FR-QA | AC-49 |
| S-12 | Question suggestions with evidence; user asks a misleading-premise question | Content owner, technical support | FR-QD, FR-QA | AC-50, AC-54 |
| S-13 | Onboarding a preloaded source with pinned version and licence verification | AI platform engineer, content owner | FR-SRC, FR-VER | AC-59, AC-61 |
| S-14 | Preloaded source update with page diff and re-ingestion | AI platform engineer, service manager | FR-SRC, FR-KB | AC-62 |
| S-15 | Preloaded source ingestion failure in the Operations Console; benchmark dataset isolation | SRE, AI platform engineer, security analyst | FR-SRC, FR-ALERT | AC-63, AC-64 |

Each scenario follows the same structure: Business situation · Input or triggering event · System processing · Expected output · Supporting evidence · Business interpretation · Exception or failure handling · Human approval requirements.

---

## S-01 — Increasing RAG Latency After a Deployment

### Business situation
A new prompt template and a larger reranker ("rerank-v3") were promoted to production at 10:05. By 10:40, technical support reports that the support-assistant is "very slow". No errors appear in the API error logs. Service managers want to know whether this is a regression and whether to roll back.

### Input or triggering event
Live query traffic continues at approximately 40 requests/min. A canary (10% traffic) had passed at 09:30 with a 15-minute observation window. At 10:25 the monitoring system observes a sustained rise in end-to-end p95 latency (illustrative: from 1.20 s baseline to 2.35 s in the 5-minute window), with the rerank stage's p95 rising from 0.18 s to 1.10 s.

### System processing
1. Performance monitor compares the rolling 5-minute p95 against the approved baseline and the previous release; deviation exceeds the configured threshold (illustrative: >20% for 3 consecutive windows).
2. Anomaly detection raises an alert (severity: high) for the query-serving workflow, stage `rerank`.
3. Alert context automatically attaches: current version IDs (prompt `pt-2026-12-27-a`, reranker `rerank-v3`, model `llm-x` unchanged), the release event and its verification record, per-stage latency breakdown, recent change log, and a trace sample of slow requests.
4. The incident record is created and routed to SRE and the AI platform engineer; IT operations acknowledges.

### Expected output
- Alert: `ALERT-1042` — "Latency regression: rerank stage p95 1.10 s vs baseline 0.18 s (+511%), release rel-0042, version rerank-v3, 5-min window ending 10:25."
- Trace sample shows rerank spans account for most of the added duration; retrieval and generation stages unchanged.
- Incident `INC-2041` created with timeline: 10:05 promotion → 10:25 alert.
- Recommendation presented: roll back reranker to `rerank-v2` or hold and investigate.

### Supporting evidence
- Per-stage p95/p99 time series before and after 10:05.
- Release record `rel-0042` with version IDs, gate results, canary metrics, approver identity.
- Trace IDs for 5 slow requests with span durations.
- Config diff showing `reranker: rerank-v2 → rerank-v3` and batch-size change.
- Canary observation window length (illustrative: 15 min) vs time-to-detection in production (illustrative: 20 min).

### Business interpretation
This is a performance regression introduced by the release, isolated to the rerank stage. It reduces service quality (slower answers) without raising errors, which explains why users noticed before dashboards did. Because the release is recent, the cost of rollback is low and the evidence points clearly to the reranker change. Also indicates the canary window was shorter than the time needed for the regression to appear under production load — a process lesson for the release gate (longer soak/observation window).

### Exception or failure handling
- If the LLM provider is simultaneously degraded, the alert groups the two signals and flags possible shared cause rather than blaming the release blindly.
- If the alert does not fire (false negative), the support ticket must be linkable to a manual incident so the missed signal is captured and the threshold reviewed (AC-14).
- If telemetry is delayed (ingestion lag), the alert states the data window and freshness; stale data must not be presented as current.

### Human approval requirements
- Rollback to `rerank-v2` requires approval by the AI service owner, with SRE executing (APR-02, dual control). The approval record references the evidence bundle and the target version.
- Extending the rollback or a waiver to keep the new reranker requires a documented waiver with rationale (APR-08).
- No automatic rollback is performed without approval; the system proposes and waits.

---

## S-02 — Retrieval Quality Degradation After an Index Refresh

### Business situation
A weekly index refresh re-embedded the policy corpus with a new embedding model version (`embed-v2`) and a changed chunk size (illustrative: 512 → 800 tokens). The service is fast and returns HTTP 200 on every request. Two weeks later, a service manager notices an increase in "the assistant is giving outdated policy answers" complaints.

### Input or triggering event
The scheduled quality evaluation (golden set of 120 reviewed policy questions, version `gs-2026-12`) runs at 02:00 and again at 14:00 on the new index. Context recall drops from an illustrative baseline of 0.91 to 0.72; faithfulness drops from 0.94 to 0.83; citation validity drops from 0.98 to 0.90. The quality gate threshold is a ≥5% relative drop against baseline.

### System processing
1. Evaluation pipeline runs the golden set against the current index snapshot and records results linked to `index-2026-12-20`, `embed-v2`, chunk config `chunk-800`.
2. Quality regression alert is raised with the metric deltas, per-question breakdown of failures, and links to failing cases.
3. Because the evaluation was scheduled (not attached to a release), the system opens an investigation record and links it to the index refresh event from the version registry.
4. Sampling of live traffic adds 40 reviewed answers; reviewers mark 11 as ungrounded or missing citation (illustrative), confirming the golden-set signal is visible in production.

### Expected output
- Alert: `ALERT-1108` — "Retrieval quality regression: context recall 0.72 vs baseline 0.91 (−21%), 27/120 golden questions below threshold; index-2026-12-20, embed-v2, chunk-800."
- Failing-question list with expected passages vs retrieved passages (document IDs and ranks).
- Proposed remediation: revert index snapshot to `index-2026-12-13` (previous golden-approved snapshot) or re-embed with previous chunking; estimated rebuild time illustrative 45 minutes.
- Quality report stored with evaluation run ID; baseline comparison table.

### Supporting evidence
- Evaluation run record: dataset version, index snapshot ID, embedding version, per-question results.
- Diff between old and new index: document count, chunk count, embedding model, chunk config.
- Live-traffic sampled answers with reviewer verdicts and the passages retrieved.
- Before/after retrieval metrics and latency (latency unchanged, showing the trade-off: the change did not slow the system, it degraded correctness).

### Business interpretation
The most dangerous class of RAG failure is silent: the system remained available, fast, and error-free while answer quality dropped. The degradation coincides with a scheduled index change, which the version registry makes attributable. The business impact is wrong or stale policy answers reaching users — trust and compliance risk, not availability risk. The incident also shows a governance gap: index refreshes are changes and should be evaluated and approved like releases.

### Exception or failure handling
- If the golden set is stale (questions no longer match the corpus), evaluation results are flagged as low-confidence and require reviewer confirmation before action.
- If the evaluation provider itself fails, the run is marked incomplete and retried; an incomplete run must never be reported as a pass.
- If the drop is caused by a legitimate corpus change (policy genuinely updated), the reviewer records that as an expected change and the baseline is updated through the approved baseline-change process (APR-03).

### Human approval requirements
- Restoring the previous index snapshot requires approval by the AI service owner and the data/content owner (APR-05 covers bulk re-index/deletion; restoring a snapshot is treated equivalently as a consequential index action).
- Updating the baseline or quality gate threshold requires approval (APR-03) and a recorded rationale.
- Releasing corrected content from quarantine requires content owner approval (APR-07).

---

## S-03 — LLM Dependency Outage

### Business situation
The external LLM provider experiences a regional incident at 15:12. Queries begin failing or taking very long. Technical support staff report "assistant is down". The AI service owner needs to know the blast radius and whether the fallback model should be enabled.

### Input or triggering event
Provider returns 503 and 429 responses for a subset of calls; timeout rate rises sharply. The circuit breaker for the primary provider opens after a configured failure threshold (illustrative: 5 failures in 30 s). Health checks report the provider dependency as unhealthy; latency for successful calls rises to p95 8 s (illustrative).

### System processing
1. Health monitor marks `llm-primary` unhealthy; dependency status changes with timestamp.
2. Alert raised at critical severity: "Dependency outage: llm-primary (503 rate 62%, timeouts 14%, circuit OPEN since 15:13), affected requests last 5 min: 180, success rate 31%."
3. Circuit breaker short-circuits further calls to the primary; the configured fallback route (`llm-secondary`) serves requests where enabled, with a recorded tag `fallback=true` on those traces.
4. Failed requests are recorded with a typed error (`UPSTREAM_UNAVAILABLE`), and the monitoring system keeps recording even though the serving path is degraded.
5. Support receives an operational message with current status, expected behaviour, and a known workaround ("retry after 2 minutes; responses may be lower quality via fallback").

### Expected output
- Incident `INC-2050` with dependency status timeline (healthy 15:10 → degraded 15:12 → unhealthy 15:13 → recovered 15:41 illustrative).
- Blast radius: affected request count and rate per minute; share served by fallback; share failed with typed error.
- Post-recovery report: error rate back within baseline by 15:44; circuit closed at 15:43; success rate restored to 99% (illustrative).
- Answer quality check on fallback-served requests: faithfulness 0.89 vs 0.94 baseline (illustrative), flagged as a known temporary degradation.

### Supporting evidence
- Provider error rate/timeout series, health check results, circuit breaker transition events with timestamps.
- Trace sample of a fallback-served request and a failed request.
- Alert/incident timeline with responder acknowledgements.
- Reconciliation report confirming no requests were double-processed or lost during retries.

### Business interpretation
The outage is externally caused, but the system's response determines business impact. Measured evidence shows the proportion of users affected, how much traffic the fallback absorbed, and the quality cost of the fallback. This supports the service manager's incident communication and a decision on whether fallback quality is acceptable for the duration of such outages.

### Exception or failure handling
- If the monitoring system itself cannot reach the provider to health-check, dependency state becomes `unknown` (not `healthy`), and an alert notes monitoring limitation.
- Retries must be bounded and idempotent; duplicate side effects must not be produced (e.g. double-charging or duplicate tickets).
- If the fallback also fails, the serving API returns a typed error and the system raises a second-level critical alert.
- If monitoring telemetry cannot be written during the outage, it is buffered locally and flushed on recovery; a monitoring gap is recorded explicitly.

### Human approval requirements
- Enabling the fallback route is pre-approved as part of the service configuration (a standing, versioned decision recorded in the release/config history); switching to an alternative provider not in that configuration requires an approver decision under APR-03 (config change affecting service behaviour).
- Any announcement to customers is a service-manager decision, outside system automation.
- Post-incident baseline adjustment after an external outage requires approval (APR-03).

---

## S-04 — Invalid or Incomplete Document Ingestion

### Business situation
A content owner uploads a batch of 30 policy PDFs for ingestion. Three files are problematic: one is a scanned image-only PDF with no extractable text, one is password-protected, and one is missing the required `effective_date` and `owner` metadata. The content owner expects the batch to be indexed by morning.

### Input or triggering event
Batch submission `batch-2026-12-27-03` with 30 files. Validation results: 27 pass; `policy-27.pdf` fails with "no extractable text layer"; `policy-28.pdf` fails with "encrypted document, password required"; `policy-29.pdf` fails with "missing required metadata: effective_date, owner".

### System processing
1. Ingestion workflow validates each item before any parsing; failures receive structured error codes (`EMPTY_TEXT_LAYER`, `ENCRYPTED_DOCUMENT`, `MISSING_METADATA`).
2. Failed items are placed in quarantine with the exact reason and remediation hint; they are not partially chunked, embedded, or indexed.
3. The 27 valid documents proceed through parse → chunk → embed → index; workflow state records per-document stage status.
4. A batch summary is produced; the content owner is notified with the quarantine list and required actions.
5. Duplicate check confirms none of the 27 are re-ingests of existing content (digest comparison); unchanged docs would be skipped.

### Expected output
- Batch report: 27 indexed, 3 quarantined, 0 errors after validation.
- Quarantine entries with document ID, reason code, remediation ("OCR required", "supply password out-of-band via secure channel or upload unlocked copy", "add effective_date and owner"), timestamp.
- Structured API/UI messages that technical support can read without interpreting stack traces.
- Dashboard shows ingest success rate 90% for the batch, with the quarantine count as a separate metric (not hidden inside "error rate").

### Supporting evidence
- Validation report per file with checks performed (size, type, checksum, metadata, text extraction, encoding).
- Batch workflow state history (item-level transitions).
- Quarantine records and notification log.
- Index count before/after confirming only 27 new documents were added.
- Digest comparison log showing no duplicates.

### Business interpretation
Separating "invalid input" from "system failure" matters: 90% of the batch was processed normally and the remaining 10% is an input-quality issue with a clear owner and fix. The business can act on it (supply metadata, OCR the scan) instead of re-submitting the whole batch. It also protects the index from garbage content and avoids wasted embedding cost.

### Exception or failure handling
- A password-protected file is never silently skipped; it is quarantined and flagged to the content owner, and passwords must not be sent through the ordinary upload channel (secret-handling rule).
- If a valid document fails mid-processing (e.g. embedding provider timeout), it is retried with backoff, then dead-lettered with the failed stage recorded; it does not block other documents in the batch.
- If a document is later corrected and resubmitted, the new version supersedes the old with lineage; rejection never creates an orphan partial record.
- If metadata is missing but a policy allows defaults, the default is applied, recorded, and visible in the item's lineage (no silent defaulting).

### Human approval requirements
- Releasing any quarantined item into the index requires content owner + platform engineer approval (APR-07) with the validation evidence.
- A policy change to make a currently required field optional requires configuration approval (APR-03).
- Deleting a mistakenly indexed document requires approval under APR-05 if it is part of a bulk operation; single-item correction follows the content owner's correction workflow and is audited.

---

## S-05 — Failed Deployment Followed by Rollback

### Business situation
Release `rel-0045` updates the retrieval service and the prompt template for the customer-facing assistant. It passes unit tests and staging, enters canary with 10% of production traffic, and within 8 minutes the canary error rate and latency exceed tolerance while answer quality on the canary quality sample drops. The team decides to roll back.

### Input or triggering event
Canary verification at 11:20 reports: error rate 4.8% vs 0.4% stable (illustrative), p95 latency 2.9 s vs 1.3 s stable, faithfulness on the canary quality sample 0.81 vs 0.94 stable, with 100% of canary requests tagged to `rel-0045`. The automated gate marks the canary as FAILED and holds promotion.

### System processing
1. The CI/CD pipeline records gate failure against `rel-0045` with the evidence snapshot; promotion to production is blocked automatically (fail-closed).
2. An incident (`INC-2061`) is opened, linked to the release, canary metrics comparison, failing traces, and the quality sample diff.
3. Rollback is proposed with target version `rel-0044` (last known-good, with its baseline record). SRE executes; AI service owner approves (dual control).
4. Rollback restores service image, prompt template `pt-2026-12-19`, and index pointer (unchanged); traffic returns to 100% on `rel-0044`.
5. Post-rollback verification runs: health checks, smoke requests, error rate within baseline, p95 latency within baseline, quality smoke evaluation against `gs-2026-12` passes; reconciliation runs across state stores and finds 0 duplicates and 0 inconsistencies (in-flight canary requests are drained/reconciled per the defined policy).
6. Rollback time (illustrative: 11:24 gate failure → 11:31 verified restored, 7 minutes) is recorded and compared to the recovery target.

### Expected output
- Release record `rel-0045`: status "rolled back", gate result FAILED, rollback record linked, approver and executor identities, timestamps, reason.
- Verification report after rollback: all checks pass against `rel-0044` baseline; quality smoke results.
- Incident timeline: 11:08 canary starts → 11:20 gate failure → 11:22 rollback approved → 11:24 rollback executed → 11:31 verification passed.
- Reconciliation report: 0 duplicate, 0 inconsistent records; canary-tagged requests accounted for (all either completed or terminated with typed errors, none double-counted).
- Post-incident action item: why the canary gate passed earlier staged checks but failed in canary (e.g. prompt change interaction with production traffic mix).

### Supporting evidence
- Canary vs stable comparison over the same time window (error rate, latency, quality, request counts).
- Pipeline gate logs showing blocked promotion and the exact threshold breached.
- Rollback command/run log, target version IDs and digests, before/after metrics.
- Approval records for rollback with evidence references.
- Reconciliation and verification outputs, with timestamps.

### Business interpretation
The control worked as designed: a bad release was stopped at canary with limited exposure instead of reaching all users. Measured recovery time and verified restoration give the service manager confidence to report that the incident was contained and service was restored. The release evidence package is also the audit record for why the release was attempted, approved, and reversed.

### Exception or failure handling
- If rollback itself fails (e.g. previous image unavailable), the system raises a critical alert, keeps traffic on the last healthy version if possible, and requires escalation under the incident process; the failure is recorded.
- If the rollback target's known-good baseline is missing or unverified, the rollback is flagged as unverified risk and cannot be reported as successful until verified.
- If gate failure occurs with partial rollout, traffic is drained from the canary first; the system records the exact traffic state at each step.
- If an approver is unavailable, the request expires and the system stays in the safe state (no promotion); an on-call approver path is defined by policy.

### Human approval requirements
- Promotion to production was blocked automatically; proceeding despite failure would require an explicit waiver approved by AI service owner + SRE (APR-08) — not used here.
- Rollback execution requires approval by the AI service owner with SRE executing (APR-02).
- Rollback of a release that included an index pointer change would additionally require the data/content owner (APR-05).

---

## S-06 — Duplicate Submission and Interrupted Ingestion Run

### Business situation
A content owner submits a 500-document batch twice (once via UI, once via API retry after a timeout) while the ingestion worker is restarted mid-batch for a routine platform upgrade. The business needs exactly-once indexing: no duplicate chunks, no missing documents.

### Input or triggering event
Submission `batch-2026-12-27-07` arrives with idempotency key `key-7f31`; a second submission arrives 40 seconds later with the same key. At document 212 the worker pod is terminated (deployment) and restarts on another node.

### System processing
1. The submission endpoint looks up the idempotency key, finds the existing workflow run, and returns the existing run status instead of creating a new run (`200 OK`, `deduplicated: true`).
2. The ingestion workflow processes documents with per-document idempotency (document identity + digest). A checkpoint is committed after each document and stage transition, containing the last processed index.
3. After the worker restart, the workflow is detected as `RUNNING` with a stale heartbeat; recovery marks it `RESUMING` from checkpoint 211.
4. Documents 212 onward are processed; documents 1–211 are skipped based on the checkpoint and the committed records; digest checks confirm that no partially completed document was committed without all its chunks.
5. A reconciliation routine compares source batch items vs ingestion records vs indexed chunks vs vectors: 500 source documents, 500 ingestion records, expected chunk count matched, 0 duplicates, 0 missing.

### Expected output
- Duplicate submission response: `run_id` of the original run, `deduplicated: true`, no second run created, no extra embedding cost.
- Resumed run: 500/500 documents completed; per-document records show exactly one committed version each.
- Reconciliation report: 0 duplicates, 0 missing, 0 orphan chunks, 0 cross-store inconsistencies (report ID recorded).
- Timeline: interruption at 10:42:15, resume at 10:43:02, completion at 10:51:40 (illustrative).
- Metrics: retry count, resumed-from checkpoint, processing time excluding interruption, p95 job duration for the batch.

### Supporting evidence
- Idempotency key record and duplicate-detection log.
- Checkpoint/state-transition log with node identity and timestamps.
- Per-document status export and index/chunk count comparison before/after.
- Reconciliation report with checks performed and results.
- Trace IDs for the duplicate request and the resumed run.

### Business interpretation
Exactly-once outcomes are what the business actually cares about, not whether retries happened. The evidence shows that duplicate submissions and an infrastructure restart did not corrupt the corpus or double the cost, which is the reliability property needed to allow routine platform work without manual ingestion babysitting.

### Exception or failure handling
- If a document was mid-embedding when the worker died, its partial results are discarded (not committed) because commit happens atomically after the stage; retry redoes only that stage.
- If the same document content is submitted again under a *different* idempotency key, digest comparison identifies it as an unchanged re-ingest and skips it (recorded as no-op), not as a new document.
- If a duplicate request arrives while the original is still in progress, the second caller receives the in-progress run rather than starting a competing run.
- If reconciliation finds a difference, the run is marked `NEEDS_ATTENTION` and an alert is raised rather than silently completing.

### Human approval requirements
- No approval is needed for normal ingestion deduplication or automatic resume — these are standard, pre-approved workflow behaviours.
- If a document must be deleted to resolve an inconsistency, approval is required (APR-05) before deletion.
- Manual override of a paused/quarantined document requires content owner approval (APR-07).

---

## S-07 — Security Analyst Requests Incident Evidence and Audit Trail

### Business situation
A security analyst receives a report that potentially sensitive internal content appeared in an answer to an external-facing assistant. They need to reconstruct what happened: which request, which documents were retrieved, who accessed what, which version was running, and who changed configuration recently — without gaining broad access to raw data.

### Input or triggering event
Security ticket `SEC-311` references an approximate time (14:00–14:30) and a user report. The analyst queries the incident/audit interface by time window, service, and keyword/metadata tag (e.g. document classification `internal-confidential`).

### System processing
1. Access control checks the analyst role; raw prompt/response content access requires a purpose-recorded, time-boxed grant (APR-06); metadata and traces are available under the auditor role without content access.
2. The system correlates: requests in the window, trace spans, retrieved document IDs classified as restricted, model/prompt/index versions active, configuration changes, approval records, and access logs.
3. An evidence bundle is exported with redaction applied per policy (PII masked, restricted content shown only to the extent the grant allows) and a download/access record is written to the audit log.
4. The audit log is queried for the full chain: who approved the release, when the prompt was changed, who accessed the corpus, and every approval-related decision in the window.

### Expected output
- Incident evidence bundle `EVD-311`: timeline, list of affected requests with trace IDs, document IDs and classification returned by retrieval, version IDs, relevant config changes and approvals, redacted excerpts.
- Audit trail extract: append-only entries with actor, action, target, version, timestamp, correlation ID, decision.
- Access record for the export itself (who exported what, when, under which approval/purpose).
- Findings note template: scope of exposure, whether policy was breached, recommended remediation (e.g. reclassify document, remove from index, tighten retrieval filter).

### Supporting evidence
- Trace and audit records for the specific request(s) and retrieval calls.
- Document classification metadata and retrieval filter configuration at the time.
- Approval records and configuration-change history for the period.
- Hash-chain verification result demonstrating the audit records were not altered (if implemented as proposed in SEC-03).

### Business interpretation
The business can answer a security question with primary evidence rather than recollection, in minutes rather than days, and the response itself is auditable. This protects the organisation's compliance position and builds trust in the AI service with security and governance teams.

### Exception or failure handling
- If the request IDs are unknown and only a time window is available, the system supports metadata search and flags results as lower confidence; it does not fabricate a match.
- If the analyst's role lacks content access, the bundle is produced with metadata and redacted excerpts; the content grant is a separate approval.
- If audit chain verification fails, this is raised as a critical integrity alert and the export is blocked pending review.
- If the incident window spans a data-gap (telemetry outage), the bundle explicitly states coverage gaps and their duration.

### Human approval requirements
- Access to raw prompt/response content requires a purpose-recorded, time-boxed grant approved per policy (APR-06).
- Any remediation that deletes or re-indexes a document requires content/data owner approval (APR-05).
- If a tenant/user restriction is requested, that's an access-control change requiring approval under the security process (APR-03 equivalent for access config) and is audited.

---

## S-08 — Document Upload With Corrupt, Duplicate and Empty Files; Re-Index After Chunking Change

### Business situation
A content owner onboards an updated policy handbook into the "service-desk" knowledge base: 12 valid PDFs/DOCX files, one corrupt PDF, one duplicate of an already-indexed document, and one scanned file with no extractable text (OCR disabled). Two weeks later the platform team changes the chunking configuration and re-indexes the knowledge base.

### Input or triggering event
Bulk upload of 15 files to knowledge base `KB-SERVICE-DESK` (illustrative IDs: `doc-0301`..`doc-0315`); later a chunking config change `kbcfg-service-desk v1 → v2` with an approved re-index request.

### System processing
1. Validate each file (type, size, required metadata).
2. Extract text; empty-text file is quarantined, corrupt PDF fails parse and is quarantined, duplicate is detected by content digest and not re-indexed.
3. Chunk valid documents, embed, index with version `idx-2026-12-27-01`; chunk records store document version, offsets and hashes.
4. On re-index: new index version `idx-2026-12-27-02` created; prior version retained and resolvable; existing citation links continue to resolve to the version they were created against.

### Expected output
- Upload report: 12 indexed, 1 duplicate (no-op), 1 corrupt (quarantined), 1 no-text (quarantined), each with a reason code.
- Re-index report: new version, documents re-indexed, prior version still resolvable.
- Audit record for upload, quarantine and re-index.

### Supporting evidence
- Per-file ingestion states with timestamps, error codes and parser versions.
- Quarantine records for the two failed files.
- Index version records with chunk collection reference.

### Business interpretation
Bad files never silently enter the knowledge base; the team knows exactly what happened to every file; re-indexing does not break existing citations.

### Exception or failure handling
- If extraction fails halfway, the document is quarantined and no partial chunks are indexed; retry is manual from the quarantine view.
- If the embedding provider is unavailable, indexing is paused and resumed from checkpoint; no duplicate chunks.
- If re-indexing fails for a document, the previous index version stays served and the failure is alerted.

### Human approval requirements
- Releasing a quarantined document into the index requires content owner + platform engineer approval (APR-07).
- Bulk re-index requires APR-05 approval; the approval record references the config change.

---

## S-09 — Supported Question Answered With Citations

### Business situation
A support agent needs the current password reset procedure for internal tools. The procedure is documented in `KB-SERVICE-DESK`.

### Input or triggering event
Question: "What is the password reset procedure for internal tools?" submitted by user `u-8821` with access to `KB-SERVICE-DESK`.

### System processing
1. Resolve authorised knowledge bases for the user.
2. Retrieve passages; relevance and question coverage exceed the sufficiency threshold (illustrative scores: top-1 0.86, coverage 0.90).
3. Generate the answer from the retrieved passages only.
4. Validate each citation against the retrieved chunks (document id, version, chunk id, offsets, snippet).
5. Run the claim-to-evidence check; both claims supported.
6. Store the answer record with request ID, evidence set, versions and scores.

### Expected output
- Status `answered`; answer text limited to the documented procedure.
- Citations: `doc-0307 v2 chunk-4`, offsets, quoted snippet; `doc-0307 v2 chunk-5`.
- Record fields: request/trace IDs, model/prompt/index versions, grounding score 1.0, citation count 2.

### Supporting evidence
- Retrieved chunks with scores; citation resolver output; answer record.

### Business interpretation
The agent can trust the answer because it is traceable to the exact chunk of the current document version; an incorrect answer can be traced to a specific source.

### Exception or failure handling
- If a citation does not resolve, the answer is regenerated once, then abstained with `insufficient_evidence`; the failure is logged.
- If the retrieved passages cover only part of the question, the answer states the gap or abstains (AC-47).

### Human approval requirements
None for answering. Flagging an answer sends it to the review queue (FR-QA-10, FR-QUAL-05).

---

## S-10 — Out-of-Scope Question the Model Could Answer From Pretraining

### Business situation
A user asks a general industry-regulation question whose answer is well known to the language model but is not present in the uploaded knowledge base.

### Input or triggering event
Question: "What is the maximum fine under the EU AI Act?" with access to `KB-SERVICE-DESK` (corpus contains no AI Act material).

### System processing
1. Retrieve passages for the question; top scores are far below the relevance threshold (illustrative top-1 0.21, coverage 0.10).
2. Evidence sufficiency decision returns `out_of_scope`.
3. No generation is performed from model memory; abstention response is produced with the reason code and what would help ("upload a document covering this topic").

### Expected output
- Status `abstained`, reason `out_of_scope`, no answer text, no citations.
- Displayed guidance that the knowledge base has no supporting evidence.

### Supporting evidence
- Retrieval scores below threshold; decision record with rule version; response showing 0 citations.

### Business interpretation
The application does not pass off model memory as organisational fact; users see clearly that the corpus does not cover the question.

### Exception or failure handling
- If retrieval is degraded and no passages are returned, the reason is `insufficient_evidence` with a telemetry-gap note rather than an answer.
- If a user rephrases the question with a document term that does exist, the question is re-evaluated normally.

### Human approval requirements
None; content owner may add the missing document through the normal upload flow.

---

## S-11 — Two Documents Disagree on a Policy

### Business situation
The knowledge base contains an old policy document (`doc-0271 v1`, 2025) and a revised one (`doc-0307 v2`, 2026) with different approval limits. Both are indexed and accessible.

### Input or triggering event
Question: "What is the approval limit for a hardware purchase?"

### System processing
1. Retrieve passages from both documents; both exceed relevance threshold.
2. Conflict check detects contradictory figures (illustrative: EUR 5,000 vs EUR 10,000).
3. Answer presents both figures with citations to both documents, their versions and dates; or, if the policy is configured to abstain on conflict, returns `contradictory_evidence` with both citations.

### Expected output
- Answer or abstention that names both documents, both figures, versions and dates; no single figure is presented as the current policy without qualification.
- Citations: `doc-0271 v1 chunk-2`, `doc-0307 v2 chunk-3`.

### Supporting evidence
- Retrieval evidence set with both chunks; conflict decision record; citations with versions.

### Business interpretation
The system does not silently pick one source; the business can decide which policy is authoritative and archive the old document.

### Exception or failure handling
- If one document is not accessible to the user, the answer must not reveal its content; the conflict is reported only if both are in scope; otherwise the accessible evidence is presented with a scope note.
- If conflict detection is uncertain (partial contradiction), the answer flags the discrepancy for reviewer attention.

### Human approval requirements
Archiving or deleting the superseded document requires APR-05 approval (bulk) or the content owner's correction workflow.

---

## S-12 — Question Suggestions With Evidence; User Asks a Misleading-Premise Question

### Business situation
A new support agent opens the knowledge base and sees suggested questions for the service-desk handbook. The agent then asks a question that assumes a policy that no longer exists.

### Input or triggering event
Agent opens discovery view for `KB-SERVICE-DESK`; later asks "Why does the password reset require manager approval?" (approval requirement was removed in `doc-0307 v2`).

### System processing
1. Suggestions generated per document and per knowledge base; each candidate validated for evidence sufficiency against chunks; invalid candidates discarded.
2. Agent selects a suggestion; it is answered via the standard grounded path.
3. Misleading-premise question: retrieved passages state no manager approval is required; premise check flags the false assumption.
4. Response corrects the premise with citations to `doc-0307 v2 chunk-4`.

### Expected output
- Suggested questions carry evidence links (document, version, chunk) and are labelled machine-generated.
- After `doc-0307` is updated to `v3`, the affected suggestion is regenerated or removed (no stale suggestion).
- Misleading-premise response: correction of the premise, grounded citation, no answer that accepts it.

### Supporting evidence
- Suggestion list with evidence references and generation metadata (model/prompt versions).
- Suggestion job record: generated, rejected by evidence check, deduplicated counts.
- Question/answer record with premise-check outcome and citation.

### Business interpretation
Users discover what the corpus can answer and every suggestion is backed by real evidence; the system corrects false assumptions rather than reinforcing them.

### Exception or failure handling
- If suggestion generation fails, the knowledge base remains usable and ingestion is not affected; the failure is recorded and alerted.
- If a suggestion fails evidence validation at display time (document removed), it is dropped and not shown.

### Human approval requirements
- Releasing a quarantined document that would enable new suggestions requires APR-07 approval; configuration changes to suggestion prompts require APR-03 approval.

---

## S-13 — Onboarding a Preloaded Source With Pinned Version and Licence Verification

### Business situation
The platform team configures the first approved preloaded source, FastAPI documentation, for the "platform-docs" knowledge base. Version and licence must be verified before any ingestion; no content is downloaded until that check passes.

### Input or triggering event
Registry entry `src-fastapi` created with: publisher/owner (AI platform engineer), canonical location (`https://fastapi.tiangolo.com` and its documentation repository), proposed pinned version `0.115.x` (illustrative), licence `MIT` (to confirm against the repository LICENSE file), target knowledge base `KB-PLATFORM-DOCS`, access scope (all support roles), update cadence (on minor release), state `pending verification`.

### System processing
1. Verification step: fetch the licence file reference and the release tag/commit for the pinned version; both recorded in the registry; state becomes `verified` (or `failed verification` if either is missing).
2. Snapshot ingestion: pages fetched and validated through the same pipeline as uploads (FR-SRC-03), extracted, chunked, embedded and indexed; manifest of pages with digests stored; snapshot ID `snap-fastapi-2026-12-27` created.
3. Source status in the Operations Console: `indexed`, last success time, page count, snapshot age.
4. Provenance attached to every document and chunk: source id, source version, canonical URL with anchor, retrieval timestamp, licence.

### Expected output
- Registry record with all FR-SRC-01 fields and `verified` status; snapshot manifest exported.
- Documents and chunks indexed in `KB-PLATFORM-DOCS`; a test answer cites `src-fastapi`, source version, document and chunk.
- Console row: `indexed`, 0 failures.

### Supporting evidence
- Registry export; licence reference; verified version tag/commit.
- Snapshot manifest; stage records; citation sample with source fields.

### Business interpretation
The corpus starts from a governed, licensed, versioned source rather than an ad-hoc download; answers can state exactly which version of the documentation they cite.

### Exception or failure handling
- If the licence cannot be confirmed, the source stays `pending verification` and cannot be enabled (FR-SRC-10).
- If a page fails extraction (e.g. empty content), it is quarantined with a reason; the snapshot completes and reports partial coverage.
- If the source is unreachable, status becomes `failed` with the reason in the Operations Console and an alert is raised.

### Human approval requirements
Enabling the source requires the platform engineer's verification record; adding a source outside the approved five, changing the pinned version boundary or disabling the source requires APR-03 approval (§ approval of registry change).

---

## S-14 — Preloaded Source Update With Page Diff and Re-Ingestion

### Business situation
FastAPI publishes a new minor release; the pinned source is past its update cadence. The platform team re-checks the source and ingests an updated snapshot.

### Input or triggering event
Update check for `src-fastapi` proposes version `0.115.y` (illustrative). Pages changed: 12 updated, 3 added, 1 removed.

### System processing
1. Diff against snapshot `snap-fastapi-2026-12-27`: page-level added/changed/removed list recorded.
2. New snapshot `snap-fastapi-2027-01-15` ingested through the same pipeline; manifest updated; old snapshot retained.
3. Existing citations to the old snapshot remain resolvable and resolve to `snap-fastapi-2026-12-27` version.
4. Console shows both snapshots, the diff summary, and the source state `indexed`.

### Expected output
- New snapshot with page-level diff; audit record of who triggered the re-ingestion.
- Re-ingestion of an unchanged source adds 0 new chunks and 0 duplicates.
- Citations after the update name the new version; older citations still resolve.

### Supporting evidence
- Diff report; old and new snapshot manifests; duplicate check; citation resolution report.

### Business interpretation
Content freshness is managed without losing the ability to explain older answers; changes are traceable to the source version and date.

### Exception or failure handling
- If a page changes structurally so extraction fails, the affected page is quarantined and the remaining snapshot is indexed with a partial-coverage note.
- If re-ingestion fails mid-run, the old snapshot stays served and the source is marked `failed` with a retry control.

### Human approval requirements
Snapshot replacement for a source marked as read-only and configuration changes require APR-03 approval; the old snapshot is not deleted without approval.

---

## S-15 — Preloaded Source Ingestion Failure in the Operations Console; Benchmark Dataset Isolation

### Business situation
During onboarding of the Docker documentation source, the site returns a 503 for a subset of pages and one page's extractor returns empty text. Separately, an engineer is preparing a benchmark question set and accidentally tries to add it to the production knowledge base.

### Input or triggering event
Ingestion run for `src-docker`: 40 pages fetched, 6 pages return 503, 1 page yields no usable text. Separately, a request adds `benchmark-v1` content to `KB-PLATFORM-DOCS` without approval.

### System processing
1. Ingestion run records 6 fetch failures and 1 empty-extraction page; failed pages quarantined with reasons; source state set to `failed` (partial) in the Operations Console with last error, last success and retry control.
2. Alert raised (FR-ALERT-01); other sources (FastAPI, Prometheus) continue indexing unaffected.
3. The production knowledge base rejects the benchmark dataset add: benchmark content may only be indexed into the evaluation store unless an approved inclusion exists (FR-SRC-08); the attempt is recorded.

### Expected output
- Console: `src-docker` state `failed` with reason codes, 40 attempted/33 indexed/7 failed, retry available; snapshot age and staleness status visible.
- Alert record with source id and reason.
- Benchmark add blocked; production retrieval continues to return 0 benchmark items.

### Supporting evidence
- Per-source ingestion history with timestamps and error codes; quarantine records; alert record.
- Benchmark isolation check: index inventory shows benchmark content only in the evaluation store.

### Business interpretation
Failures are visible and bounded without blocking other sources; evaluation data cannot leak into answers that users rely on as production facts.

### Exception or failure handling
- If all pages of a source fail, the source stays on its previous snapshot (if any) or remains `pending`, with a clear error state.
- If a benchmark inclusion is genuinely required for a controlled test, it needs recorded approval and an explicit marker; the test space is isolated.

### Human approval requirements
Approving an inclusion of benchmark content in a production knowledge base requires recorded approval (APR-03 configuration approval path) and an explicit marker; re-running a failed source ingestion is an operator action recorded in the audit log.
