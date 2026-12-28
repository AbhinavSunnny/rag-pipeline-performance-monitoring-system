# Prompt History — ITER-001 — Preloaded Data Sources (proposed scope addition)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | 2026-12-27-06 |
| Date | 2026-12-27 |
| Status | PROPOSED — review and proposed changes only. No existing document modified. |
| Request | Add a second ingestion path (preloaded sources) alongside user uploads; initial corpus FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus |

## Prompt (verbatim)

````text
PROJECT 08 — ITER-001: Add Preloaded Data Sources

The approved RAG application scope has been applied to the project documentation.

I want to add one more capability before finalizing ITER-001.

The application must support TWO knowledge ingestion paths:

1. Preloaded data sources selected and configured by the project team.
2. User-uploaded documents through the Streamlit UI.

Initial proposed preloaded technical documentation sources:

- FastAPI
- PostgreSQL
- Docker
- OpenTelemetry
- Prometheus

Please review the existing requirements and determine how to incorporate these sources.

Requirements:

1. Each source must have identifiable source metadata, version information, provenance and ingestion status.
2. Preloaded sources must be ingested through the same core processing pipeline where technically appropriate.
3. Users must be able to query authorized preloaded and uploaded documents through the same RAG interface.
4. Citations must identify the actual source and document version.
5. Source updates and re-ingestion must be traceable.
6. Users must not retrieve documents outside their authorized knowledge-base scope.
7. Source ingestion failures must be visible in the Operations Console.
8. Benchmark datasets must remain separate from the production knowledge base unless explicitly approved.

Do not download or ingest the actual documentation yet.

First identify:
- Existing requirements that already cover these capabilities.
- Missing requirements.
- Proposed new requirement IDs and acceptance criteria.
- Whether the proposed five sources are suitable for the initial corpus.
- Any licensing, versioning, storage or maintenance considerations.

Do not modify existing documents until you present the proposed changes.

Preserve all existing requirements and acceptance targets. Do not start ITER-002 or application coding.

Save one prompt-history record under docs/prompt_history/ITER-001/ and report your findings.
````

## Findings

### 1. Existing requirements that already cover the requested capabilities

| Requested capability | Existing coverage | What is already satisfied |
|---|---|---|
| Two ingestion paths (preloaded + UI upload) | FR-ING-01 ("file upload/API submission, batch import, and scheduled source sync"), FR-KB-02 (upload UI/API with per-file feedback), FR-ING-03 (stage tracking) | Both paths are allowed by FR-ING-01; scheduled sync exists as a concept; UI upload has status feedback |
| Source metadata, version, provenance, ingestion status | FR-ING-02 (required metadata incl. source, owner, version/label), FR-ING-03 (stage status/timestamps), FR-KB-01 (KB owner/description), FR-KB-04 (document version/digest per chunk), FR-KB-05 (immutable index versions), FR-VER-01..03 (version registry, digest, attribution), FR-ING-09 (embedding/chunking config per document) | Per-document metadata, version and ingestion state exist; a source-level record (publisher, canonical location, licence, update cadence) does not |
| Same core processing pipeline | FR-ING-01..09 define one pipeline; FR-KB-03 extraction, FR-KB-04 chunking, FR-KB-05 indexing, FR-ING-07 quarantine | Pipeline stages are shared by definition; no clause requires the preloaded path to use them explicitly |
| Same RAG interface for both corpora | FR-QA-01 (question, KB scope, user), FR-QA-02 (retrieval from authorised KBs), FR-KB-07 (access scoping) | A KB can already hold uploaded and preloaded documents together; the answering path is source-agnostic |
| Citations identify source and version | FR-QA-05 (document ID, version/digest, chunk ID, offsets, snippet), FR-KB-04, AC-52, AC-55 | Citations already carry document ID and version; source identity beyond the document ID is not required |
| Update/re-ingestion traceable | FR-ING-04 (content digest), FR-ING-05 (dedupe), FR-ING-06 (re-index lineage), FR-KB-05 (new index version, old version resolvable), FR-STATE-01/05, FR-VER-02 | Versioned re-index and traceability exist; update-diff reporting for an external source is not required |
| Authorisation scoping | FR-KB-07, FR-QD-07, AC-58 (access scoping and tenant isolation), SEC-02 | Scope filtering and negative tests already specified |
| Failures visible in Operations Console | FR-ING-03 (stage errors), FR-ING-07 (quarantine, audited retry), FR-ALERT-01/02/05 (detection, alert content), FR-STATE-04 (dead-letter), FR-API-03 (dashboard views incl. ingestion status), FR-OBS-01..05 | Failures are captured, alerted and queryable; the term "Operations Console" is not defined anywhere in the current documents, and there is no requirement for a source-level status view |
| Benchmark datasets separate from production KB | Nothing explicit. FR-QUAL-01 covers golden question sets (questions, expected answers) and FR-CICD-03 runs evaluations, but no requirement states that evaluation/benchmark datasets must not be indexed into a production knowledge base | **Gap** |

### 2. Missing requirements

| # | Gap | Why it matters |
|---|---|---|
| 1 | Source registry: no object holding source id, publisher/owner, canonical URL or coordinate, pinned version, licence, allowed use, update cadence, target KB, access scope, enabled/disabled state | Without it the five sources cannot be configured, reviewed or audited; FR-VER-01 lists artefacts but not documentation sources |
| 2 | Source-level version pinning and snapshot identity: no requirement to pin a source to a release tag/commit or snapshot date, or to store a manifest of ingested pages with digests | "Which FastAPI version does this answer cite?" would be unanswerable; rolling docs (Docker, OpenTelemetry site) change continuously |
| 3 | Explicit pipeline-parity rule for preloaded ingestion (same validation, extraction, quarantine, dedupe, indexing stages) | Preloaded content could bypass validation or be loaded directly into the index |
| 4 | Provenance fields on documents and citations: source id/name, source version, canonical URL/anchors, retrieval date, licence | FR-QA-05 cites document ID and version only; requirement 1 and 4 of the request need source identity in the citation object |
| 5 | Update detection and diff: scheduled/manual source check, page-level added/changed/removed report, new immutable snapshot, old snapshot retained | Requirement 5; users need to know which document version changed and when; re-ingestion must be idempotent |
| 6 | Licence gate: only sources with a recorded licence permitting storage and internal use are enabled; licence recorded and shown with the source | Licence compliance; all five initial sources are permissively licensed but this must be recorded, not assumed |
| 7 | Source-level failure visibility: a named source status view (pending, ingesting, indexed, failed, stale) with last error, last success and retry action | Requirement 7; FR-API-03 lists "ingestion status" generically but not per-source status, staleness or retry |
| 8 | Benchmark/evaluation dataset isolation: evaluation sets, golden sets and benchmark corpora must be stored and indexed outside production KBs; including them in production requires explicit approval and marking | Requirement 8; prevents golden-set leakage into answers (and the answer-key leak that follows) |
| 9 | Preloaded content is read-only in the UI: users cannot edit or delete preloaded documents; re-ingest/disable requires approval | Users could otherwise alter or delete curated reference content |
| 10 | Definition of "Operations Console" | The term used in the request does not exist in the documents; the operational UI (Streamlit) needs naming and mapping to FR-API-03/FR-UI requirements |

### 3. Proposed requirement additions (new group FR-SRC; no existing ID or wording changed)

New group FR-SRC — Preloaded data sources [capability area 24]. Priority M/S as noted. AC refs point to the proposed ACs in §4.

| Proposed ID | Requirement (proposed wording) | Pri | Overlap / de-duplication | Depends on | AC |
|---|---|---|---|---|---|
| FR-SRC-01 | Source registry: each preloaded source has a record with source ID, name, publisher/owner, canonical location (URL/repository path), pinned version, licence (SPDX ID + reference), allowed-use note, update cadence, target knowledge base, access scope and enabled state; the registry is versioned and its changes audited | M | New. Extends FR-KB-01 (KB object) and FR-VER-01 (artefact registry) without changing them | FR-KB-01, FR-VER-01, FR-SEC-03 | AC-59 |
| FR-SRC-02 | Version pinning and snapshot: each ingestion run records the source version (release tag and commit, or snapshot date where no tag exists), a manifest of ingested pages/documents with content digests, and the run ID; a snapshot is immutable and identified in citations | M | Extends FR-KB-04/FR-KB-05 and FR-VER-02 to the source level | FR-SRC-01 | AC-59, AC-61 |
| FR-SRC-03 | Pipeline parity: preloaded sources are ingested through the same validation, extraction, chunking, embedding, indexing, quarantine and dedupe pipeline used for uploads; any format-specific handling is documented per source and must not bypass validation | M | Makes explicit what FR-ING-01..09 already define for all documents | FR-ING-01..09, FR-KB-03/04 | AC-60 |
| FR-SRC-04 | Source provenance on every document and chunk: source ID, source version, canonical URL or path with anchor where available, retrieval timestamp and licence; exposed in metadata and in the citation object | M | Extends FR-QA-05 (citation contract) with source-level fields | FR-SRC-01, FR-SRC-02, FR-KB-04 | AC-61 |
| FR-SRC-05 | Source update and re-ingestion: scheduled or manually triggered source check; page-level diff (added, changed, removed) recorded; new snapshot version created; prior snapshot retained and old citations resolvable; re-ingestion idempotent (no duplicate chunks) | M | Builds on FR-KB-05 and FR-ING-04/05; diff reporting for external sources is new | FR-SRC-02, FR-SRC-03 | AC-62 |
| FR-SRC-06 | Unified query path: preloaded and uploaded documents in the same knowledge base are retrieved and answered through the same FR-QA path; citations identify the source (preloaded or uploaded), document, version and chunk; no source-specific answering mode | M | Confirms FR-QA-01/02 and FR-KB-07 apply to both; no change to existing wording | FR-QA-01, FR-QA-05, FR-KB-07 | AC-61 |
| FR-SRC-07 | Source ingestion failure visibility: a source status view (pending, ingesting, indexed, failed, stale) and last error, last success, next check and retry control are available in the Operations Console; failures raise an alert and do not stop other sources | M | Uses FR-ING-03, FR-ING-07, FR-STATE-04, FR-ALERT-01 and FR-API-03; per-source status and retry are new | FR-SRC-01, FR-API-03, FR-ALERT-01 | AC-63 |
| FR-SRC-08 | Benchmark and evaluation dataset isolation: evaluation sets, golden sets and benchmark corpora are stored and indexed separately from production knowledge bases; production retrieval returns 0 benchmark items; including any benchmark content in a production knowledge base requires recorded approval and an explicit marker | M | New. FR-QUAL-01 defines golden sets but does not restrict where they are stored or indexed | FR-QUAL-01, FR-KB-07, FR-APPR-01 | AC-64 |
| FR-SRC-09 | Preloaded content is read-only to end users: preloaded documents cannot be edited or deleted through the upload UI; disabling a source or replacing its snapshot requires approval (APR-03) and removes its documents from retrieval with a traceable record | S | Uses FR-KB-06 (document management) and APR-03/APR-05 with a source-level restriction | FR-SRC-01, FR-KB-06, FR-APPR-01 | AC-59 |
| FR-SRC-10 | Licence gate: a source is enabled only when its licence is recorded and permits storage and internal use; the licence reference is shown with the source and in the evidence; a source whose licence is missing or incompatible is disabled and cannot be ingested | M | New. Complements SEC-04 (secrets/redaction) with content-licensing compliance | FR-SRC-01 | AC-59 |
| FR-SRC-11 | Corpus boundary: the initial preloaded corpus is limited to the five named sources and their declared documentation versions; adding another source or a new major version requires an approved registry change | S | New governance rule; uses APR-03 config approval | FR-SRC-01 | AC-59 |
| FR-SRC-12 | Source staleness: the snapshot age of each source is shown; when a source is older than its declared update cadence plus a tolerance, it is marked stale and a reminder/alert is raised | S | New. Complements FR-ALERT-01 and FR-SRC-07 | FR-SRC-01, FR-SRC-05 | AC-63 |

Operations Console definition (proposal, for `business_requirements.md` §1.18 note or §1.21): the Streamlit operational UI described by FR-API-03 and FR-UI-01..04; "Operations Console" is the name used for that UI in the new requirements. No requirement text changes, a definition only.

### 4. Proposed acceptance criteria (AC-59..AC-64; next free numbers after AC-58)

| Proposed AC | Target | Measurement method | Evidence | Req refs |
|---|---|---|---|---|
| AC-59 Source registry completeness and gating | 100% of configured preloaded sources have all FR-SRC-01 fields (ID, publisher, canonical location, pinned version, licence + reference, target KB, access scope, enabled state, ingestion status); 0 sources enabled with a missing or incompatible licence; 100% of registry changes audited | Registry export checked against the required field list; negative test with a source missing a licence; audit query | Registry export with 0 missing fields; negative test result; audit records | FR-SRC-01, FR-SRC-09, FR-SRC-10, FR-SRC-11 |
| AC-60 Pipeline parity for preloaded sources | 100% of preloaded documents pass through validation, extraction, chunking, embedding and indexing with stage records; parse failure or empty extraction quarantined exactly as for uploads; 0 documents indexed without passing validation | Ingest the same test document through both paths and compare stage records and outputs; stage-record completeness check on a sample | Path comparison report, stage records, quarantine records | FR-SRC-03 |
| AC-61 Unified answering and citation identity | 100% of answers over a mixed knowledge base cite the source (preloaded or uploaded), document ID, document version/digest and chunk; a query that only a preloaded document supports returns the answer with the correct source version; 0 answers cite a document outside the user's scope | Mixed-corpus evaluation set; automated citation check for required fields; scope negative test | Answer samples with citation fields; citation field-completeness report; access test results | FR-SRC-02, FR-SRC-04, FR-SRC-06 |
| AC-62 Update and re-ingestion traceability | 100% of source updates produce a new snapshot version with a page-level diff summary and audit record; re-ingestion of an unchanged source creates 0 new chunks and 0 duplicate records; 100% of prior citations remain resolvable after an update | Modify a test source fixture (one page added, one changed, one removed), re-ingest; run diff and duplicate checks; re-resolve older citations | Diff report, new/old snapshot records, duplicate count, citation resolution report | FR-SRC-05 |
| AC-63 Source failure visibility and staleness | 100% of injected source failures (unreachable URL, HTTP error, parse failure, empty extraction) appear in the Operations Console with source ID, state `failed` and error reason within 5 minutes; an alert fires; other sources continue to index; a source past its cadence is marked stale | Failure injection per failure type with timing measurement; staleness test using a fixture older than the tolerance | Console status records with timestamps, alert records, per-source ingestion history | FR-SRC-07, FR-SRC-12 |
| AC-64 Benchmark isolation | 0 evaluation, golden-set or benchmark items returned in production retrieval across the sampled query set; benchmark content is absent from production knowledge-base indexes; any approved inclusion is recorded with approval reference and marker | Index inventory check plus sampled production queries; negative test attempting to add benchmark content without approval | Index inventory report, sampled query results, approval records | FR-SRC-08 |

Existing targets preserved: AC-01..AC-58 unchanged; the new ACs only apply to the preloaded-source capability.

### 5. Suitability of the five proposed sources for the initial corpus

| Source | Suitability | Notes |
|---|---|---|
| FastAPI | Strong fit | Small, stable, well-structured documentation written in Markdown; versioned by release; largely technical Q&A material; low parsing risk |
| PostgreSQL | Strong fit | Large, authoritative, version-pinned documentation (one manual per major version; versioned URLs, e.g. `/docs/<major>/`); HTML/source; largest corpus of the five — pin to one major version for the first ingestion |
| Docker | Good fit | Very large, rolling documentation site; versioned loosely by release notes rather than docs URLs; content changes frequently; requires snapshot-date pinning and page-level update diffs |
| OpenTelemetry | Good fit | Multi-part documentation (concepts, spec, language SDKs) with much of the site under continuous change; needs version pinning by snapshot/commit; avoid ingesting generated API pages and large spec tables if noise is a concern |
| Prometheus | Strong fit | Well-structured, versioned documentation; also pulls Alertmanager and server docs from multiple repositories, so the ingestion manifest must record which repositories/paths were included |

Overall: all five are appropriate for a first technical-documentation corpus and cover the platform's own stack (FastAPI backend, PostgreSQL store, Docker runtime, Prometheus/OpenTelemetry monitoring). Recommendations: start with FastAPI and Prometheus (small, versioned), then PostgreSQL pinned to one major version, then Docker and OpenTelemetry with snapshot-date pinning.

### 6. Licensing, versioning, storage and maintenance considerations

Licensing (record in the registry at ingest per FR-SRC-10; verified from public sources 2026-12-27, to be re-checked against repository LICENSE files at ingestion):
- FastAPI — MIT (framework repository; confirm documentation repository licence at ingest).
- PostgreSQL — PostgreSQL Licence (permissive, BSD/MIT-style).
- Docker — documentation repository `docker/docs` is Apache-2.0; Docker trademarks require that modified content is not presented as official Docker documentation.
- OpenTelemetry — documentation CC-BY-4.0 (attribution required); code in the same repository Apache-2.0. Attribution must be preserved in stored copies; a licence notice field in the citation/evidence is recommended.
- Prometheus — Apache-2.0.
- Retention of the licence text and attribution notice with each snapshot is the safest way to satisfy CC-BY-4.0 and trademark terms. No source in this list is copyleft or non-commercial, so no source is expected to fail the licence gate.

Versioning:
- Pin to release tags where the project publishes them (FastAPI, PostgreSQL, Prometheus); use snapshot date + repository commit for rolling sites (Docker, OpenTelemetry).
- Record both the source version and the ingest run ID in the snapshot; make snapshots immutable (FR-KB-05 already requires immutable index versions).
- Decide per source whether to follow latest or hold a fixed version; a hold avoids citation drift during evaluation.

Storage:
- Store the extracted text plus the manifest (URL, digest, retrieval timestamp, licence) — not necessarily the raw HTML for the whole site. Keep raw or processed source files in `data/raw` and `data/processed` (directories already exist from the scaffold), with the manifest per snapshot.
- Size considerations: PostgreSQL and Docker are the largest corpora; embedding costs scale with chunk count, so scope each source (single major version, exclude changelogs/generated API pages) before the first run.
- Chunk-level provenance needs the canonical URL anchor and page title, not just the document ID.

Maintenance:
- Each source needs a named owner and an update cadence in the registry; a stale source must be visible (FR-SRC-12).
- Re-ingestion cost: rolling sources change often; update checks should diff before re-embedding to avoid full rebuilds.
- Broken links/redirects on source sites require a failure path with quarantine and visibility (FR-SRC-07).
- Licence re-check when a source's licence changes; registry change requires approval (FR-SRC-11).

### 7. Suggested insertion points on approval (no edits yet)

- `business_requirements.md`: new §1.24 FR-SRC-01..12; Operations Console definition near §1.18/§1.21; §7 traceability row for capability 24; §1.21 note that FR-KB applies to both paths.
- `acceptance_criteria.md`: §2.5 or new §2.6 with AC-59..AC-64; §3 definitions for "preloaded source" and "snapshot"; §4 test catalogue T-20..T-23 (source registry and licensing, pipeline parity, update diff/staleness, failure visibility, benchmark isolation); §7 sign-off rows.
- `example_operational_scenarios.md`: S-13 (onboarding a preloaded source with a pinned version and licence), S-14 (source update with diff and re-ingestion), S-15 (source ingestion failure visible in the Operations Console and benchmark isolation).
- `business_problem_analysis.md`: BP-15 (no curated technical-documentation corpus; knowledge gaps), WF-11 (preloaded source onboarding and update).
- `iteration_tracker.md`: capability area 24, decisions, open questions (which versions of the five sources, who owns each source, update cadence), risks.

### 8. Status

Review and proposal only. No existing document was modified; no source documentation was downloaded; no ITER-002 or application code started. Reuses existing IDs and targets unchanged.
