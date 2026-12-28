# 2026-12-28 — ITER-006 plan revised from four steps to exactly three integrated steps

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-006 — Data-Source Completion (plan revision) |
| Record id | 2026-12-28-02 |
| Mode | Planning revision only (no implementation or code changes) |
| Outcome | Revised ITER-006 plan to exactly three integrated steps — Step 1 User Document Upload; Step 2 Real External Data Sources (FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus); Step 3 Evaluation Datasets and Final Closure (including original Step 4 closure activities); no deliverables, security controls, tests or ACs removed; rag_eval isolation and Q-001..Q-016 preserved; tracker updated (revision 0.2, D-080); awaiting owner approval |

## Prompt (verbatim)

`````text
Revise ITER-006 plan from 4 steps to exactly 3 integrated steps:

Step 1 — User Document Upload
Complete end-to-end Streamlit document upload, ingestion, validation, quarantine, version history, retrieval and citation verification using real PostgreSQL/API/browser.

Step 2 — Real External Data Sources
Integrate the five approved sources: FastAPI, PostgreSQL, Docker, OpenTelemetry and Prometheus. Include HTTPS fetching, licence verification, pinned versions, provenance, snapshots, version synchronisation and source-change approvals.

Step 3 — Evaluation Datasets and Final Closure
Acquire owner-approved evaluation datasets, prepare reviewed golden question-answer sets, run evaluation when provider/threshold decisions are approved, update all 45 AC evidence records and perform the final implementation exit review.

Include the original Step 4 closure activities in Step 3. Remove no deliverables, security controls, tests or acceptance criteria.

Preserve rag_eval isolation and Q-001..Q-016 as tracked decisions. Production promotion remains separate.

Update only the ITER-006 plan, tracker and prompt history. Do not start implementation or modify code. Run one focused consistency check. Stop for owner approval.
`````

## Execution outcome

- Revised `docs/iterations/2026-12-28-iter006-data-source-completion-plan.md` to revision 0.2 with exactly three integrated gated steps: Step 1 User Document Upload (end-to-end Streamlit upload, ingestion, validation, quarantine, version history, retrieval and citation verification on real PostgreSQL/API/browser); Step 2 Real External Data Sources (five approved sources FastAPI, PostgreSQL, Docker, OpenTelemetry and Prometheus with HTTPS fetching, licence verification, pinned versions, provenance, snapshots, version synchronisation and source-change approvals); Step 3 Evaluation Datasets and Final Closure (owner-approved datasets, reviewed golden Q&A sets, evaluation only when provider/threshold decisions are approved, all 45 AC evidence records updated, final implementation exit review, plus the original Step 4 closure activities).
- Preserved all deliverables, security controls, tests and the 45-AC register; preserved `rag_eval` isolation controls and Q-001..Q-016 as tracked decisions; production promotion remains separate.
- Updated `docs/iteration_tracker.md` (revision 0.2, Steps 1–3 state, D-080, retained D-066..D-079 and outstanding obligations) and added this prompt-history record.
- Updated only the ITER-006 plan, tracker and prompt history; no code, dependency, README, Git, external fetch, data acquisition or destructive changes; no step started; awaiting owner approval of the revised plan.
