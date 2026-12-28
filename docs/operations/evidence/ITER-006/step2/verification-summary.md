# ITER-006 Step 2 — Verification Evidence Summary (2026-12-28)

| Check | Result | Evidence |
|---|---|---|
| Live verification script (`scripts/iter006_step2_verify.py`) | Exit 0; all assertions passed | `step2-live-verification.json` (535 lines), `registry-export.json`, `manifests/*.json` |
| PostgreSQL real ingestion | Complete snapshot, 106/106 pages indexed, 106 docs, 1,383 chunks, 3,055,521 bytes; unchanged re-sync `unchanged=true` (chunks 1,383→1,383, snapshots=1) | `step2-live-verification.json` → `sources.PostgreSQL` |
| Prometheus real ingestion | Complete snapshot, 70/70 pages indexed, 70 docs, 2,444 chunks, 834,162 bytes; unchanged re-sync `unchanged=true` (chunks 2,444→2,444, snapshots=1) | `step2-live-verification.json` → `sources.Prometheus` |
| OpenTelemetry real ingestion | Complete snapshot, **200**/430 pages selected (deterministic 200-page cap, `truncated=true`), **200** docs, **3,997** chunks, 1,397,385 bytes; unchanged re-sync `unchanged=true` (chunks 3,997→3,997, snapshots=1) | `step2-live-verification.json` → `sources.OpenTelemetry` |
| Manifest/provenance | Recomputed manifest digest equals snapshot digest for all 3; snapshot pages = provenance rows = manifest pages; all fetch_status ok; MIME types allowed; per-page/total limits respected; licence artefacts stored | `step2-live-verification.json`; `manifests/*.json` |
| Citations | PostgreSQL `cit_0e8f3afa092142379254bc4029cb791e`, Prometheus `cit_8a56b95b5bc94193bfc633f6d7192bf1`, OpenTelemetry `cit_39fd0bcbc0f14e5fbcd40563b420976a`; all `answered`, resolved to cited version/chunk, `kind=preloaded` | `step2-live-verification.json` → `citations` |
| Deferred FastAPI/Docker | Disabled `pending_verification`, licence null, metadata preserved; sync attempt 409 `source_disabled` | `step2-live-verification.json` → `deferred_sources` |
| Authorization | Owner `tenant_admin`; ingestion service `manage_kb/manage_sources/sync_source` no approval capability; viewer `ask_question` only; viewer sync/registry change 403 | `step2-live-verification.json` → `authorization` |
| Tenant/evaluation isolation | Unrelated tenant visible rows: source=0, knowledge_base=0, snapshot=0, document_provenance=0; `rag_eval` DB exists, eval schema absent main, `rag_app`/`rag_approval_writer` no CONNECT, `rag_eval` CONNECT true, 0 evaluation KBs | `step2-live-verification.json` → `tenant_isolation` |
| Frontend/backend | Backend `/health` ok, `/ready` ready; Streamlit `_stcore/health` ok; headless OIDC login + Sources view rendered all five entries | `frontend-verification.md` |
| Consolidated suite (`bash scripts/run_checks.sh --integration`) | Exit 0: ruff check pass; ruff format 219 files; mypy 70 source files pass; pytest unit **84 passed**; pytest integration **64 passed** | `check-suite-output.log` (complete stdout); executed once after final code/test changes |

Step 2 exit-gate review: all applicable conditions verified; AC-62/AC-63 remain recorded as partial with exact reasons (immutable real pins prevent real diff/version replay; no live failure injection/staleness cadence under manual-only policy); FastAPI/Docker formally deferred; AC-64 preserved. **Step 2 CLOSED 2026-12-28 under D-101.**
