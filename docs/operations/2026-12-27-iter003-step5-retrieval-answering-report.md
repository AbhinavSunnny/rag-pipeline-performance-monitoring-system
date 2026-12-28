# ITER-003 Step 5 — Retrieval and Grounded Answering Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 Implementation Phase 1 — **Step 5 only** (scoped retrieval and grounded answering) |
| Document status | **Approved — 2026-12-27** by the project owner: Step 5 accepted (no conditions stated); Step 6 authorised and started only |
| Revision | 0.1 (2026-12-27) — Step 5 migration 0005, hybrid retrieval, deterministic test provider/answering service, citations/claims, raw-content encryption hook, question/answer APIs, tests; **0.2 (2026-12-27) — owner approval recorded; Step 6 started only** |
| Date | 2026-12-27 |
| Approval of prior step | Step 1 approved; Step 2 approved; Step 3 approved; **Step 4 approved 2026-12-27 with explicit deferral of quarantine release and new document-version replacement to Step 7 (open mandatory obligations, not complete)**; Step 5 approved 2026-12-27; Step 6 started only per owner instruction "Approve Step 5 and begin Step 6 only." |
| Basis | ITER-003 plan Step 5; approved data model revision 0.6 (§11 questions/retrieval/answers/claims/citations); approved API contracts revision 0.3 (§3.6, §4.1; FR-QA-01..10, FR-OBS-30, AC-46..AC-53/55/58); Step 4 ingestion/index outputs; Q-001..Q-016 remain open |

> Step 5 only has been implemented. No Step 6 sources/suggestions/evaluation, Step 7 UI, real LLM/embedding provider, production observability stack or ITER-004 work. No new dependencies installed; no Docker pruning/cleanup; no Git operations; no unrelated changes. Q-001..Q-016 remain unresolved; all thresholds in this step are explicitly labelled local test configuration (Q-010), not production defaults.

## 1. Files changed

Created:
- `backend/db/sql/0005_retrieval_answering_schema.sql`, `backend/db/migrations/versions/0005_retrieval_answering_schema.py` — Alembic revision `0005_retrieval_answering_schema` (down_revision `0004_ingestion_schema`):
  - `CREATE EXTENSION IF NOT EXISTS vector`; `chunk_search` table with generated `tsv` and GIN index; `embedding.embedding_vector vector(16)` column and HNSW cosine index;
  - approved data-model tables: `question`, `question_kb_scope`, `retrieval_attempt`, `retrieval_evidence`, `sufficiency_decision`, `answer`, `answer_claim`, `answer_claim_evidence`, `citation`;
  - tenant RLS on all new tables; narrow `rag_app` SELECT/INSERT/UPDATE grants on new tables only.
- `backend/services/embedding.py` — deterministic local test embedding (16-dimensional bag-of-token hashing) and vector literal helper; explicitly not a production embedding model.
- `backend/services/crypto.py` — AES-256-GCM raw-content encryption hook (`RawContentCipher`, `load_raw_content_cipher`); env `SecretStr` or chmod-600 key file, exactly one, >=32 bytes, no default, no key material in errors/logs.
- `backend/services/retrieval.py` — `RetrievalConfig` (required explicit thresholds), `HybridRetriever` using PostgreSQL FTS (`ts_rank_cd`/GIN) + pgvector cosine (`<=>`/HNSW) over active production index versions with tenant/KB/non-deleted/non-quarantined/current-version filters; conflict heuristic; token/coverage helpers.
- `backend/services/answering.py` — `AnsweringService`: scope validation, retrieval attempt/evidence persistence, sufficiency decision (sufficient/insufficient/out_of_scope/conflict/ambiguous), abstention reasons (`out_of_scope`, `insufficient_evidence`, `contradictory_evidence`, `ambiguous_question`), provider adapter (`DeterministicTestProvider` only), premise/injection checks, citation validation/regeneration/abstention, claim grounding/removal, answer/claim/citation/claim-evidence persistence, encrypted raw prompt/response persistence, audit/telemetry hook, idempotent ask, GET trace/answer/claims/citation helpers.
- `backend/api/answering_routes.py` — `POST /api/v1/questions`, `GET /api/v1/questions/{request_id}`, `GET /api/v1/answers/{answer_id}`, `GET /api/v1/answers/{answer_id}/claims`, `GET /api/v1/citations/{citation_id}` with capability/KB-scope checks, idempotency, denied auditing, provider-unavailable 503 mapping (`Retry-After`).
- `tests/unit/test_step5_retrieval_answering_unit.py`
- `tests/integration/test_step5_retrieval_answering.py`

Modified:
- `backend/services/ingestion.py` — Step 4 pipeline now populates `chunk_search` at chunking and `embedding_vector` at embedding (deterministic text-based test vector); local schema enforces 16-dimension test embeddings for the HNSW column.
- `backend/api/app.py` — optional `answering_service` wiring; registers Step 5 routes.
- `rag/config.py` — raw-content encryption key settings (`SecretStr`/file, no defaults).
- `configs/local.env.example` — commented raw-content key placeholders only (no secret).
- `docs/api/openapi-3.1-draft.json` — regenerated with 24 implemented paths (Step 3 + Step 4 + Step 5).
- `tests/integration/test_step2_data_approval_audit.py` — expected migration head `0005_retrieval_answering_schema`.
- `tests/integration/test_step4_ingestion_api.py` — embedding dimensions test fixture changed to 16 to match the local Step 5 HNSW column.
- Reports/tracker/log/plan/README updates (this report; Step 4 report revision 0.2 approval + deferral register; tracker D-041/D-042 and v0.34/v0.35; phase log Entry 027; prompt record `2026-12-27-08-…`).

Unchanged: 0001–0004 SQL/migrations; approved requirements/architecture/data model/API contracts; installed packages/requirements.lock; Step 2/3/4 security controls; Step 4 recorded deferrals/limitations preserved (quarantine release and new document-version replacement remain open mandatory obligations).

## 2. Migration 0005 details

- Adds pgvector extension, `chunk_search` (chunk text + generated `tsvector` + GIN index) and `embedding.embedding_vector vector(16)` with HNSW cosine index.
- Adds approved data-model entities for questions/retrieval/evidence/sufficiency/answer/claims/citations/claim-evidence; `retrieval_attempt.index_version_id` is nullable to represent no-active-index out-of-scope requests where per-document active index versions exist (deviation noted in §7); `answer.model_version_id`/`prompt_version_id` nullable for abstentions.
- RLS enabled on every new table via tenant joins through `question`; fail-closed missing tenant context preserved.
- Only `rag_app` receives SELECT/INSERT/UPDATE grants on new tables; no approval-writer privilege changes. Downgrade removes Step 5 objects only.
- `chunk_search`/`embedding_vector` populate for newly ingested documents; documents ingested before Step 5 would require re-ingestion/re-index to hydrate retrieval columns in an existing local database (fresh tests ingest through the updated pipeline).

## 3. Step 5 implementation

1. **Scoped hybrid retrieval (`RA-RET`):**
   - Runs under authenticated tenant `rag_app` RLS connection; filters production KBs only, active validated production index versions, current document version, non-deleted/non-indexed-lifecycle filtered documents, open-quarantine exclusion, document-KB membership and requested KB scope.
   - Parallel lexical (`chunk_search.tsv`, GIN, `ts_rank_cd`) and vector (`embedding_vector <=>`, HNSW cosine) candidates; configurable fusion (`fusion_alpha`), per-signal thresholds, top-k; records retrieval attempt/evidence with scores and representative top index version.
   - Returns candidate chunk content, doc/version/offsets, source upload block (`source_version_label`), ranks and fused scores; no generation/provider call in retrieval.

2. **Sufficiency decision (`RA-ANS`):**
   - Uses explicit `RetrievalConfig` thresholds snapshot persisted in `sufficiency_decision`; no production threshold defaults (Q-010 test config only).
   - Decision order: `ambiguous_question` (too few tokens) → `out_of_scope` (no candidates or below out-of-scope threshold) → `contradictory_evidence` (conflict heuristic) → `insufficient_evidence` (below sufficiency or coverage threshold) → `sufficient`.
   - Stores attempt/evidence/decision before any generation; abstentions persist `answer` status `abstained` with reason and guidance text (HTTP 200), zero citations, no provider call.

3. **Provider adapter and grounded answering:**
   - `DeterministicTestProvider` is the only provider (no real provider/pretrained fallback); creates labelled model/prompt artifact rows and produces extractive answers only from retrieved passages.
   - Provider unavailable raises typed `ProviderUnavailableError` → API `503 provider_unavailable` with `Retry-After`, no answer row, question/attempt/decision and failure audit persisted.
   - Citation validation checks every citation against retrieved candidate chunk existence, chunk/doc/version association, bounds and exact snippet slice; invalid citations are regenerated once, then abstained (`insufficient_evidence`) with `citation_validation_failed` audit and no released citation.
   - Claim-to-evidence grounding checks each claim token overlap with cited snippets against `claim_support_min_overlap`; unsupported claims are marked `removed` and omitted from `answer_text`; all-unsupported answers abstain. Groundedness score stored; claim-evidence links persisted.
   - Misleading premise heuristic detects numeric premise contradictions and records `premise_verdict='corrected'` with extractive evidence answer; injection patterns in retrieved chunks set `injection_flagged=true`, treat content as data (extractive provider does not execute instructions), and audit `answer.injection_detected`.
   - Raw prompt/response stored encrypted with AES-256-GCM (`RawContentCipher`) using required env/file key; answer text/claims/citations persisted per data model; encryption hook test/unit verified and ciphertext excludes plaintext question.

4. **Persistence, audit, telemetry hook, APIs:**
   - Persists `question`, `question_kb_scope`, `retrieval_attempt`, `retrieval_evidence`, `sufficiency_decision`, `answer`, `answer_claim`, `answer_claim_evidence`, `citation` in one tenant-scoped transaction; idempotency record reuses stored answer response and rejects payload mismatch (`409 idempotency_conflict`).
   - Audit events: `answer.answered`, `answer.abstained`, `answer.provider_unavailable`, `answer.citation_validation_failed`, `answer.injection_detected`, plus denied-question audit for scope/permission failures; telemetry hook emits status/reason/grounding/citation count/retrieval scores/KB version IDs for FR-OBS-30 signal fields.
   - APIs: `POST /api/v1/questions` (body `question`, `kb_scope`, optional `client_request_id`, `Idempotency-Key`; scope validation `422 unknown_kb`, `403 forbidden_scope`, `422 invalid_scope`, empty question `422 missing_field`); GET question trace, answer, claims, citation resolver; auth capability `ask_question`; KB-scope authorization on reads; cross-tenant reads return 404.
   - Response includes required contract fields: `request_id`, `answer_id`, `trace_id`, `status`, `answer_text`, `citations` (valid resolved fields + upload source block), `evidence_set` (attempt/decision/config/scores/thresholds/chunk ids), `reason_code`, `grounding` (score/conflict/premise/claims checked), `versions` (model/prompt/index/retrieval config), `created_at`.

## 4. Actual verification results

Unit tests (`tests/unit/test_step5_retrieval_answering_unit.py`, 4 tests):
- deterministic test embedding token-overlap similarity/vector literal; retrieval config validation + thresholds snapshot; conflict/premise heuristics; raw-content AES-GCM roundtrip/tamper failure and env/file provisioning (missing/both/weak/permission failures, no secret leakage).

Integration tests (`tests/integration/test_step5_retrieval_answering.py`, 6 tests):
- supported answer: hybrid retrieval → sufficient decision → extractive answer with 30 days → ≥1 citation validated against exact chunk content/offsets/version/source upload marker, supported claims + claim-evidence links, encrypted raw prompt/response ciphertext, audit/telemetry, GET question/answer/claims/citation APIs;
- abstention set: partial coverage `insufficient_evidence`, short question `ambiguous_question`, irrelevant/out-of-scope `out_of_scope`, conflicting numeric evidence `contradictory_evidence` with conflict flag/no citations, misleading numeric premise corrected with evidence value (30 not 90), injection-flagged answer (45 days; PWNED not emitted; audit), unauthorised KB doc not retrieved/cited;
- provider failure: service raises typed error; no answer row; failure audit; API returns `503 provider_unavailable` + `Retry-After`;
- citation-validation failure: fabricated citation regenerated then abstained with no citation rows and failure audit;
- ungrounded claim: unsupported claim marked `removed` and omitted from answer; groundedness <1; supported + removed verdicts persisted;
- API scope/security/idempotency: no token 401, missing capability 403, missing question `missing_field`, empty/evaluation scope `invalid_scope`, unknown KB `unknown_kb`, same-tenant unauthorised KB 403 `forbidden_scope`, cross-tenant KB denied, idempotency replay same answer/no duplicate answer, mutated payload 409 conflict, cross-tenant GET answer 404, unauthenticated GET 401, denied attempts audited.

Final verification run — `scripts/run_checks.sh --integration` run once after last code change:
- ruff check: All checks passed
- ruff format --check: **102 files already formatted**
- mypy: Success — no issues found in **40 source files**
- pytest unit: **22 passed**
- pytest integration: **34 passed** (2 Step 1 + 14 Step 2 + 6 Step 3 + 6 Step 4 + 6 Step 5)
- exit code 0; only the pre-existing Starlette TestClient anyio deprecation warning appeared. No new dependencies installed; no Docker pruning/cleanup; no Git operations.

## 5. AC coverage (provisional synthetic Step 5 subset)

- AC-46 (synthetic supported answer + citation resolution): supported question answered with 30-day evidence and valid citation verified against chunk content; provisional synthetic test, not final provider-bound acceptance.
- AC-47 (partial): partial question abstains `insufficient_evidence`; claim removal/grounding path verified; provisional.
- AC-48 (out-of-scope/closed-book lure): irrelevant/out-of-scope question abstains `out_of_scope` with 0 citations; provisional.
- AC-49 (conflict): conflicting numeric evidence abstains `contradictory_evidence` with conflict flag and no silent choice; provisional.
- AC-50 (misleading premise/injection): numeric false premise corrected to evidence value; document-embedded injection flagged, not followed; provisional.
- AC-51 (irrelevant retrieval): irrelevant question has no candidates after thresholds and abstains with 0 citations; provisional.
- AC-52 (citation accuracy): fabricated citation rejected/regenerated then abstained; valid citations resolve exact chunk/snippet/offset; provisional.
- AC-53 (abstention reason accuracy): reason codes tested across supported/partial/out-of-scope/conflict/ambiguous; mixed-set statistical acceptance deferred to evaluation harness/Step 6/ITER-004.
- AC-55 (traceability/version integrity): question/actor/KB scope/attempt/decision/config scores/chunks/claims/citations/versions/audit persisted; reindex old citation resolution already covered at Step 4 index level; full evaluation deferred.
- AC-58 (access scoping/tenant isolation): API KB-scope checks/denials, RLS-scoped retrieval, unauthorised/cross-tenant/no-capability cases; audit of denied attempts; provisional category-level test only.
- AC-56 monitoring stack is explicitly deferred to ITER-004; Step 5 emits audit/telemetry hook fields only.

## 6. Remaining risks / open items

- **Provider/threshold decisions:** `DeterministicTestProvider` and deterministic hashed bag-of-token embeddings are local test fixtures only; no real LLM/embedding provider, no production thresholds (Q-005/Q-010/Q-011 remain open), no golden-set acceptance. Embedding vector column is fixed `vector(16)` for the local HNSW index; a real provider/dimension requires a migration and re-embedding/re-index.
- **Heuristics are test-provider only:** conflict detection (shared terms differing numbers/negation), misleading-premise numeric check, injection regex and extractive sentence selection are deterministic local heuristics; they are not production semantic reasoning/safety models. Step 6 evaluation/synthetic sets and ITER-004 provider-bound acceptance remain required.
- **Retrieval schema deviation:** per-document active index versions (Step 4) mean a retrieval request across a KB can span multiple index versions; `retrieval_attempt.index_version_id` records the representative top candidate index version (or newest active index if no candidates, nullable if none). `chunk_search`/`embedding_vector` are populated only for newly ingested documents; pre-Step-5 local documents need re-ingestion/re-index to appear in hybrid retrieval.
- **Deferred APIs/features:** raw-content access endpoint/APR-06 grant flow (`GET /answers/{id}/raw`), answer flags (`POST /answers/{id}/flags`), claim reviews, quality-review sample/verdict endpoints, evaluation records, suggestion ask path and full telemetry/monitoring are not implemented in Step 5 (later steps/ITER-004); answer_text/claims/citations remain stored per data model while raw prompt/response are encrypted with a required key (no unencrypted raw fallback).
- **Step 4 deferrals preserved:** `POST /quarantine/{id}/release` and `POST /documents/{doc_id}/versions` remain open mandatory FR/API obligations deferred to Step 7 (FR-ING-07/FR-KB-06/APR-07/API §3.3); single-document re-index only; delete/bulk re-index approval workflow not implemented; Celery task configuration remains unit-tested with no live worker/Valkey broker integration test; parser stdlib deviation persists.
- **Open questions:** Q-001..Q-016 remain unresolved; test values (retrieval thresholds/configuration, test provider, raw-content test key) are not production policy.

## 7. Boundary and status

- **Done:** Step 5 migration 0005; hybrid FTS+pgvector retrieval; explicit thresholded sufficiency decisions; deterministic test provider; grounded citations validation/regeneration; claim grounding/removal; conflict/premise/injection test handling; abstention reasons; encrypted raw-content hook; idempotent question/answer/claims/citation APIs; audit/telemetry hook; synthetic fixture tests.
- **Not done:** Step 6 fixture sources/suggestions/evaluation harness (implemented separately after approval); Step 7 Streamlit UI + deferred Step 4 APIs (`quarantine release`, replacement version upload) and raw-content access/flags/reviews; real providers/golden sets/production monitoring; Step 4 recorded reindex/delete/bulk-reindex/Celery limitations remain unchanged.
- **Status:** Steps 1–4 approved (Step 4 with explicit deferrals); **Step 5 approved/completed 2026-12-27**; Step 6 implemented and awaiting owner review; Step 7 not authorised. Q-001..Q-016 remain unresolved.
