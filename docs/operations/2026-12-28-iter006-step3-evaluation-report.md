# ITER-006 Step 3 — Evaluation Datasets, Execution, Final Validation and Closure Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-006 — Data-Source Completion, **Step 3 — Evaluation Datasets and Final Closure** |
| Status | **Executed and verified 2026-12-28 under D-102; APPROVED by owner and ITER-006 CLOSED 2026-12-28 under D-103 as an implementation delivery iteration.** Exit conditions verified for the authorised local-development scope; owner-approved provider/golden-set/threshold evidence remains blocked/pending (Q-005, Q-007, Q-010, Q-011). Owner sign-off recorded in `docs/operations/2026-12-28-iter006-final-project-report.md`. No production promotion. |
| Authority | D-102 (2026-12-28 owner instruction); **D-103 (2026-12-28 owner final sign-off and ITER-006 closure)**; D-085, D-086, D-093..D-101 remain authoritative for Step 2; plan revision 0.4; FR-QUAL-01..10, FR-QA-01..10, FR-SRC-08; AC-02, AC-16, AC-46..AC-53, AC-64 and full 45-AC evidence matrix |
| Environment | Local macOS; project `.venv` Python 3.12; PostgreSQL 17/pgvector + Valkey 8 (`deployment/compose.yaml`, 127.0.0.1:5433/6380, existing volumes preserved); Alembic head `0014_oidc_sessions`; FastAPI backend 127.0.0.1:8010; local dev OIDC test IdP 127.0.0.1:8765; Streamlit frontend 127.0.0.1:8510; separate `rag_eval` database/role in the same local cluster |
| Tenant / KB | `tenant_iter006_dev` / `kb_external_docs_test` (local `rag_dev` only; strict separation from `rag_eval`) |
| Dependencies | None added; `requirements.lock` unchanged (104 pinned); no app code, schema, migration, API or OpenAPI change |
| Evidence | `docs/operations/evidence/ITER-006/step3/step3-evaluation-evidence.json`, `eval-report-eval_*.json`, `app-validation.json`, `app-validation-*.png`, `check-suite-output.log`, `verification-summary.md`; 45-AC matrix `docs/operations/2026-12-28-iter006-step3-ac-evidence-matrix.md` |

## 1. Recovered state (Phase 1)

- ITER-006 Step 2 was already executed and CLOSED 2026-12-28 under D-097..D-101 (three active real sources PostgreSQL 19.0 / Prometheus docs / OpenTelemetry 2026.09; FastAPI and Docker deferred disabled `pending_verification` candidates). Step 2 was **not** repeated.
- Step 2 state re-verified non-destructively in this pass (`step3-evaluation-evidence.json` → `step2_preservation`): 3 snapshots `complete`; recomputed manifest digests equal stored `snapshot.manifest_digest` for all three (PostgreSQL 106 pages, Prometheus 70 pages, OpenTelemetry 200 pages); `snapshot_page` rows = provenance rows = `page_count`; 376 documents / 7,824 chunks unchanged; the three recorded Step 2 citations (`cit_0e8f3afa…`, `cit_8a56b95b…`, `cit_39fd0bcb…`) still resolve to their original document versions and chunks.
- Services were kept running (backend 8010, frontend 8510, IdP 8765) and were not restarted. Existing `.venv`, local `configs/local.env` and object store were reused.

## 2. Scope executed

- **Evaluation dataset integration (Path C):** created two evaluation datasets (kind `fixture`, classification `evaluation`) through the real API in the isolated `rag_eval` database/role, derived only from the three approved ingested real-source corpora. Labels are machine-derived **candidate labels**; they are **not** the owner-approved Q-007 golden set (Q-007 remains open) and no threshold was invented.
- **Evaluation execution and reporting:** executed evaluation runs through `POST /api/v1/evaluations` against an exact production `index_version_id` read-only; verified scores, per-case outcomes, report digests, citation resolution, repeatability, isolation, least-privilege denial and audit records.
- **Final application validation (Phase 4):** live headless Chromium run against the running Streamlit UI/API/OIDC test IdP validating login, dashboard health, KB selection, document upload for all seven supported parser formats plus an unsupported-format negative case, processing/indexing, Document detail states, Ask & Answer with citations, abstention, source traceability, Sources view and Evaluations view.
- **Final testing (Phase 5):** `scripts/run_checks.sh --integration` executed once after the final code changes (new local helper scripts only); see §12.
- **Documentation and closure (Phase 6):** Step 3 report (this file), 45-AC evidence matrix, final project report, plan revision 0.4, tracker/D-102, phase execution log, model usage audit, prompt-history record, README status alignment.

## 3. Local provisioning (no application code change)

`scripts/iter006_step3_local_setup.py` (idempotent, local-only) added two role capabilities to the existing local `tenant_admin` role so the owner-approved development owner can exercise the authorised views/endpoints:

- `run_evaluation` — required by the Evaluations endpoints (`/api/v1/evaluation-datasets`, `/api/v1/evaluations`).
- `manage_quarantine` — required by `GET /api/v1/quarantine`, which the Document detail view calls.

Least privilege preserved: `actor_iter006_ingest` keeps only `manage_kb`, `manage_sources`, `sync_source`; `actor_iter006_viewer` keeps only `ask_question`; both were verified to receive HTTP 403 `insufficient_capability` on evaluation list and run endpoints. Recorded observation: the local capability catalogue created in Step 2 did not include these two capability rows, so the owner's Evaluations and Document detail views failed closed until this local provisioning was added. This is a local seed gap, recorded, no code changed.

## 4. Evaluation datasets created

| Dataset key | dataset_id | Name (version) | Kind / classification | Cases | Digest |
|---|---|---|---|---|---|
| `supported_probes` | `ds_cac7df394ac442df97cd619d3310768d` | ITER-006 Step 3 local evaluation dataset — supported corpus probes (candidate labels; not the Q-007 golden set) (2026-12-28.1) | fixture / evaluation | 12 (4 per source) | `dda094840c4eeebf01ff0b52e0170121347c49f9a55c4c405d4fcd3f9c58f269` |
| `natural_questions` | `ds_29ab6b6f7bec4e9498cf4794435bee1d` | ITER-006 Step 3 local evaluation dataset — natural question probes (candidate labels; not the Q-007 golden set) (2026-12-28.1) | fixture / evaluation | 12 (6 supported, 4 out-of-scope, 2 ambiguous) | `4f0359f4ef53776f0a9845219d5de101de0bd11cda708cba018d1256a75b1765` |

Method (no synthetic corpus): supported probe cases quote an actual chunk sentence from the approved real ingested sources as the question and set `expected_key_passages` to that chunk; candidates were accepted only when a probe question was answered with that chunk as top citation (41 probes attempted, 12 accepted). Natural cases are human-written questions labelled against the real corpus (`expected_key_passages` only where a specific source chunk was identified; out-of-scope questions have no corpus evidence; ambiguous cases are single-token questions). All cases were created through the real API with the owner actor, audited as `evaluation.dataset.created`.

## 5. Evaluation runs and results

Gate thresholds executed: `{"min_outcome_accuracy": 1.0, "min_citation_validity": 1.0, "min_groundedness": 0.9}` — existing local test-fixture values reused verbatim from the ITER-003 Step 6 harness tests; **not** owner-approved Q-010 thresholds. Gate outcomes are harness pass/fail mechanics only and are not claimed as an owner-approved quality gate.

| Run | eval_run_id | gate_id | gate_result | context_recall | context_precision | hit@k | MRR | groundedness | answer_relevance | citation_validity | abstention_reason_accuracy | outcome_accuracy | Duration |
|---|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| supported_probes run 1 | `eval_111ee19e4272438c89b38c63c5677b9d` | `gate_72433f466e5f4975aa69c960dd960784` | pass | 1.0 | 0.2 | 1.0 | 1.0 | 1.0 | 0.871991 | 1.0 | 0.0 (no abstention cases) | 1.0 | 43.25 s |
| natural_questions run 1 | `eval_8dfbc7efea454ee681a299364521e240` | `gate_eced2e2e2a9d4b43aedb1c877c4f4bd7` | fail | 0.333333 | 0.066667 | 0.333333 | 0.333333 | 1.0 | 0.4 | 1.0 | 1.0 | 0.916667 | 43.18 s |
| supported_probes repeat | `eval_32dc6fef88444a1d85a04941c6280859` | `gate_37d48ed81f3b4f3eaeab9ff7ea1aed18` | pass | 1.0 | 0.2 | 1.0 | 1.0 | 1.0 | 0.871991 | 1.0 | 0.0 (no abstention cases) | 1.0 | 46.21 s |

Report digests: `2588bcdce37364723ba001a7135a46b6f726c8e79b65773687c800b4fb87bff5` (run 1), `faaed6b36b13c8c084b421c4de9a11d51a983b16ea117d62176837f436104b4a` (natural), `8dcc172c4742f4511ad816ed07a0daf07094f5550489798348e55ed725ad1c80` (repeat); `GET /api/v1/evaluations/{id}` report digest matched the returned digest for all three, and results count equalled case count (12 each).

Deterministic test-provider interpretation (important scope limit): these numbers characterise the **local deterministic test provider, deterministic hash embeddings and test-fixture retrieval config** (`cfg_retrieval_iter006`), not a production LLM (Q-005/Q-011 unresolved). The supported-probe run confirms harness mechanics and pipeline determinism (retrieved expected chunk 12/12, citations valid 12/12, groundedness 1.0). The natural-question run shows the fixture's known retrieval limitation: only 2 of 6 supported natural questions retrieved the expected chunk (hit@k 0.333) and 1 of 6 abstained with `insufficient_evidence`; context_precision is 0.2 on probes because top_k = 5 with one expected passage. Natural answers had groundedness 1.0 and citation validity 1.0.

### 5.1 Failure and uncertainty handling (natural-question run)

| Case family | Cases | Observed |
|---|---:|---|
| out-of-scope (`oos-01..04`) | 4 | 4/4 abstained, 0 citations, reason `insufficient_evidence` (not `out_of_scope` — candidates scored above the out-of-scope threshold) |
| ambiguous (`amb-01..02`, single-token questions) | 2 | 2/2 abstained `ambiguous_question`, 0 citations |
| supported (`nat-*`) | 6 | 5 answered with valid citations; 1 (`nat-otel-03`) abstained `insufficient_evidence` (false abstention) |
| mixed-set balance | 12 | abstention correctness 6/6; false abstention 1/6 (16.7% > 10% target); reason-code accuracy 6/6 by harness definition (ambiguous reasons exact; out-of-scope reason recorded as a finding) |

## 6. Citation accuracy and source traceability

- All 58 citations attached to the 29 answered cases across the three runs were resolved through `GET /api/v1/citations/{citation_id}`: 58/58 resolved to the cited document version and chunk, `validation_status=valid`, 0 invalid, 0 unresolved, 0 fabricated.
- All 58 citations were `kind=preloaded` resolving to the approved real sources (PostgreSQL 19.0, Prometheus docs commit `2397028e…`, OpenTelemetry 2026.09) with source id, version label, canonical URL and licence propagated by the Step 2 ingestion path.
- Live UI traceability (app validation): an answered question over the uploaded controlled test document returned text containing `ZX-4471`, two valid citations; the UI citation expander displayed the cited uploaded document id; all citations resolved through the API.

## 7. Repeatability

Supported-probe dataset re-run (`eval_111ee…` vs `eval_32dc6…`) produced identical `scores`, identical `gate_result`, identical per-case outcome/reason/citation-valid tuples and identical retrieved chunk lists (`repeatability` block in the evidence JSON). Natural-question run was executed once; its determinism is supported by the supported-probe repeat and by the deterministic provider design.

## 8. `rag_eval` physical and permission isolation

| Check | Result |
|---|---|
| Separate `rag_eval` database exists; evaluation schema absent from main `rag_dev` | true |
| `rag_eval` counts after runs | `evaluation_dataset` 2, `eval_case` 24, `evaluation_run` 3, `eval_case_result` 36, `evaluation_report` 3 |
| Dataset classification | all `evaluation` (forced by service) |
| `rag_app` / `rag_approval_writer` CONNECT on `rag_eval` | false / false |
| `rag_eval` CONNECT on `rag_eval` | true |
| Evaluation-classified knowledge bases / documents in main DB | 0 / 0 |
| Production retrieval marker probe (question referencing the evaluation dataset label) | abstained, 0 citations; evaluation datasets are not linked to production KBs |

## 9. Human approval requirements and authorization

- Owner actor (`tenant_admin`, D-096 role) holds `run_evaluation` after local provisioning and executed the dataset creation and runs; every dataset creation is audited (`evaluation.dataset.created` ×2, outcome `created`) and every run is audited (`evaluation.run.completed` ×3: 2 pass, 1 fail) with dataset/index/model/prompt/scores version ids.
- Viewer and ingestion service actors lack `run_evaluation` and received HTTP 403 `insufficient_capability` on both `GET /api/v1/evaluation-datasets` and `POST /api/v1/evaluations`.
- No approval control was bypassed or relaxed; approval-bound actions from Step 2 (source registry changes, gate binding) and the fail-closed promotion gates are unchanged (existing test suites).

## 10. Performance and reliability evidence

- Evaluation runs completed with 0 HTTP errors: durations 43.25 s, 43.18 s, 46.21 s for 12-case runs (≈3.6 s/case; mean 44.21 s, p95 46.21 s). Local deterministic provider; wall-clock only; no SLO/threshold claimed (Q-003 open). Existing ITER-005 local k6 `/health` baseline evidence is unchanged and not re-run.
- Reliability observation during validation: a Celery **prefork** worker in this environment raised `ValueError: not enough values to unpack (expected 3, got 0)` in `celery.app.trace.fast_trace_task` for queued items (7 UI upload job items remained in `received`). The existing integration tests run workers with `--pool=solo`; a solo worker processed all 7 previously queued items successfully on re-dispatch (all `indexed`, correct parsers, 0 data loss, 0 duplicate documents) and processed subsequent UI uploads end to end. No application code was changed; recorded as a local worker-pool environment limitation.

## 11. Final application validation (Phase 4, live stack)

Evidence: `docs/operations/evidence/ITER-006/step3/app-validation.json` (+ four PNG screenshots). Stack: backend `http://127.0.0.1:8010`, frontend `http://127.0.0.1:8510`, local OIDC test IdP `127.0.0.1:8765`.

| Check | Result |
|---|---|
| Health | `GET /health` `{"status":"ok"}`, `GET /ready` `{"status":"ready"}`, Streamlit `_stcore/health` `ok` |
| OIDC login | Signed in via local test IdP as `actor_iter006_owner` / `tenant_iter006_dev` / `tenant_admin`; session timer visible; callback query params cleared; cookies only `_streamlit_xsrf` (no `rag_session`/`rag_oidc_login`); no token in browser storage |
| Overview | Health/readiness and identity visible |
| Knowledge-base selection | `kb_external_docs_test` and its name rendered in Knowledge Bases |
| Document upload (supported formats) | TXT, MD, HTML, CSV, JSON, DOCX, PDF uploaded through the Streamlit UI form; each indexed through the real pipeline with the expected parser (`stdlib_text`, `markdown_it`, `trafilatura_lxml`, `stdlib_csv`, `stdlib_json`, `python_docx`, `pypdf`); chunk counts 1–2 |
| Upload → processing → indexing | Fresh UI upload probe (`step3-validation` probe round two, `R2-5521`) uploaded in the final run through the UI, dispatched over Valkey to the Celery solo worker, reached `indexed` (`stdlib_text`, 1 chunk); the earlier round-one probe and the seven format uploads were processed the same way (see §10 worker recovery) |
| Negative upload | `step3-payload.exe` → quarantine record `open`, `reason_code=unsupported_format` |
| Document detail | Empty state `Document has no chunks yet.`; ready state shows `Versions and lifecycle`, `indexed` lifecycle, chunks; unknown doc id → API 404 `not_found` rendered as `Document dependency degraded. (not_found)` |
| Ask & Answer | Empty form rendered (no separate empty-state block when KBs exist — recorded as-is); supported question answered containing `ZX-4471`, groundedness 1.0, 2 valid citations, citation expander shows the uploaded document id; out-of-scope question abstained `insufficient_evidence` with 0 citations; no answer/citation from evaluation content |
| Sources view | All five registry entries rendered; API cross-check: PostgreSQL / Prometheus / OpenTelemetry `indexed` enabled with licences; FastAPI / Docker disabled `pending_verification` with null licence |
| Evaluations view | Latest Step 3 run opened (`eval_32dc6f…`); gate result and scores visible |

Observations recorded (no code change): (1) the Document detail view calls `GET /api/v1/quarantine`, requiring `manage_quarantine` — the local tenant_admin seed lacked it (fixed by local provisioning only); (2) HTTP 404 on document detail renders the `dependency_degraded` state block rather than the `error` block; (3) the Ask & Answer view has no visible initial empty-state block when authorised KBs exist; (4) repeated validation attempts created 1 duplicate job item (duplicate no-op) and repeated `unsupported_format` quarantine rows (5 total) in the local dev tenant — all attributed to re-runs of the validation script, no documents duplicated.

## 12. Final test suite (Phase 5)

`bash scripts/run_checks.sh --integration` executed once after the final code/script changes (output: `docs/operations/evidence/ITER-006/step3/check-suite-output.log`). Results are reported in the consolidated final project report (§5) and the verification summary; the suite result is the authoritative final state.

## 13. Acceptance criteria status (Step 3 evidence)

Full 45-row matrix with evidence and exact gaps: `docs/operations/2026-12-28-iter006-step3-ac-evidence-matrix.md`.

| Status | Count | Criteria |
|---|---:|---|
| Verified (automated / executed) | 11 | AC-07, AC-08, AC-10, AC-12, AC-20, AC-21, AC-58, AC-59, AC-60, AC-61, AC-64 |
| Partial | 25 | AC-01, AC-03, AC-06, AC-09, AC-11, AC-15, AC-16, AC-17, AC-18, AC-19, AC-22, AC-24, AC-25, AC-26, AC-46, AC-48, AC-51, AC-52, AC-53, AC-54, AC-55, AC-56, AC-57, AC-62, AC-63 |
| Blocked/pending | 9 | AC-02, AC-04, AC-05, AC-13, AC-14, AC-23, AC-47, AC-49, AC-50 |
| Total | 45 | AC-01..AC-26, AC-46..AC-64 (register unchanged) |

No criterion is claimed passed without executed evidence; human-review, provider/golden-set/threshold, operational-history and production-environment criteria remain partial or blocked/pending.

## 14. Remaining limitations and open owner inputs

- **Q-005 / Q-011** (LLM/embedding/reranker provider, credentials policy, unavailable-provider behaviour) — not supplied: evaluation evidence uses the local deterministic test provider/embeddings only; provider-bound quality evidence remains blocked/pending.
- **Q-007** (golden question set and ground-truth labelling process) — not supplied: the two Step 3 datasets are candidate-labelled local fixtures, not an owner-approved human-reviewed golden set.
- **Q-010** (relevance/sufficiency thresholds and conflict policy) — not supplied: gate thresholds used are the existing harness test-fixture values; no threshold approved.
- **Q-001 / Q-003 / Q-004 / Q-006 / Q-008 / Q-009 / Q-015 / Q-016** remain tracked and unresolved (efficiency baseline, SLOs, redaction/retention/legal-hold, approver policy, monitoring storage, environment scope, retention values, re-auth policy).
- **Deferred sources:** FastAPI and Docker remain disabled `pending_verification` candidates (D-097); documentation-content licences unverified.
- **ITER-005 outstanding obligations carried forward:** hosted CI/SBOM (AC-18/21/22), dependency licence/OSV review, SOPS/age runtime decryption, full staging stack run, external/corporate OIDC verification; ITER-006 Step 1 oversized-upload verification (`file_too_large` with an approved quota) remains outstanding.
- **Local-only scope:** local test IdP, local PostgreSQL/Valkey, deterministic provider/embeddings, test-fixture retrieval/sufficiency config, local capability seed; no staging/production validation; no production promotion.
- **Step 2 partials retained:** AC-62 real-source diff/version replay not performed; AC-63 no live failure injection/staleness cadence under manual-only sync policy.
- **Step 3 local observations:** prefork Celery worker environment failure (§10), local tenant_admin capability seed gap (§3), minor UI state-mapping observations (§11).

## 15. Step 3 exit gate assessment

| Exit condition (plan §2.3) | Status |
|---|---|
| Dataset/golden-set manifest and human-review record | **Partial** — versioned dataset manifests created (digests, evaluation classification, payload objects); human-review record absent because Q-007/dataset inputs were not supplied (no synthetic substitution counted) |
| Isolation tests (no benchmark content in production retrieval/citations; no production-role CONNECT on `rag_eval`) | **Verified** (§8) |
| Evaluation evidence only with Q-005/Q-007/Q-010/Q-011 supplied | **Respected** — local harness evidence executed and labelled as local deterministic test-provider candidate-label evidence; provider-bound gate not claimed |
| All 45 AC evidence records updated with executed evidence or explicit blocked/pending reason | **Verified** (matrix produced) |
| Exit review / consistency checks complete | **Verified** (this report, final project report, tracker, README/runbook consistency notes, suite results) |
| No synthetic substitution counted | **Verified** — real-source corpus datasets; synthetic harness fixtures remain regression-only |
| Owner approves Step 3 and closes ITER-006 or directs continuation | **Approved 2026-12-28 (D-103)** — owner approved Step 3 completion for the authorised local development/testing scope and closed ITER-006 as an implementation delivery iteration; AC status 11/25/9, natural-question gate failure (0.917), Q-005/Q-007/Q-010/Q-011 and all outstanding obligations preserved as open |

## 16. Closure recommendation

Step 3 work authorised by D-102 is executed and its non-owner-dependent exit conditions are verified. **Owner sign-off recorded 2026-12-28 (D-103): Step 3 completion approved for the authorised local development/testing scope and ITER-006 CLOSED as an implementation delivery iteration**, with the recorded limitations and open questions carried into the next authorised work backlog (acceptance criteria 11 verified / 25 partial / 9 blocked-pending; natural-question evaluation gate failure 0.917; Q-001..Q-016 except Q-017; ITER-005 obligations; FastAPI/Docker deferral; Step 1 oversized-upload item). Production promotion remains a separate explicit authorisation and is not requested; no production readiness or complete project acceptance is claimed.
