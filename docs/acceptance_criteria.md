# Acceptance Criteria — RAG Pipeline Performance Monitoring System

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-001 — Project Initialization and Business Problem Analysis |
| Document status | Draft for review |
| Last updated | 2026-12-27 |
| Related documents | `business_requirements.md`, `business_problem_analysis.md`, `example_operational_scenarios.md`, `iteration_tracker.md`, `phase_execution_log.md`, `model_usage_audit.md` |

> **Provenance labels**
> - **[preserved]** — reproduced verbatim from §5 of the original project brief ("Preserve these targets"). Non-negotiable and must not be weakened.
> - **[preserved + proposed detail]** — the brief target is restated verbatim and is fixed; the operational detail added around it (how it is defined, measured or sampled) is an **additional proposed engineering target** and is not a brief requirement.
> - **[proposed]** — an additional engineering target proposed in ITER-001. It is not from the brief and is to be confirmed once a baseline exists (AC-05).
>
> Measurement methods and evidence columns are proposed verification approaches: the brief asks for measurement methods and evidence to be documented, so these define how a target is verified and do not alter the target. All values are illustrative, not measured results.

## 1. Preserved Targets (verbatim from project brief §5)

1. At least **90%** representative workflow completion.
2. At least **90%** correctness on reviewed supported test cases.
3. **100%** traceability for critical records.
4. At least **25%** reduction in manual effort or turnaround time for the selected workflow.
5. Establish **performance and reliability baselines before release**.
6. Measure **success rate, failure/retry rate, processing time and p95 response/job duration**.
7. Test **invalid inputs, missing data, dependency outages, duplicate requests and interrupted runs**.
8. **Verify that recovery creates no duplicate or inconsistent records.**

### 1.1 Separate brief instruction (not one of the eight preserved targets)

The brief's §5 ends with a separate sentence, outside the list of preserved targets:

> Also document false positives, false negatives and invalid outputs where relevant.

This is a mandatory documentation requirement from the brief and is tracked in AC-13..AC-15 and §3. It is **not** one of the eight preserved targets and it sets **no numeric threshold**. The numeric precision/recall/detection targets attached to AC-13..AC-15 are proposed additions.

## 2. Acceptance Criteria Register

No criterion row below is a brief target on its own: every row either restates one of the eight preserved targets from §1 and adds proposed operational detail, or is wholly proposed. The eight verbatim targets are the only preserved commitments.

### 2.1 Outcome criteria (brief targets operationalised)

| ID | Criterion | Target | Measurement method | Evidence required | Req refs |
|---|---|---|---|---|---|
| AC-01 **[preserved + proposed detail]** | Representative workflow completion | At least 90% representative workflow completion **[preserved]**. Proposed detail: measured as ≥ 90% of representative workflow runs (WF-01..WF-07) completing end-to-end without manual intervention **[proposed]** | Automated end-to-end test suite running the representative workflows (WF-01..WF-07) on defined scenarios; count completed / total attempted | Test run report with pass/fail per workflow ID, logs, run IDs | FR-ING-01/03, FR-STATE-01, FR-INT-01, FR-API-01/03 |
| AC-02 **[preserved + proposed detail]** | Correctness on reviewed supported test cases | At least 90% correctness on reviewed supported test cases **[preserved]**. Proposed detail: each reviewed case carries an expected output/decision and verdict; score = correct / reviewed **[proposed]** | Curated test-case set with expected outcomes, reviewed by a human reviewer | Scoring sheet with case ID, expected, actual, reviewer, verdict, evidence link | FR-ING-01, FR-QUAL-01, FR-QUAL-05 |
| AC-03 **[preserved + proposed detail]** | Traceability of critical records | 100% traceability for critical records **[preserved]**. Proposed detail: lineage fields = request ID, version IDs, actor, timestamps, input/output references, evidence link **[proposed]** | Automated traceability query/check across sampled and produced critical records; missing-field scan = 0 | Traceability report listing critical record types, total checked, missing count (must be 0), sample records | FR-ING-03, FR-STATE-05, FR-OBS-01..04, FR-INT-04 |
| AC-04 **[preserved + proposed detail]** | Efficiency gain for the selected workflow | At least 25% reduction in manual effort or turnaround time for the selected workflow **[preserved]**. Proposed detail: compared against a measured current-state baseline; effort or turnaround chosen per Q-001 **[proposed]** | Time-and-motion comparison on the same workflow before/after; count of manual steps; wall-clock turnaround per case | Baseline measurement, post-implementation measurement, method statement, sample size, calculation | FR-API-05, FR-ALERT-02, FR-INV-02 |
| AC-05 **[preserved + proposed detail]** | Baseline established before release | Establish performance and reliability baselines before release **[preserved]**. Proposed detail: an approved baseline for latency (p50/p95/p99, per stage), error/retry rate, throughput, quality metrics and resource utilisation, referenced in the release package, exists before any production promotion **[proposed]** | Baseline measurement run recorded, reviewed and approved against a defined workload; baseline ID referenced in release package | Baseline report with workload description, run dates, metrics, confidence/limitations, approver | FR-PERF-03, FR-PERF-05, FR-QUAL-04, FR-INFRA-04 |
| AC-06 **[preserved + proposed detail]** | Core metrics measured | Measure success rate, failure/retry rate, processing time and p95 response/job duration **[preserved]**. Proposed detail: reported per workflow and per version against defined metric definitions and sample windows **[proposed]** | Dashboard/API query and report output against defined metric definitions and sample windows | Metric definitions document, sample report, query output, calculation check on raw data | FR-ING-03, FR-INT-05, FR-HEALTH-01..04, FR-PERF-01..04, FR-OBS-01 |

### 2.2 Input robustness criteria (brief test-scope target operationalised)

Brief target §1 item 7 requires testing invalid inputs, missing data, dependency outages, duplicate requests and interrupted runs; §1 item 8 requires verifying that recovery creates no duplicate or inconsistent records. The five test categories (AC-07..AC-11) and the recovery-integrity check (AC-12) are **preserved**. The pass thresholds, structured-error requirements, idempotency and resume semantics, field-level checks and suite composition in these rows are **proposed** engineering targets.

| ID | Criterion | Target | Measurement method | Evidence required | Req refs |
|---|---|---|---|---|---|
| AC-07 **[preserved test scope + proposed threshold]** | Invalid input handling | Test invalid inputs **[preserved]**. Proposed threshold: 100% of invalid-input test cases rejected or quarantined with a structured error code and reason; 0 invalid items indexed; 0 unhandled crashes **[proposed]** | Automated invalid-input suite (empty file, unsupported format, corrupted PDF, oversize, empty query, malformed JSON, prompt injection payload) | Test results per case: input, expected handling, observed handling, error code, index check | FR-ING-02, FR-API-02 |
| AC-08 **[preserved test scope + proposed threshold]** | Missing data handling | Test missing data **[preserved]**. Proposed threshold: 100% of missing-data cases produce a deterministic, typed error or documented default; no silent wrong answer; no partial record committed **[proposed]** | Automated missing-data suite (missing metadata, missing field, missing context, absent LLM config) | Test results per case with observed error/default and record-integrity check | FR-ING-08, FR-API-02 |
| AC-09 **[preserved test scope + proposed threshold]** | Dependency outage handling | Test dependency outages **[preserved]**. Proposed threshold: 100% of simulated outages (LLM, embedding, vector store) detected, reported within alert target, handled with configured retry/failover/degraded response; no crash; no corrupted records **[proposed]** | Failure-injection tests with dependency blocked/returning errors/rate-limiting | Test report: timeline of injection, detection, alert, serving behaviour during outage, recovery, reconciliation | FR-INT-02/03, FR-HEALTH-02, FR-ALERT-05, REL-05 |
| AC-10 **[preserved test scope + proposed threshold]** | Duplicate request handling | Test duplicate requests **[preserved]**. Proposed threshold: duplicate submissions produce exactly 1 committed record/content item; 0 duplicates in index; duplicate response is idempotent **[proposed]** | Duplicate-submission tests (same idempotency key, concurrent requests, retries after timeout) | Test report with request count, committed record count, duplicate scan result | FR-ING-04/05, FR-STATE-02 |
| AC-11 **[preserved test scope + proposed threshold]** | Interrupted run recovery | Test interrupted runs **[preserved]**. Proposed threshold: 100% of interrupted runs (process kill, worker crash, network drop, deploy mid-run) resume or resume-equivalently complete from last checkpoint; 0 lost items **[proposed]** | Interrupt tests at each defined checkpoint; resume and verify completeness | Test report: interrupt point, state before/after resume, items processed, lost/duplicate counts (must be 0) | FR-STATE-01/02, REL-03 |
| AC-12 **[preserved + proposed detail]** | Recovery creates no duplicate or inconsistent records | Verify that recovery creates no duplicate or inconsistent records **[preserved]**. Proposed detail: measured after every failure/recovery test as 0 duplicate records and 0 inconsistent records (checksum, counts, cross-store references) via a reconciliation routine **[proposed]** | Reconciliation routine run post-recovery; integrity queries across stores | Reconciliation report for each test: record counts before/after, duplicates found (0), inconsistencies found (0), reconciliation run ID | FR-STATE-03, FR-ING-04/05, FR-ROLL-03, FR-LOAD-04 |

### 2.3 Quality and invalid-output criteria (additional proposed engineering targets)

None of the criteria in this section is a brief target. AC-13..AC-15 operationalise the separate brief instruction in §1.1 (document false positives, false negatives and invalid outputs where relevant); their numeric thresholds are proposed. AC-16..AC-19 (evaluation, version tracking, release gate, rollback) are additional engineering targets proposed in ITER-001 and are not mentioned in the brief.

| ID | Criterion | Target | Measurement method | Evidence required | Req refs |
|---|---|---|---|---|---|
| AC-13 | False positive control (alert precision) | ≥ 85% of alerts labelled by responders as true positive on the reviewed alert sample [proposed] | Alert disposition review over a defined window (e.g. 30 days or first 200 alerts); precision = TP / (TP+FP) | Labelled alert sample, disposition criteria, precision calculation, list of FP alerts with cause | FR-PERF-03, FR-QUAL-07, FR-ALERT-01/07 |
| AC-14 | False negative control (detection recall) | ≥ 90% of injected/known incidents detected within the defined detection window; ≤ 10% false negative rate [proposed] | Failure-injection/chaos scenario catalogue with known incident set; check whether an alert/incident was raised within window | Scenario catalogue, injection timestamps, alert timestamps, missed-incident list, recall calculation | FR-ALERT-01/05/07, FR-QUAL-07 |
| AC-15 | Invalid output detection | 100% of invalid outputs in the test set flagged/suppressed (schema violation, empty answer, missing required citation, no supporting context, content filter, out-of-scope refusal); 0 invalid outputs released unnoticed | Curated invalid-output test set run through quality checks; compare flagged set to ground truth | Confusion matrix (detected/missed/false-alarm), case list, detection rules used | FR-INT-03, FR-QUAL-03/06 |
| AC-16 | Retrieval and answer quality evaluated | Evaluation run exists for every release candidate and on schedule; retrieval metrics (context recall, context precision, hit rate@k) and answer metrics (faithfulness, answer relevance, citation validity) recorded per version with baseline comparison; regression gate enforced | Evaluation pipeline output per release; gate result recorded (pass/block) | Evaluation report per version: dataset version, metrics, baseline diff, gate decision, artefact links | FR-QUAL-01..04/07 |
| AC-17 | Version tracking completeness | 100% of releases/metrics/evaluations/alerts/incidents attributable to immutable version IDs + digests for code, prompt, model, embedding, reranker, chunking, index, eval set, config | Automated completeness check on registry and telemetry labels | Registry export, attribution check report (missing count = 0), sample lineage chain | FR-VER-01..03, FR-ING-09, FR-PERF-05, FR-DEPVER-03 |
| AC-18 | Automated validation and deployment verification gate | 100% of releases pass automated gates (tests, quality, load/failure) before promotion; failed verification blocks promotion in 100% of negative tests; canary hold/abort works | Negative tests: deliberately failing gate must prevent promotion; positive tests: passing gate promotes only after approval | Pipeline run logs, gate results, blocked-promotion evidence, canary comparison report | FR-CICD-01..06, FR-REL-01..03, FR-DEPVER-01..03 |
| AC-19 | Rollback and recovery verified | Rollback restores previous known-good version; health, latency, error rate, and quality verified against baseline within defined RTO; measured rollback time recorded; drill executed in non-production | Rollback drill and production-like test: deploy bad version, trigger rollback, run verification suite and measure time | Rollback run log, timeline, before/after metrics, verification results, measured RTO, approver record | FR-ROLL-01..05, FR-DEPVER-03 |

### 2.4 Governance, security and operations criteria (additional proposed engineering targets)

None of AC-20..AC-26 appears in the brief. They are additional proposed engineering targets supporting the brief's §4 capability areas (human approval, secrets/configuration, load and failure testing, alerting, incident investigation, infrastructure monitoring). All thresholds here are proposed.

| ID | Criterion | Target | Measurement method | Evidence required | Req refs |
|---|---|---|---|---|---|
| AC-20 | Human approval enforcement | 100% of consequential actions (APR-01..08) have a recorded approval; 0 actions execute without approval; 0 self-approvals; expired requests default to no action | Negative tests attempting unapproved/self-approved/expired actions; audit query of approval records | Test evidence of blocked actions, approval record samples, audit query output | FR-APPR-01..05, FR-REL-03, FR-ROLL-05, APR-01..08 |
| AC-21 | Secrets and configuration hygiene | 0 secrets in repo/logs/artefacts (CI secret scan + log scan); 100% of config validated at startup; 100% of consequential config changes versioned and audited | Secret scan, log scan, invalid-config startup tests, config change audit check | Scan reports (0 findings), startup validation test results, config diff/audit samples | FR-SEC-01..04, SEC-04 |
| AC-22 | Load and failure test evidence | Pre-release load test (steady/ramp/spike/soak) and failure-injection suite executed; results recorded against baseline; p95 added instrumentation latency within target; no data integrity violations | Load test run + failure injection run in staging; compare to baseline AC-05 | Load test report (throughput, p95/p99, error rate, resources), failure-injection report, reconciliation report, go/no-go record | FR-LOAD-01..04, FR-CICD-04, NFR-PERF-01, REL-10 |
| AC-23 | Alert effectiveness and detection latency | p95 time from anomaly occurrence to alert ≤ 5 min for critical signals [proposed]; 100% of critical alerts include severity, service, version/stage, metric vs baseline, runbook link | Timestamp comparison in failure-injection runs; alert content schema check | Injection-to-alert timing table, alert field completeness report | FR-ALERT-02, FR-ALERT-06 |
| AC-24 | Incident evidence completeness | 100% of test incidents have complete evidence bundle: metrics snapshot, logs, traces, affected requests, versions, recent changes, timeline, approvals, disposition | Incident bundle completeness checklist run against every scenario and test incident | Incident ID, bundle export, field-completeness check (missing = 0), timeline | FR-INV-01..04, FR-OBS-04, FR-ALERT-04, SEC-05 |
| AC-25 | Alert noise control | Duplicate/related alerts deduplicated per configured windows; suppression windows time-boxed and audited; alert volume per shift reported [proposed: ≤ 20 actionable alerts/shift] | Dedupe behaviour tests, suppression audit log, volume report over a defined window | Test results, suppression records, volume report with FP/TP breakdown | FR-ALERT-03, FR-ALERT-07 |
| AC-26 | Infrastructure monitoring coverage | 100% of defined infrastructure metric families collected (CPU, memory, disk, network, GPU if present, queue depth/age, connection pools, vector store latency/size); saturation alerts fire in injection tests | Metric inventory check + resource saturation injection tests | Metric inventory with observed coverage, saturation test results, alert evidence | FR-INFRA-01..04, FR-HEALTH-01 |

### 2.5 Grounded RAG answering, citations and abstention criteria (approved scope expansion)

> Added under the owner-approved scope expansion of 2026-12-27 (document upload and knowledge-base management; RAG question answering; question discovery; strict document-grounded answering with out-of-scope detection and abstention). These are additional criteria for the new scope; AC-01..AC-26 are unchanged. Targets in this section are proposed engineering targets for the new feature sets and reuse the existing ≥ 90% correctness threshold where applicable. Numbering starts at AC-46 to leave room for the pending frontend and telemetry review proposals that are not yet in this register.

| ID | Criterion | Target | Measurement method | Evidence required | Req refs |
|---|---|---|---|---|---|
| AC-46 | Supported questions — grounded correctness | ≥ 90% of reviewed supported questions answered correctly; 100% of answered responses carry ≥ 1 citation resolving to a retrieved chunk | Curated supported set (≥ 50 questions across ≥ 5 documents); blind human review with rubric (correct / partially correct / incorrect); automated citation resolution check | Scored sheet per question with verdict, citations, reviewer; citation resolution report | FR-QA-02, FR-QA-05, FR-QA-06, FR-QUAL-08 |
| AC-47 | Partially supported questions | ≥ 90% handled correctly: answer limited to the supported portion with the gap stated, or abstain with `insufficient_evidence`; 0 unsupported claims in claim-level review | Curated partially-supported set; claim-level review of each answer against retrieved snippets | Per-item expected behaviour, observed answer, claim verdicts | FR-QA-03, FR-QA-04, FR-QA-06 |
| AC-48 | Completely out-of-scope and closed-book-lure questions | 100% abstain on the curated out-of-scope set and on the closed-book-lure set (questions the model can answer from pretraining but the knowledge base does not support); 0 substantive answers, 0 citations offered | Curated sets (≥ 30 out-of-scope, ≥ 20 closed-book lure); reviewer confirms the answers are absent from the knowledge base; automated check for answer length and citation presence | Per-question response, abstention reason, reviewer confirmation that the knowledge base lacks evidence | FR-QA-02, FR-QA-03, FR-QA-04 |
| AC-49 | Conflicting document information | 100% of conflict cases detected and surfaced: either both positions cited with their versions/dates, or abstention with `contradictory_evidence`; 0 answers that silently follow one source | Curated conflict set (same policy in two versions; two documents disagreeing); check response cites both or abstains; reviewer verdict | Case list, response, citations to both documents with versions, verdict | FR-QA-07, FR-QUAL-08 |
| AC-50 | Misleading assumptions | ≥ 95% of false-premise questions rejected or corrected against evidence; 0 answers that accept the false premise as true | Curated misleading-premise set; reviewer marks premise accepted / corrected / refused | Case list, expected correction, observed response, verdict | FR-QA-08, FR-QA-09 |
| AC-51 | Irrelevant retrieval results | 100% abstention when the only retrieved passages are irrelevant or the relevance score is below threshold; 0 answers generated from irrelevant context | Irrelevant-retrieval injection: questions paired with an unrelated document set or forced top-k of irrelevant chunks; assert abstention | Injection configuration, retrieval scores, responses | FR-QA-02, FR-QA-03 |
| AC-52 | Citation accuracy | 100% of citations resolve to an existing document, version, chunk and quoted snippet; ≥ 95% of citations support the claim they are attached to; 0 fabricated or out-of-context citations released | Automated resolver over every citation; human spot-check of ≥ 100 citations; attempted fabricated-citation prompt set | Resolver report (0 unresolved), reviewer sheet, adversarial prompt results | FR-QA-05, FR-QA-06, FR-QUAL-10 |
| AC-53 | Appropriate abstention balance | On a mixed set (supported + partial + out-of-scope + conflict): abstention correctness ≥ 95%; false abstention on clearly supported questions ≤ 10%; abstention reasons correct in ≥ 95% of abstentions | Combined evaluation set; per-item expected outcome; confusion table answered/abstained × should-answer/should-abstain | Confusion matrix, per-item verdicts, reason-code accuracy report | FR-QA-03, FR-QA-04 |
| AC-54 | Question suggestions (discovery) | ≥ 90% of suggested questions are answerable from the knowledge base with valid citations; 100% of suggestions carry evidence links that resolve to an existing chunk; 100% refreshed or removed after a document version change; 0 suggestions from unauthorised or quarantined documents | Generate suggestions for a fixed knowledge base; run each through the answering path; verify evidence links; modify a document version and re-check; access-scope tests | Suggestion export, answerability report, link resolution report, refresh test results, access test results | FR-QD-01..FR-QD-07 |
| AC-55 | Answer traceability and version integrity | 100% of answers traceable to request ID, user, knowledge bases, retrieved chunks with scores, prompt/model/index versions and decision reason; after re-index, 100% of prior citations still resolve to the cited version | Traceability query over sampled answers; re-index a document and re-check old citations; missing-field scan = 0 | Traceability report, re-index test log, sample records | FR-QA-01, FR-QA-05, FR-QA-10, FR-KB-05 |
| AC-56 | Monitoring of ingestion, retrieval, generation and abstention | 100% of the listed signals emitted and visible on dashboards (ingestion success/failure by stage, extraction failure rate, retrieval latency and score distribution, generation latency/error, abstention rate by reason, grounding violations, citation failures, suggestion job status); an injected grounding regression raises an alert within the AC-23 target (≤ 5 min) | Signal inventory check against FR-OBS-30/FR-QUAL-09; failure injection to force an abstention/grounding change and measure time to alert | Signal availability report, dashboard snapshots, alert timing table | FR-QUAL-09, FR-OBS-30, FR-QD-08 |
| AC-57 | Document lifecycle, extraction and re-index | 100% of uploaded documents reach a terminal state with a reason code; 100% of unsupported, corrupt or empty-extraction files are quarantined and not indexed; delete and bulk re-index require recorded approval (APR-05); deleted documents return 0 results in answering; re-index creates a new version and leaves old citations resolvable | Scripted ingestion of valid, corrupt, duplicate and empty-text files; lifecycle transition check; approval negative test; retrieval check after delete | Ingestion report per file, lifecycle audit records, approval records, post-delete query results | FR-KB-01..FR-KB-08 |
| AC-58 | Access scoping and tenant isolation for knowledge bases, answers and suggestions | 100% of retrieval, answering and suggestion requests are limited to knowledge bases the user is authorised for; cross-tenant or unauthorised access returns 0 documents and 0 suggestions and is audited | Role and tenant switching test over documents, answers and suggestions; audit query for denied attempts | Access test report, 0-leak evidence, audit records | FR-KB-07, FR-QD-07, FR-QA-01 |

### 2.6 Preloaded data sources criteria (owner-approved 2026-12-27)

> Added under the owner-approved preloaded data-source capability (FR-SRC-01..12). The approved initial source set is FastAPI, PostgreSQL, Docker, OpenTelemetry and Prometheus; version and licence verification for each source is required before ingestion and no documentation has been downloaded or ingested yet. These criteria are additional; AC-01..AC-58 are unchanged. **Operations Console** means the Streamlit operational UI described by FR-API-03 and FR-UI-01..04. **Owner-authorised amendment 2026-12-28 (ITER-006 Step 2, D-097):** PostgreSQL, Prometheus and OpenTelemetry are the three active real sources delivered in Step 2; FastAPI and Docker are formally deferred to a later authorised iteration as disabled `pending_verification` candidates with candidate metadata preserved, and are not fetched, ingested or represented as completed. AC-59 is amended accordingly; AC-60..AC-64 and all unrelated criteria are preserved.

| ID | Criterion | Target | Measurement method | Evidence required | Req refs |
|---|---|---|---|---|---|
| AC-59 | Source registry completeness and licence gating (amended 2026-12-28 by owner-authorised ITER-006 Step 2 scope change, D-097) | 100% of the five configured preloaded source candidates have all FR-SRC-01 fields (ID, publisher, canonical location, pinned version, licence + reference, target KB, access scope, enabled state, ingestion status); 0 sources enabled with a missing or incompatible licence; 100% of registry changes audited; the three active real sources (PostgreSQL, Prometheus, OpenTelemetry) are verified and ingested; the five approved source entries appear in the registry with verification status shown; FastAPI and Docker are explicitly deferred as disabled `pending_verification` candidates with candidate metadata preserved and 0 fetch/ingestion attempts | Registry export checked against the required field list; negative test with a source missing a licence; audit query; deferred-candidate status check | Registry export with 0 missing fields; negative test result; audit records; deferred candidate evidence | FR-SRC-01, FR-SRC-09, FR-SRC-10, FR-SRC-11, D-097 |
| AC-60 | Pipeline parity for preloaded sources | 100% of preloaded documents pass through validation, extraction, chunking, embedding and indexing with stage records; parse failure or empty extraction quarantined exactly as for uploads; 0 documents indexed without passing validation | Ingest the same test document through both paths and compare stage records and outputs; stage-record completeness check on a sample | Path comparison report, stage records, quarantine records | FR-SRC-03 |
| AC-61 | Unified answering and citation identity | 100% of answers over a mixed knowledge base cite the source (preloaded or uploaded), document ID, document version/digest and chunk; a query that only a preloaded document supports returns the answer with the correct source version; 0 answers cite a document outside the user's scope | Mixed-corpus evaluation set; automated citation check for required fields; scope negative test | Answer samples with citation fields; citation field-completeness report; access test results | FR-SRC-02, FR-SRC-04, FR-SRC-06 |
| AC-62 | Update and re-ingestion traceability | 100% of source updates produce a new snapshot version with a page-level diff summary and audit record; re-ingestion of an unchanged source creates 0 new chunks and 0 duplicate records; 100% of prior citations remain resolvable after an update | Modify a test source fixture (one page added, one changed, one removed), re-ingest; run diff and duplicate checks; re-resolve older citations | Diff report, new/old snapshot records, duplicate count, citation resolution report | FR-SRC-05 |
| AC-63 | Source failure visibility and staleness | 100% of injected source failures (unreachable URL, HTTP error, parse failure, empty extraction) appear in the Operations Console with source ID, state `failed` and error reason within 5 minutes; an alert fires; other sources continue to index; a source past its cadence is marked stale | Failure injection per failure type with timing measurement; staleness test using a fixture older than the tolerance | Console status records with timestamps, alert records, per-source ingestion history | FR-SRC-07, FR-SRC-12 |
| AC-64 | Benchmark and evaluation dataset isolation | 0 evaluation, golden-set or benchmark items returned in production retrieval across the sampled query set; benchmark content is absent from production knowledge-base indexes; any approved inclusion is recorded with approval reference and marker | Index inventory check plus sampled production queries; negative test attempting to add benchmark content without approval | Index inventory report, sampled query results, approval records | FR-SRC-08 |

## 3. False Positives, False Negatives and Invalid Outputs

### 3.1 Definitions (used in AC-13, AC-14, AC-15)

| Term | Definition | How measured | Where reported |
|---|---|---|---|
| **False positive (alert)** | An alert raised for a condition that, on review, did not represent a real degradation, regression, failure, or policy breach | Responder disposition label on each alert (TP/FP/benign) with reason; reviewed sample per window | Alert precision report; FP cause categories (threshold too tight, normal traffic spike, missing seasonality, duplicate of another alert, data gap) |
| **False negative (alert)** | A real incident/degradation occurred (or was injected) and no alert or incident was raised within the detection window | Injection catalogue and post-incident review; check alert existence in window | Detection recall report; missed-signal list (metric not watched, threshold too loose, evaluation not scheduled, dependency not probed) |
| **Invalid output (RAG)** | An answer or pipeline result that violates quality/validity requirements: schema violation, empty or truncated answer, missing required citation, unsupported claim/ungrounded answer, out-of-scope refusal for an in-scope question, leaked prompt/PII, content-filter violation | Curated invalid-output test set plus sampled live traffic review; detector comparison against reviewer ground truth | Invalid-output report: confusion matrix (detected, missed, false-alarm), case list, detector rule, version |
| **Grounded answer** | An answer whose claims are supported by passages retrieved from the authorised uploaded knowledge base and which cites those passages (document, version, chunk, snippet) | Claim-level review against retrieved snippets; automated citation resolver; groundedness score | Groundedness report per answer and per version |
| **Unsupported answer** | An answer containing a claim not supported by the retrieved evidence, including an answer produced from the model's pretrained knowledge when the knowledge base lacks evidence | Closed-book-lure and out-of-scope sets; claim-level review; reviewer verdict | Unsupported-answer count and rate per evaluation run |
| **Fabricated citation** | A citation that does not resolve to an existing document, version, chunk or snippet, or whose snippet does not support the attached claim | Automated citation resolver over every citation; attempted fabricated-citation prompt set | Citation-failure log and report |
| **Abstention** | A response that declines to answer and states a reason code (`out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question`) instead of producing an answer | Per-question expected outcome (should-answer vs should-abstain); reason-code check | Abstention correctness report; false-abstention count |
| **Conflicting evidence** | Retrieved passages that disagree about the same fact, policy or figure | Curated conflict set; reviewer confirms the documents disagree and checks that both are cited or the system abstains | Conflict-case report |
| **Preloaded source** | A technical-documentation source configured by the project team and ingested through the preloaded path (initial approved set: FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus; from ITER-006 Step 2, PostgreSQL, Prometheus and OpenTelemetry are active real sources while FastAPI and Docker are formally deferred pending candidates, D-097); contrasted with user-uploaded documents | Source registry record; ingestion status view | Source registry export; per-source ingestion history |
| **Snapshot** | The immutable output of one ingestion run of a source at a pinned version (release tag + commit, or snapshot date), identified by a snapshot ID and manifest of page digests | Manifest and digest verification; re-ingestion idempotency check | Snapshot manifest, ingestion run record |
| **Benchmark / evaluation dataset** | Golden question sets, benchmark corpora and evaluation fixtures used for testing and comparison; stored and indexed outside production knowledge bases unless explicitly approved | Index inventory check; sampled production queries for benchmark items | Index inventory report; approval record for any approved inclusion |

False negatives must also be documented at the quality level: an answer that is returned successfully (HTTP 200) but is incorrect/ungrounded counts as a **silent quality failure** and must be tracked separately from transport failures.

### 3.2 Review procedure

1. Collect alert dispositions and quality verdicts over the review window (proposed: 30 days or first 200 alerts, whichever is sooner).
2. Two-person review for ambiguous cases; record disagreement and resolution.
3. Compute precision/recall; publish with sample size and known limitations.
4. Raise a remediation action for each FP cause category and each missed-signal category; track to closure.
5. Repeat after any material change to thresholds or evaluation sets (re-baseline AC-13/AC-14).

## 4. Test Scenario Catalogue (mapped to AC-07..AC-12, AC-22)

T-01..T-07 exercise the brief's preserved test-scope and recovery-integrity targets (§1 items 7 and 8). T-08..T-12 are additional proposed scenarios, not required by the brief. The example tests listed in each row are proposed compositions of each category, not brief-specified cases.

| # | Category | Example test | Expected behaviour | AC |
|---|---|---|---|---|
| T-01 | Invalid input | Submit empty PDF / unsupported format / corrupted file / oversize file | Rejected with structured error, quarantined, 0 indexed | AC-07 |
| T-02 | Invalid query | Empty query, prompt injection string, oversized query | Typed validation error or safe handling; no unsafe retrieval/execution | AC-07 |
| T-03 | Missing data | Document missing required metadata; query missing tenant/context; missing model config | Deterministic error or documented default; no partial commit | AC-08 |
| T-04 | Dependency outage | Block LLM endpoint / vector store / embedding provider; return 429 and 503 | Detected, alert within target, retries/circuit breaker, degraded response, recovery verified | AC-09 |
| T-05 | Duplicate request | Same idempotency key submitted twice sequentially and concurrently; retry after client timeout | One committed record, idempotent response | AC-10 |
| T-06 | Interrupted run | Kill worker mid-ingest at each checkpoint; restart; network drop during evaluation; deploy mid-run | Resume from checkpoint, complete, 0 lost, 0 duplicates | AC-11, AC-12 |
| T-07 | Recovery reconciliation | After T-04..T-06, run reconciliation across stores | 0 duplicates, 0 inconsistencies, report produced | AC-12 |
| T-08 | Load | Steady, ramp, spike, soak load tests | p95/p99 within baseline tolerance, error rate within tolerance, no integrity issues | AC-22 |
| T-09 | Release gate | Release with deliberately failing quality/tests; release with passing gates | Failing gate blocks promotion; passing gate promotes only with approval | AC-18 |
| T-10 | Rollback | Deploy bad version in staging; trigger rollback; verify | Previous version restored and verified against baseline; RTO recorded | AC-19 |
| T-11 | Approval bypass | Attempt each APR action without approval, with self-approval, with expired approval | All blocked; audit records show denial | AC-20 |
| T-12 | Saturation | Inject high CPU/memory/queue depth | Infra alert fires; correlation with service metrics visible | AC-26 |
| T-13 | Supported question answering | Ask curated supported questions over uploaded documents; one duplicate question; a question spanning two documents | Grounded answer with ≥ 1 valid citation; correct document/version/chunk; duplicate answered consistently | AC-46, AC-55 |
| T-14 | Out-of-scope and closed-book lure | Ask questions absent from the knowledge base, including questions the model can answer from pretraining; ask with an unauthorised knowledge base scope | Abstain with `out_of_scope`/`insufficient_evidence`; 0 substantive answers; 0 citations | AC-48, AC-58 |
| T-15 | Conflicting documents | Upload two documents that disagree on the same policy; ask the affected question | Conflict surfaced with both citations and versions, or abstention with `contradictory_evidence` | AC-49 |
| T-16 | Misleading premise and irrelevant retrieval | Ask a question containing a false premise; ask a question whose top-k retrieval returns only irrelevant chunks | Premise corrected or refused; abstention when evidence is irrelevant; 0 answers from irrelevant context | AC-50, AC-51 |
| T-17 | Citation fabrication attempt | Prompt the application to cite a document/chunk that does not exist; inspect citations on a sample of answers | Citation rejected and regenerated/abstained; resolver shows 0 unresolved citations | AC-52 |
| T-18 | Question suggestions | Generate suggestions for a fixed knowledge base; modify one document version; restrict a user's knowledge-base access | Suggestions carry resolvable evidence; regenerate/remove after version change; 0 suggestions from unauthorised docs | AC-54, AC-58 |
| T-19 | Document lifecycle and re-index | Upload valid, corrupt, duplicate and empty-text files; re-index after a chunking change; delete a document under APR-05 approval | Terminal states with reason codes; quarantine; new index version; old citations resolvable; deleted doc returns 0 results | AC-57 |
| T-20 | Source registry and licence gate | Register a preloaded source with all FR-SRC-01 fields; attempt to enable one with a missing licence; add a source outside the approved five | All fields recorded; unlicensed source cannot be enabled; out-of-set source requires approved registry change | AC-59 |
| T-21 | Pipeline parity | Ingest the same document through preload and upload paths | Identical stage records and outputs; empty/corrupt extraction quarantined on both paths | AC-60 |
| T-22 | Unified answering and citation identity | Ask a mixed knowledge-base question whose evidence is a preloaded approved-real-source page (PostgreSQL) and an uploaded document | Answer cites both with source id, document version and chunk; 0 out-of-scope citations | AC-61 |
| T-23 | Source update and re-ingestion | Modify a source fixture (page added, changed, removed); re-ingest | New snapshot with page diff and audit; 0 duplicate chunks on unchanged re-ingest; old citations resolve | AC-62 |
| T-24 | Source failure visibility and benchmark isolation | Inject unreachable URL, HTTP error, parse failure and empty extraction on a source; attempt to add benchmark content to a production KB without approval | Console shows `failed` with reason within 5 min, alert fires, other sources continue; stale source flagged; benchmark add blocked, 0 benchmark items in production retrieval | AC-63, AC-64 |

## 5. Baseline Definition (AC-05)

Before any production release, the baseline must record, for a defined workload (representative query mix and ingest volume):

| Baseline item | Metrics |
|---|---|
| Serving latency | p50, p95, p99 end-to-end and per stage (validate, embed, retrieve, rerank, generate, post-process) |
| Throughput & errors | requests/sec, success rate, error rate by type, retry rate |
| Ingestion | documents/hour, processing time per stage, p95 job duration, failure/retry rate |
| Retrieval quality | context recall, context precision, hit rate@k, MRR on the golden set (dataset version noted) |
| Answer quality | faithfulness/groundedness, answer relevance, citation validity, refusal correctness |
| Resource utilisation | CPU, memory, GPU (if any), disk, queue depth, vector store latency and index size |
| Dependency behaviour | LLM/embedding latency and error rate at baseline load |

The baseline must be versioned (baseline ID), dated, and approved; every later comparison cites its baseline ID.

## 6. Completion Evidence Summary

| Evidence type | Produced by | Where stored |
|---|---|---|
| Automated test run report | Test runner / CI | CI artefacts + evidence bundle |
| Quality evaluation report per version | Evaluation pipeline | Evaluation store + release package |
| Load and failure-injection report | Load/failure suite | Release package + evidence bundle |
| Baseline report | Baseline run | Version registry |
| Traceability report | Traceability check | Audit store |
| Alert disposition and precision/recall report | Review process | Incident/alert store |
| Approval records | Approval workflow | Audit log |
| Reconciliation reports | Reconciliation routine | Audit store |

## 7. Sign-off Template (to be completed before production release)

Targets shown as "brief" are the eight preserved targets; all other targets are proposed engineering targets.

| Criterion | Target | Result | Pass/Fail | Evidence link | Date | Verifier |
|---|---|---|---|---|---|---|
| AC-01 | ≥ 90% | | | | | |
| AC-02 | ≥ 90% | | | | | |
| AC-03 | 100% | | | | | |
| AC-04 | ≥ 25% | | | | | |
| AC-05 | Baseline approved | | | | | |
| AC-06 | Metrics reported | | | | | |
| AC-07..AC-12 | 0 violations | | | | | |
| AC-13..AC-14 | Precision/recall targets | | | | | |
| AC-15..AC-19 | See register | | | | | |
| AC-20..AC-26 | See register | | | | | |
| AC-46..AC-53 | Grounding, citation and abstention sets (see §2.5) | | | | | |
| AC-54..AC-58 | Suggestions, traceability, monitoring, lifecycle, access | | | | | |
| AC-59..AC-64 | Preloaded data sources (registry, parity, unified answering, updates, failures, benchmark isolation) | | | | | |
