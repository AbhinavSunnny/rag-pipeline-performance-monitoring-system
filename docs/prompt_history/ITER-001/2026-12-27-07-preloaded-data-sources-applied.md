# Prompt History — ITER-001 — Preloaded Data Sources Applied (execution record)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | 2026-12-27-07 |
| Date | 2026-12-27 |
| Status | EXECUTED — requirements and acceptance criteria applied; ITER-001 remains awaiting final approval |
| Basis | Owner approval of the preloaded data-source proposal in record 2026-12-27-06 |

## Prompt (verbatim)

````text
Apply the approved preloaded data-source requirements to PROJECT 08 documentation.

**Approval:** The five initial predefined sources are approved:
1. FastAPI
2. PostgreSQL
3. Docker
4. OpenTelemetry
5. Prometheus

Use the proposal in:
`docs/prompt_history/ITER-001/2026-12-27-06-preloaded-data-sources-review.md`

Instructions:

1. Apply the proposed FR-SRC-01 through FR-SRC-12 requirements.
2. Apply AC-59 through AC-64 to the acceptance criteria.
3. Update the relevant business problem analysis, operational scenarios and iteration tracker.
4. Record the approval and changes in the phase execution log.
5. Preserve all existing requirements, acceptance criteria and previously approved measurable targets.
6. Mark the five sources as the approved initial source set, with version and licence verification still required before ingestion.
7. Keep evaluation datasets separate from production knowledge bases.
8. Update traceability references and run documentation consistency checks.
9. Save the complete execution prompt and outcome in the appropriate ITER-001 prompt-history folder.

**Strict restrictions:**
- Do not download or ingest documentation.
- Do not write application code.
- Do not install dependencies.
- Do not start ITER-002.
- Do not commit or push anything.
- Do not modify unrelated projects or files.
- Do not silently change existing approved requirements.

After execution, report every modified file, new requirement and acceptance criterion, validation results, and remaining open decisions.

ITER-001 must remain awaiting final approval until explicitly approved by the user.
````

## Execution outcome

| File | Change |
|---|---|
| `docs/business_requirements.md` | New §1.24 "Preloaded Data Sources (owner-approved 2026-12-27)" with FR-SRC-01..FR-SRC-12; five approved sources named as the initial source set, each `pending verification`; Operations Console defined as the Streamlit operational UI (FR-API-03, FR-UI-01..04); §7 traceability row for capability 24 |
| `docs/acceptance_criteria.md` | New §2.6 "Preloaded data sources criteria" with AC-59..AC-64; §3 definitions added (preloaded source, snapshot, benchmark/evaluation dataset); §4 test catalogue T-20..T-24; §7 sign-off row for AC-59..AC-64 |
| `docs/business_problem_analysis.md` | BP-15 (no curated technical-documentation corpus); WF-11 (preloaded source onboarding and update) |
| `docs/example_operational_scenarios.md` | S-13 (source onboarding with pinned version and licence verification), S-14 (update with page diff and re-ingestion), S-15 (ingestion failure in the Operations Console; benchmark dataset isolation); index rows added |
| `docs/iteration_tracker.md` | Deliverable notes; capability area 24; decisions D-013/D-014; open question Q-012; change log v0.8; iteration exit criteria updated to 15 business problems and 24 capability areas |
| `docs/phase_execution_log.md` | Entry 004 recording the approval, files changed, consequences and "not done" list |

Not changed: `docs/model_usage_audit.md`, `docs/prompt_history/` earlier records, and the project directory scaffold (no files added outside `docs/`).

### Requirements added (FR-SRC, §1.24)

| ID | Requirement | Pri | AC |
|---|---|---|---|
| FR-SRC-01 | Source registry: source ID, name, publisher/owner, canonical location, pinned version, licence (SPDX ID + reference), allowed-use note, update cadence, target knowledge base, access scope, enabled state; versioned/audited; initial five sources remain `pending verification` until version and licence are verified | M | AC-59 |
| FR-SRC-02 | Version pinning and snapshot: release tag + commit or snapshot date, manifest of pages/documents with digests, run ID; immutable snapshot identified in citations | M | AC-59, AC-61 |
| FR-SRC-03 | Pipeline parity: same validation, extraction, chunking, embedding, indexing, quarantine, dedupe pipeline as uploads | M | AC-60 |
| FR-SRC-04 | Source provenance on documents and chunks: source ID, source version, canonical URL/path + anchor, retrieval timestamp, licence; in metadata and citation object | M | AC-61 |
| FR-SRC-05 | Update/re-ingestion: scheduled or manual check, page-level diff, new snapshot version, prior snapshot retained and citations resolvable, idempotent | M | AC-62 |
| FR-SRC-06 | Unified query path for preloaded and uploaded documents; citations identify source, document, version, chunk | M | AC-61 |
| FR-SRC-07 | Source failure visibility: per-source status view in the Operations Console, last error/last success/next check/retry, alert; failures do not stop other sources | M | AC-63 |
| FR-SRC-08 | Benchmark/evaluation dataset isolation from production knowledge bases; 0 benchmark items in production retrieval; approved inclusion requires recorded approval and marker | M | AC-64 |
| FR-SRC-09 | Preloaded content read-only to users; disable/snapshot replacement requires APR-03 approval and is traceable | S | AC-59 |
| FR-SRC-10 | Licence gate: source enabled only with recorded licence permitting storage and internal use; licence shown; missing/incompatible source disabled | M | AC-59 |
| FR-SRC-11 | Corpus boundary limited to the five named sources and declared versions; additions require approved registry change | S | AC-59 |
| FR-SRC-12 | Source staleness: snapshot age shown; past cadence + tolerance marked stale with reminder/alert | S | AC-63 |

### Acceptance criteria added (AC-59..AC-64)

| ID | Criterion | Target |
|---|---|---|
| AC-59 | Source registry completeness and licence gating | 100% of FR-SRC-01 fields present; 0 sources enabled without a valid licence; 100% registry changes audited; five approved sources appear with verification status |
| AC-60 | Pipeline parity for preloaded sources | 100% pass through all pipeline stages with stage records; corrupt/empty extraction quarantined; 0 documents indexed without validation |
| AC-61 | Unified answering and citation identity | 100% of mixed-KB answers cite source + document + version + chunk; preloaded-only question returns correct source version; 0 out-of-scope citations |
| AC-62 | Update and re-ingestion traceability | 100% of updates create a snapshot with page diff + audit; unchanged re-ingest adds 0 chunks/duplicates; prior citations resolve |
| AC-63 | Source failure visibility and staleness | 100% of injected failures appear in the Console with `failed` state and reason within 5 minutes, alert fires, other sources continue; stale flagged |
| AC-64 | Benchmark and evaluation dataset isolation | 0 benchmark/golden-set items in production retrieval; absent from production indexes; approved inclusion recorded with marker |

### Verification (run 2026-12-27, after all edits)

- AC IDs defined: 45 (AC-01..AC-26, AC-46..AC-64); dangling AC references across all seven files: none.
- FR IDs: 156 total; FR-SRC count: 12; no dangling FR references in the five edited documents (only historical "FR-UI-05..15" narrative references remain in the tracker and earlier log entries, describing unapplied proposals).
- Preserved targets: 8/8 word-for-word unchanged; AC rows with whole-row [preserved] tag: 0.
- Markdown tables: all valid (doc_checks table check ok).
- Counts: BP 15, WF 11, scenarios 15, test catalogue T-01..T-24; line counts: acceptance 232, analysis 315, requirements 428, scenarios 614, tracker 214, model usage audit 130, phase log 222 (2,155 total).
- Restrictions observed: no documentation downloaded or ingested; no application code; no dependency installed; ITER-002 not started; no git commit or push; no files outside `docs/` touched.

### Remaining open decisions

1. Q-012 — exact versions to pin at first ingestion (FastAPI release, PostgreSQL major version, Prometheus release; snapshot dates for Docker and OpenTelemetry), and whether any source is held fixed during evaluation.
2. Version and licence verification for each of the five sources must be recorded in the registry before any ingestion (FR-SRC-01/02/10, AC-59); no verification performed yet, as downloading was out of scope.
3. ITER-001 remains awaiting final project-owner approval; ITER-002 not started.
