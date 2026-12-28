# ITER-003 — Step 5 approved; Step 6 fixture sources, suggestions and evaluation harness

## User prompt (verbatim)

> Approve Step 5 and begin Step 6 only.

## Context

- Session: `local-71cb372ff501680ccefa6e5504bc907fa1e1337c0204ab92156c9384a2074dc1`
- Date: 2026-12-27 (IST)
- Model/provider: `deepseek-flash` / `deepseek`
- Prior state: Steps 1–4 approved (Step 4 with explicit deferral of quarantine release and new document-version replacement to Step 7); Step 5 complete awaiting owner review; Step 6 not authorised.
- Scope authorised: approve Step 5 and begin Step 6 only. No Step 7 work; no unrelated changes.

## Execution outcome

1. Recorded Step 5 approval/completion in `docs/operations/2026-12-27-iter003-step5-retrieval-answering-report.md` revision 0.2; Step 6 started only.
2. Implemented Step 6:
   - `backend/db/sql/0006_sources_suggestions_evaluation.sql` and `backend/db/migrations/versions/0006_sources_suggestions_evaluation.py` — Alembic revision `0006_sources_eval`: isolated `evaluation` schema + `rag_eval` role/RLS/grants, tenant RLS tables for source status/enablement/access/suggestions/document provenance, role-targeted evaluation gate_result policy, advisory source licence check adjustment allowing stale/failed while enabled.
   - `backend/services/sources.py` — fixture-only source registry/licence gate/path allow-list/snapshot manifest/page diff/status/staleness/failure isolation/versioned document updates/registry change records with approval checks.
   - `backend/services/suggestions.py` — deterministic suggestion generation via answering path, validated evidence links, dedupe, stale refresh, ask.
   - `backend/services/evaluation.py` — isolated datasets/cases/runs/metrics/report/gate_result, gates list/rerun.
   - `backend/api/step6_routes.py` + `backend/api/app.py` wiring; `backend/services/ingestion.py` source page job/version/provenance; `backend/services/{retrieval,answering}.py` preloaded/upload source block citations; `backend/api/context.py` rag_eval role; `rag/config.py` fixture root setting.
   - `tests/unit/test_step6_helpers.py` (2 tests) and `tests/integration/test_step6_sources_suggestions_evaluation.py` (6 tests).
   - OpenAPI draft regenerated: 47 paths.
3. Verification — `scripts/run_checks.sh --integration` exit 0 after last code change: ruff check pass; ruff format check 111 files formatted; mypy 45 source files no issues; pytest unit 24 passed; pytest integration 40 passed (Step 1 2 + Step 2 14 + Step 3 6 + Step 4 6 + Step 5 6 + Step 6 6).
4. Updated Step 6 report (`docs/operations/2026-12-27-iter003-step6-sources-suggestions-evaluation-report.md`, revision 0.1, complete awaiting owner review), tracker (D-043/D-044, versions 0.36/0.37, limitations/tracked items), plan status, README, phase execution log Entry 028.
5. Preserved Step 4 deferrals/limitations (quarantine release, new document-version replacement, reindex/delete-bulk/Celery/parser limitations); Q-001..Q-016 remain unresolved; no new dependencies; no Docker cleanup; no Git operations. Step 6 limitations recorded: fixture-only synthetic sources/licence marker, schema-level evaluation isolation (not physical separate DB), heuristic suggestions/metrics, registry-change apply hardening, no real pins/licences/golden sets. Step 7 not started.
