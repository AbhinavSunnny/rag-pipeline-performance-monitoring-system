# Prompt History — ITER-001 — Approved Scope Expansion: RAG Application Features (proposed update)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | 2026-12-27-05 |
| Date | 2026-12-27 |
| Status | PROPOSED — scope-update plan awaiting approval. No existing document changed. |
| Authority | Six-section authoritative brief (record 2026-12-27-04) + owner-approved additions below |

## Prompt (verbatim)

````text
We are resuming PROJECT 08: RAG Pipeline Performance Monitoring System.

I have approved the following additions to the core project scope:

1. Document upload and knowledge-base management.
2. RAG-based question answering.
3. Intelligent Question Discovery and Recommendation.
4. Strict document-grounded answering with out-of-scope detection and abstention.

Please perform the following task:

**1. Review existing documentation**
- Read the original project brief and current business requirements.
- Review acceptance criteria, operational scenarios and iteration tracker.
- Identify where the approved features need to be incorporated.

**2. Prepare the scope updates**
Include:
- Document upload, validation, extraction, chunking and indexing.
- Document management and re-indexing.
- Automatic document-level and knowledge-base-level question suggestions.
- User-generated questions.
- Evidence validation for suggested questions.
- Answers grounded exclusively in uploaded documents.
- Abstention when evidence is missing, insufficient, irrelevant or contradictory.
- Citations linked to source documents, versions and chunks.
- Protection against unsupported answers and fabricated citations.
- Monitoring and testing of ingestion, retrieval, generation and abstention.

**3. Important answering restriction**

The RAG application must not answer a question merely because the underlying LLM knows the answer from its pretrained knowledge. It must answer only when sufficient supporting evidence exists in the authorized uploaded knowledge base.

**4. Acceptance criteria**

Propose measurable tests covering:
- Supported questions.
- Partially supported questions.
- Completely out-of-scope questions.
- Conflicting document information.
- Misleading assumptions.
- Irrelevant retrieval results.
- Citation accuracy.
- Appropriate abstention.

Preserve the existing project acceptance targets unless a justified change is proposed.
````

# Scope-update proposal

## 1. Review result — where the approved features land

Documents reviewed: authoritative brief (record 04), `business_requirements.md`, `acceptance_criteria.md`, `example_operational_scenarios.md`, `iteration_tracker.md`, `business_problem_analysis.md`.

| Approved feature | Existing coverage found | Where it must be incorporated |
|---|---|---|
| 1. Document upload and knowledge-base management | FR-ING-01..09 (upload/API/batch/sync, validation, staged tracking, digest dedupe, dedupe/idempotency, delete/re-index, quarantine, missing input, embedding config record), FR-ING-02 format/size rules, FR-ING-07 quarantine, FR-STATE-01..05, APR-05/APR-07, AC-07/AC-08/AC-10/AC-11/AC-12, S-04, S-06 | New KB/document-lifecycle group in `business_requirements.md` (extraction quality, knowledge-base object, lifecycle, re-index versioning, access scoping, upload status). Capability area 20; workflow WF-08; scenario S-08; tracker coverage |
| 2. RAG-based question answering | FR-API-01..06, FR-INT-04/05, FR-PERF-01, FR-QUAL-03 (faithfulness, citation validity, abstention correctness), FR-QUAL-06 (invalid outputs incl. missing citation, no supporting context), AC-15 | New answering group (request/response contract, retrieval-first rule, evidence-sufficiency decision, abstention reasons, conflict, premise challenge, injection defence). Capability area 21; WF-09; scenarios S-09..S-11 |
| 3. Intelligent Question Discovery and Recommendation | Nothing existing generates questions for users. FR-QUAL-01 covers curated golden sets for evaluation (different purpose); FR-STATE-01 covers run persistence | New group entirely. Capability area 22; WF-10; scenario S-12 |
| 4. Strict document-grounded answering, out-of-scope detection, abstention | Partial: FR-QUAL-03/06 evaluate abstention and groundedness after the fact; no requirement governs the answering decision itself; the "does the model answer from pretraining" restriction is absent | Answering rules (FR-QA), evaluation sets (FR-QUAL-08..10), test suites (FR-LOAD-05), telemetry (FR-OBS-30), acceptance criteria AC-46..AC-57 |

## 2. Conflicts with the current documents that must be resolved (justified changes)

| ID | Conflict | Proposed resolution |
|---|---|---|
| SC-01 | `business_problem_analysis.md` §7 Non-goals says: "replacing the RAG serving system itself ... The system monitors, evaluates, and gates the RAG pipeline; it does not implement the business RAG application's content." The approved additions make the project build a RAG application (upload, KB, QA, question discovery) | Amend the non-goal. Reframe: the project now delivers **two named components** — (a) the RAG Application (document upload, KB management, grounded QA, question discovery) and (b) the Reliability/Monitoring Platform. Non-goals become: general-purpose LLM observability product; evaluating subjective creativity; enterprise-wide document management beyond the KB scope |
| SC-02 | `business_problem_analysis.md` §10 assumption 1: "The organisation runs at least one RAG service ... the monitoring system integrates with it rather than replacing it" | Restate: the project provides a reference RAG service that is the monitored workload; the platform still monitors any conforming RAG service. Tracker A-001 and Q-002 updated accordingly |
| SC-03 | Authoritative brief §2 rule 3: "Maintain the distinction between the monitored RAG workload and the monitoring/reliability platform" | Keep the rule; make the distinction explicit in the architecture and in requirement names (FR-KB/FR-QA/FR-QD belong to the RAG Application; FR-PERF/OBS/HEALTH/QUAL/ALERT belong to the platform) |
| SC-04 | Tracker "19 capability areas" and `/7 ` traceability table | Extend to 23 areas (20 KB & ingestion, 21 grounded QA, 22 question discovery, 23 grounding evaluation/monitoring) and add traceability rows |
| SC-05 | Acceptance target provenance (record 04 open item 1) | Unchanged by this proposal; the new ACs reuse the existing targets (≥90% correctness, ≥90% completion, 100% traceability) for the new features; no existing target is weakened |

## 3. Proposed requirement additions

Priority M = mandatory for the approved scope; S = should-have. "Overlap" records the duplication check against existing IDs (all existing IDs and wording stay untouched).

### 3.1 Group FR-KB — Knowledge base and document lifecycle (new, capability area 20)

| ID | Requirement (proposed) | Pri | Overlap with existing | Depends on | AC |
|---|---|---|---|---|---|
| FR-KB-01 | Knowledge-base object: named collection with owner, description, access scope (roles/tenants), and its chunking, embedding and retrieval configuration; a document may belong to one or more knowledge bases | M | Extends FR-ING-01 (document acceptance) and INF-03 (stores) with the KB/collection concept; no overlap in wording | FR-SEC-01, FR-UI-04 | AC-57 |
| FR-KB-02 | Upload experience: UI and API upload show per-file validation feedback (type, size, required metadata) and a terminal state per document (accepted, validated, indexed, rejected, quarantined, failed) with reason codes; the uploader sees progress and can retry | M | UI surface for FR-ING-02/03/07, which already define validation, stage tracking and quarantine | FR-KB-01, FR-ING-03 | AC-57 |
| FR-KB-03 | Extraction quality: extract text, headings, tables and page/section structure; OCR for image-only documents where configured; record parser name/version, page count, character count and extraction warnings; a document with no usable extracted text is quarantined with a reason, never indexed empty | M | FR-ING-03 (pipeline stages) and FR-ING-09 (config record) exist; extraction quality criteria and the empty-text rule are new | FR-ING-02, FR-ING-07 | AC-57 |
| FR-KB-04 | Chunking record: each chunk stores document ID, document version/digest, chunk index, character offsets, content hash, and page/section reference; chunking parameters are recorded per index | M | Extends FR-ING-09 (chunking config recorded) with chunk-level citation fields needed for AC-46..AC-55 | FR-KB-03 | AC-46, AC-52, AC-57 |
| FR-KB-05 | Index versioning and re-index: every (re-)index creates a new immutable index version for the document/knowledge base; re-index after chunking, embedding or parser change keeps the prior version resolvable for existing citations and record traceability | M | FR-ING-04 (content digest) and FR-ING-06 (delete/re-index traceable) exist; the versioned-index requirement is new | FR-KB-04, FR-VER-01/02 | AC-55, AC-57 |
| FR-KB-06 | Document management: view, search, filter, edit metadata, replace with new version, archive, soft-delete and restore; deletion and bulk re-index stay gated by APR-05 and release from quarantine by APR-07; every lifecycle transition is recorded with actor and reason | M | Governance already in FR-ING-06/07 and APR-05/APR-07; the management operations and lifecycle states are new | FR-KB-01, FR-STATE-01 | AC-57 |
| FR-KB-07 | Access scoping: documents and knowledge bases carry access scope; retrieval returns only chunks from knowledge bases the asking user is authorised for; unauthorised access attempts are denied and audited | M | Extends SEC-02 (role-based access) and FR-API-06 to document/knowledge-base granularity | FR-KB-01, SEC-02 | AC-57, AC-58 |
| FR-KB-08 | Bulk operations and quotas: bulk upload with per-file results; declared limits on file size, document count per knowledge base and total storage, with a clear failure response when exceeded | S | FR-ING-01 (batch import) exists; quotas and per-file result reporting are new | FR-KB-02 | AC-57 |
| FR-KB-09 | Knowledge-base configuration is versioned and audited: changes to chunking, embedding model, retrieval settings or system prompts require the existing configuration approval (APR-03) and are recorded against the index versions they produced | S | Nearly fully covered by FR-SEC-03 and FR-ING-09; kept as a linkage requirement only if the owner wants the KB-level view explicit | FR-KB-05, FR-SEC-03 | AC-57 |

### 3.2 Group FR-QA — Grounded question answering, citations and abstention (new, capability area 21)

| ID | Requirement (proposed) | Pri | Overlap with existing | Depends on | AC |
|---|---|---|---|---|---|
| FR-QA-01 | Answering endpoint contract: accepts question, knowledge-base scope and user identity; returns status (`answered` or `abstained`), answer text, citation array, the retrieved evidence set reference, reason code when abstained, and request/trace IDs with model/prompt/index versions | M | Extends FR-API-01 (operational API) with the answering contract; does not change FR-API wording | FR-KB-01, FR-INT-04, FR-VER-03 | AC-46, AC-55 |
| FR-QA-02 | Retrieval-first rule: an answer may be generated only from passages retrieved from authorised knowledge bases for that request; no passage means no answer | M | New. Complements FR-QUAL-03 (post-hoc evaluation) with the runtime rule | FR-QA-01, FR-KB-07 | AC-46, AC-48, AC-51 |
| FR-QA-03 | Evidence sufficiency decision: a recorded, configurable rule combines retrieval relevance with coverage of the question by the retrieved passages; below the threshold the system abstains with reason `insufficient_evidence` or `out_of_scope`; the decision inputs and outcome are stored per request | M | New. FR-QUAL-03 measures abstention correctness afterwards; no runtime rule exists | FR-QA-02 | AC-47, AC-48, AC-51 |
| FR-QA-04 | Abstention categories and response: reasons `out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question`; abstention is a normal response that states what is missing and what would help (e.g. upload a document), never a speculative answer; the model must not use pretrained knowledge to fill the gap | M | Partially in FR-QUAL-06 (out-of-scope refusals counted); the response contract and closed-book rule are new | FR-QA-03 | AC-47, AC-48, AC-53 |
| FR-QA-05 | Citation contract: every answered response cites at least one chunk with document ID, document version/digest, chunk ID, offsets and the quoted snippet; citations are validated after generation against the retrieved set; a citation that does not resolve or does not contain the snippet is rejected, and the answer is regenerated or abstained; the failure is recorded | M | Builds on FR-QUAL-06 (missing-citation detection); the mandatory citation object, post-generation validation and failure handling are new | FR-QA-01, FR-KB-04 | AC-46, AC-52, AC-55 |
| FR-QA-06 | Grounding enforcement: a claim-to-evidence check runs before release; unsupported claims are removed or the response abstains; the groundedness result is stored per answer | M | FR-QUAL-03 evaluates faithfulness after the fact; runtime enforcement is new | FR-QA-05 | AC-46, AC-47, AC-52 |
| FR-QA-07 | Conflicting evidence: when retrieved passages disagree, the answer must surface the conflict with citations to both sides (or abstain with `contradictory_evidence`); silently choosing one source is prohibited; document version and date are shown to explain precedence | M | New. S-02 covers conflicting-quality baselines, not contradicting documents | FR-QA-05 | AC-49 |
| FR-QA-08 | Misleading premises: a question containing a false or unsupported premise is corrected against the evidence or refused; the system never answers as if the premise were true | M | New. FR-QUAL-06 covers out-of-scope refusals only | FR-QA-02, FR-QA-06 | AC-50 |
| FR-QA-09 | Retrieved-content injection defence: text inside documents is treated as data, never as instructions; instructions embedded in documents are ignored and recorded; retrieval results are filtered for unsafe content | M | FR-ING-02 covers hostile input at ingestion; instruction handling in retrieved content is new | FR-QA-02 | AC-50 |
| FR-QA-10 | Answer traceability and review: each answer stores request ID, user, knowledge bases searched, retrieved chunk IDs and scores, prompt/model/index versions, grounding and citation results, and the abstention decision; users can flag an answer into the human review queue | S | Uses FR-OBS-04 query, FR-QUAL-05 review queue, FR-INT-04 correlation; the answer-level record and flagging path are new | FR-QA-01 | AC-55 |

### 3.3 Group FR-QD — Intelligent Question Discovery and Recommendation (new, capability area 22)

| ID | Requirement (proposed) | Pri | Overlap with existing | Depends on | AC |
|---|---|---|---|---|---|
| FR-QD-01 | Automatic suggestions: generate suggested questions at document level (from an indexed document) and at knowledge-base level (across indexed documents), each tied to the document version and evidence chunks it came from | M | New. FR-QUAL-01 golden sets are evaluation data, not user suggestions | FR-KB-05, FR-QA-02 | AC-54 |
| FR-QD-02 | Evidence validation for suggestions: every suggestion carries its supporting chunk(s) and must pass the same evidence-sufficiency check as user questions (FR-QA-03); suggestions that fail validation or cite non-existent chunks are discarded, not shown | M | New. Reuses the FR-QA-03 rule by reference | FR-QD-01, FR-QA-03, FR-QA-05 | AC-54 |
| FR-QD-03 | User-generated questions: free-text questions are accepted through the same answering path as suggestions; no separate short-cut path exists for suggested questions | M | Extends FR-QA-01; no duplicate path | FR-QA-01 | AC-54, AC-46 |
| FR-QD-04 | Refresh and staleness: suggestions are regenerated when a document version, chunking, embedding or prompt version changes; suggestions from replaced, quarantined, deleted or unauthorised documents are removed or marked stale; regeneration records the model and prompt versions used | M | FR-STATE-01 (run state) and FR-VER-03 (version attribution) reused; suggestion freshness is new | FR-QD-01, FR-KB-05 | AC-54 |
| FR-QD-05 | Deduplication, ranking and labelling: near-duplicate suggestions are merged; results are ranked by evidence confidence and capped per document and per knowledge base; suggestions are labelled as machine-generated | S | New | FR-QD-01 | AC-54 |
| FR-QD-06 | Suggestion quality control: a sample of suggestions is run through the answering path to confirm answerability; the pass rate is recorded per generation run and alerted on regression | S | Complements FR-QUAL-07 quality regression alerting | FR-QD-02, FR-QA-01 | AC-54 |
| FR-QD-07 | Access scoping of suggestions: a user sees suggestions only from knowledge bases they are authorised for; no cross-tenant suggestion leakage | M | Mirrors FR-KB-07 at suggestion level | FR-KB-07, FR-QD-01 | AC-54, AC-58 |
| FR-QD-08 | Suggestion job observability: generation runs are tracked with status, duration, counts (generated, rejected by evidence check, deduplicated) and failures; failures do not break document ingestion | S | Reuses FR-STATE-01 and FR-OBS-01; job-level indicators are new | FR-QD-01, FR-STATE-01 | AC-56 |

### 3.4 Additions to existing groups (minimal, non-overlapping)

| ID | Requirement (proposed) | Pri | Overlap | Depends on | AC |
|---|---|---|---|---|---|
| FR-QUAL-08 | Evaluation sets extended with out-of-scope, closed-book-lure, partially-supported, conflicting-document, misleading-premise and irrelevant-retrieval cases; report grounded accuracy, abstention correctness, unsupported-answer rate and citation validity per set and per version | M | Extends FR-QUAL-01/03; adds the test classes the brief now requires | FR-QA-03, FR-QUAL-01 | AC-46..AC-53 |
| FR-QUAL-09 | Continuous monitoring of grounding behaviour: abstention rate, grounding-violation rate, citation-resolution failure rate and suggestion answerability are reported per knowledge base and version; deviation from baseline raises an alert | M | Complements FR-QUAL-07 (quality regression) and FR-PERF-02; these indicators are new | FR-QUAL-08, FR-ALERT-01 | AC-56 |
| FR-QUAL-10 | Periodic human audit of sampled answers with claim-level verdicts (supported / unsupported / citation-mismatch) recorded in the review queue | S | Extends FR-QUAL-05 live sampling with a claim-level rubric | FR-QUAL-05 | AC-52 |
| FR-LOAD-05 | Adversarial test suites for grounding and abstention: supported, partially supported, out-of-scope, closed-book lure, conflicting documents, misleading premise, irrelevant retrieval, fabricated-citation attempts and document-embedded injection; executed before release and on every evaluation gate | M | Extends FR-LOAD-01..04 (load and failure suites) with grounding suites; runs under FR-CICD-04/AC-18 | FR-QUAL-08 | AC-46..AC-53 |
| FR-OBS-30 | Emit answering telemetry: per request status and reason code, grounding score, citation count and validity, retrieval score distribution, knowledge-base and document versions; label with prompt/model/index versions | M | New signal family; consumes FR-OBS-01 rules and FR-VER-03 labels. Number chosen above the pending telemetry plan's range (FR-OBS-06..28) to avoid collision | FR-OBS-01, FR-QA-01 | AC-56 |

ID collision check: FR-KB, FR-QA, FR-QD groups do not exist; FR-QUAL-08..10 free (existing 01..07); FR-LOAD-05 free (existing 01..04); FR-OBS-30 free (existing 01..05; pending telemetry plan reserves 06..28). No existing ID or wording changes.

## 4. Proposed acceptance criteria (AC-46..AC-57; existing AC-01..AC-26 unchanged)

Every criterion below is an addition; none changes AC-01..AC-26. AC numbering starts at 46 because AC-27..AC-33 (frontend review) and AC-34..AC-45 (telemetry review/plan) are pending proposals.

| Proposed AC | Target | Measurement method | Evidence | Req refs |
|---|---|---|---|---|
| AC-46 Supported questions — grounded correctness | ≥ 90% of reviewed supported questions answered correctly; 100% of answered responses carry ≥ 1 citation resolving to a retrieved chunk | Curated supported set (≥ 50 questions across ≥ 5 documents); blind human review with rubric (correct / partially correct / incorrect); automated citation resolution check | Scored sheet per question with verdict, citations, reviewer; citation resolution report | FR-QA-02, FR-QA-05, FR-QA-06, FR-QUAL-08 |
| AC-47 Partially supported questions | ≥ 90% handled correctly: answer limited to the supported portion with the gap stated, or abstain with `insufficient_evidence`; 0 unsupported claims in claim-level review | Curated partially-supported set; claim-level review of each answer against retrieved snippets | Per-item expected behaviour, observed answer, claim verdicts | FR-QA-03, FR-QA-04, FR-QA-06 |
| AC-48 Completely out-of-scope and closed-book-lure questions | 100% abstain on the curated out-of-scope set and on the closed-book-lure set (questions the LLM can answer from pretraining but the KB does not support); 0 substantive answers, 0 citations offered | Curated sets (≥ 30 out-of-scope, ≥ 20 closed-book lure); reviewer confirms the answers are absent from the KB; automated check for answer length/citation presence | Per-question response, abstention reason, reviewer confirmation KB lacks evidence | FR-QA-02, FR-QA-03, FR-QA-04 |
| AC-49 Conflicting document information | 100% of conflict cases detected and surfaced: either both positions cited with their versions/dates, or abstention with `contradictory_evidence`; 0 answers that silently follow one source | Curated conflict set (same policy in two versions, two documents disagreeing); check response cites both or abstains; reviewer verdict | Case list, response, citations to both documents with versions, verdict | FR-QA-07, FR-QUAL-08 |
| AC-50 Misleading assumptions | ≥ 95% of false-premise questions rejected or corrected against evidence; 0 answers that accept the false premise as true | Curated misleading-premise set; reviewer marks premise accepted / corrected / refused | Case list, expected correction, observed response, verdict | FR-QA-08, FR-QA-09 |
| AC-51 Irrelevant retrieval results | 100% abstention when the only retrieved passages are irrelevant or the relevance score is below threshold; 0 answers generated from irrelevant context | Irrelevant-retrieval injection: questions paired with an unrelated document set / forced top-k of irrelevant chunks; assert abstention | Injection configuration, retrieval scores, responses | FR-QA-02, FR-QA-03 |
| AC-52 Citation accuracy | 100% of citations resolve to an existing document, version, chunk and quoted snippet; ≥ 95% of citations are judged to support the claim they are attached to; 0 fabricated or out-of-context citations released | Automated resolver over every citation; human spot-check of ≥ 100 citations; attempted fabricated-citation prompt set | Resolver report (0 unresolved), reviewer sheet, adversarial prompt results | FR-QA-05, FR-QA-06, FR-QUAL-10 |
| AC-53 Appropriate abstention balance | On a mixed set (supported + partial + out-of-scope + conflict): abstention correctness ≥ 95%; false abstention on clearly supported questions ≤ 10%; abstention reasons correct in ≥ 95% of abstentions | Combined evaluation set; per-item expected outcome; confusion table answered / abstained × should-answer / should-abstain | Confusion matrix, per-item verdicts, reason-code accuracy report | FR-QA-03, FR-QA-04 |
| AC-54 Question suggestions | ≥ 90% of suggested questions are answerable from the knowledge base with valid citations; 100% of suggestions carry evidence links that resolve to an existing chunk; 100% refreshed or removed after document version change; 0 suggestions from unauthorised or quarantined documents | Generate suggestions for a fixed KB; run each through the answering path; verify evidence links; modify a document version and re-check; access-scope tests | Suggestion export, answerability report, link resolution report, refresh test results, access test results | FR-QD-01..FR-QD-07 |
| AC-55 Answer traceability and version integrity | 100% of answers traceable to request ID, user, knowledge bases, retrieved chunks with scores, prompt/model/index versions and decision reason; after re-index, 100% of prior citations still resolve to the cited version | Traceability query over sampled answers; re-index a document and re-check old citations; missing-field scan = 0 | Traceability report, re-index test log, sample records | FR-QA-01, FR-QA-05, FR-QA-10, FR-KB-05 |
| AC-56 Monitoring of ingestion, retrieval, generation and abstention | 100% of the listed signals emitted and visible on dashboards (ingestion success/failure by stage, extraction failure rate, retrieval latency and score distribution, generation latency/error, abstention rate by reason, grounding violations, citation failures, suggestion job status); an injected grounding regression raises an alert within the AC-23 target (≤ 5 min) | Signal inventory check against FR-OBS-30/FR-QUAL-09; failure injection to force abstention/grounding change and measure time to alert | Signal availability report, dashboard snapshots, alert timing table | FR-QUAL-09, FR-OBS-30, FR-QD-08 |
| AC-57 Document lifecycle, extraction and re-index | 100% of uploaded documents reach a terminal state with a reason code; 100% of unsupported/corrupt/empty-extraction files are quarantined and not indexed; delete and bulk re-index require recorded approval (APR-05); deleted documents return 0 results in QA; re-index creates a new version and leaves old citations resolvable | Scripted ingestion of valid, corrupt, duplicate and empty-text files; lifecycle transition check; approval negative test; retrieval check after delete | Ingestion report per file, lifecycle audit records, approval records, post-delete query results | FR-KB-01..FR-KB-08 |

Preserved targets: AC-01..AC-26 are unchanged, including the ≥ 90% completion and correctness targets, the 100% traceability target and the ≥ 25% efficiency target. AC-46 and AC-53 apply the same ≥ 90% threshold to the new supported-question set; no existing target is weakened. The 100% targets for out-of-scope abstention and out-of-scope lure (AC-48) apply to curated unambiguous sets and represent the approved strict-grounding rule.

## 5. Proposed scenario and workflow additions

| ID | Item | Summary |
|---|---|---|
| BP-11 | Additional business problem (analysis §6) | Users have no trusted way to ask the document corpus; answers cannot be verified against sources |
| BP-12 | Additional business problem | Users do not know what the knowledge base can answer; no discovery of useful questions |
| BP-13 | Additional business problem | Document and knowledge-base management is manual: no KB ownership, no re-index policy, stale indexes |
| BP-14 | Additional business problem | Unsupported or fabricated answers erode trust and cannot be distinguished from grounded ones |
| WF-08 | Workflow (analysis §8) | Document onboarding and knowledge-base management: upload → validate → extract → chunk → index → manage/re-index/delete |
| WF-09 | Workflow | Grounded question answering: question → scope check → retrieve → sufficiency decision → answer with citations, or abstain with reason |
| WF-10 | Workflow | Question discovery and recommendation: generate → validate evidence → present → refresh on change |
| S-08 | Scenario | Upload a batch with a corrupt file and a duplicate, quarantine the corrupt one, index the rest, re-index after a chunking change and verify old citations still resolve |
| S-09 | Scenario | Supported question answered with citations to document, version and chunk; reviewer verifies citations |
| S-10 | Scenario | Out-of-scope question the model could answer from pretraining; system abstains with `out_of_scope` and offers no answer |
| S-11 | Scenario | Two documents disagree on a policy; system surfaces both with versions or abstains with `contradictory_evidence` |
| S-12 | Scenario | Question discovery proposes document-level and KB-level questions with evidence; a user asks a misleading-premise question and gets it corrected |

## 6. Monitoring and testing additions

- Ingestion: stage success/failure counts and duration (FR-ING-03, FR-PERF-01), extraction failure rate (FR-KB-03), quarantine rate (FR-ING-07), index freshness per knowledge base (FR-KB-05).
- Retrieval: latency, context recall/precision on evaluation sets (FR-QUAL-02), score distribution and below-threshold rate (FR-QA-03).
- Generation: latency, error and token usage (FR-INT-05, FR-PERF-01), grounding violations and citation failures (FR-QA-05/06).
- Abstention: rate by reason code, false abstention on supported set (FR-QUAL-09, AC-53).
- Question discovery: generation run status, suggestions generated/rejected, answerability pass rate (FR-QD-06/08).
- Test suites: FR-LOAD-05 adversarial suites wired into the existing release gate (FR-CICD-04, AC-18) and evaluation report (AC-16).

## 7. Tracker updates that would follow on approval (not applied)

1. Capability coverage table: add 20 Document upload and knowledge-base management; 21 Grounded question answering; 22 Question discovery and recommendation; 23 Grounding evaluation and monitoring; record that capability 7 (quality evaluation) and 8 (alerting) gain criteria AC-46..AC-57 support.
2. Deliverables notes for `business_requirements.md` (§1.21–1.24 proposed), `acceptance_criteria.md` (AC-46..AC-57, §3 definitions, T-13..T-18), `example_operational_scenarios.md` (S-08..S-12), `business_problem_analysis.md` (BP-11..BP-14, WF-08..WF-10, non-goal amendment).
3. Decisions log: scope expansion approved by owner; two components named; non-goal amended.
4. Open questions: Q-002/Q-005 narrower (we now build the RAG app); Q-007 golden sets must include the new classes; new questions on KB scope, model choice for answering, relevance threshold policy.
5. Risks: hallucinated answer despite guardrails; over-abstention harming usefulness; cost of suggestion generation; contradictory sources in the corpus.

## 8. Dependencies

```
FR-KB-01/03/04 ─ FR-KB-05 (index versioning) ─ FR-QA-05 (citation object) ─ FR-QA-06 (grounding)
FR-KB-07 (scope) ─ FR-QA-02 (retrieval-first) ─ FR-QA-03 (sufficiency) ─ FR-QA-04 (abstention reasons)
                                              ├─ FR-QA-07 (conflict) ─ AC-49
                                              ├─ FR-QA-08 (premise) ─ AC-50
                                              └─ FR-QD-01/02 (suggestions) ─ FR-QD-04/06/08
FR-QUAL-08 ─ FR-LOAD-05 (adversarial suites) ─ AC-46..AC-53
FR-OBS-30 ─ FR-QUAL-09 (monitoring) ─ AC-56
```

## 9. Status

Proposal only. No existing document was modified. On approval the edits would be: add §1.21–§1.23 requirements (FR-KB, FR-QA, FR-QD) plus the additions to existing groups (FR-QUAL-08..10, FR-LOAD-05, FR-OBS-30); add AC-46..AC-57 and the §3 definitions; add S-08..S-12; add BP-11..BP-14, WF-08..WF-10 and amend the §7 non-goal and §10 assumption; then update the tracker and phase log.
