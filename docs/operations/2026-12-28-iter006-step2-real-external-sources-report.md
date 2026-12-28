# ITER-006 Step 2 — Real External Data Sources Completion Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-006 — Data-Source Completion, **Step 2 — Real External Data Sources** |
| Status | **Executed and CLOSED 2026-12-28 — Step 2 exit gate satisfied (D-101); owner-approved 2026-12-28 (D-103)** |
| Authority | Owner-authorised end-to-end execution 2026-12-28; D-085, D-086, D-088, D-089, D-093, D-094, D-095, D-096 remain authoritative; new owner decisions recorded: D-097 (FastAPI/Docker formal deferral, three active sources), D-098 (OpenTelemetry pin/licence/attribution), D-099 (snapshot policy), D-100 (temporary local development retention), D-101 (Step 2 execution/verification/closure) |
| Environment | Local macOS; project `.venv` Python 3.12; PostgreSQL 17/pgvector + Valkey 8 from `deployment/compose.yaml` on 127.0.0.1:5433/6380 (existing volumes preserved; no destructive reset); Alembic head `0014_oidc_sessions`; FastAPI backend 127.0.0.1:8010; local dev OIDC test IdP (`DevOidcIssuer`) 127.0.0.1:8765; Streamlit frontend 127.0.0.1:8510; local-only `configs/local.env` (gitignored) with generated local secrets |
| Tenant / KB | `tenant_iter006_dev` (ITER-006 Development Tenant) / `kb_external_docs_test` (External Documentation Test KB, classification `production` solely for current retrieval-contract compatibility), local `rag_dev` only, strict separation from `rag_eval` |
| Dependencies | No new dependencies; `requirements.lock` unchanged (104 pinned); only existing locked libraries (`httpx`, `lxml`, stdlib) |
| Evidence | `docs/operations/evidence/ITER-006/step2/step2-live-verification.json`, `registry-export.json`, `manifests/{postgresql,prometheus,opentelemetry}.json`, `frontend-verification.md`, `ac-evidence-matrix.md`, `verification-summary.md`, `check-suite-output.log` |

## 1. Scope delivered

- **Three active real sources delivered and ingested:** PostgreSQL 19.0 documentation, Prometheus `prometheus/docs` local `docs/` content, OpenTelemetry `opentelemetry.io` `content/en/docs` documentation.
- **Two formally deferred candidates:** FastAPI and Docker remain in the registry as disabled `pending_verification` candidates with candidate metadata preserved; never fetched or ingested; not represented as completed (D-097).
- **Approved controls enforced:** D3 exact HTTPS allow-list, SSRF/private/loopback/link-local/metadata address rejection, redirect/content-type/size/timeout controls, exact immutable pins, licence gates, manual approval-bound sync through `source_registry_change`, immutable snapshot manifests/page digests, licence artefact preservation, provenance/citations, failure visibility, unchanged re-sync, tenant isolation and `rag_eval` separation.
- **Snapshot policy (D-099):** max 200 pages per snapshot, max 5 MiB total, max 1 MiB per page, allowed `text/html`, `text/plain`, `text/markdown`; actual initial snapshot creation date recorded (`2026-12-28`); manual approval-bound sync only; no scheduled/automatic sync.
- **Temporary local retention (D-100):** previous snapshots immutable; snapshots, provenance and citations retained through ITER-006 Step 3 completion and at least 90 days afterwards; no automatic pruning; deletion requires separate explicit owner approval; no production retention or legal-hold policy established.

## 2. Implementation summary

- `backend/services/source_fetch.py` (new): allow-listed HTTPS fetcher with SSRF/DNS checks, manual redirect validation (max 5), content-type and per-page/total size limits; approved source specs/pins/licence metadata for the three active sources; deferred candidate metadata for FastAPI/Docker; deterministic connectors:
  - PostgreSQL: index discovery under `/docs/19/` only (version-pinned; excludes moving `/docs/current/`), COPYRIGHT artefact verified by recorded sha256 `3d6af92f…`.
  - Prometheus: GitHub tree discovery of `docs/` at pinned commit only, `LICENSE` (digest `c71d239d…` verified) + `NOTICE` artefacts preserved, exclusions enforced; not described as complete `prometheus.io` snapshot.
  - OpenTelemetry: GitHub tree discovery of `content/en/docs` at pinned commit, `_includes` partials excluded, deterministic 200-page cap applied (430 discovered → 200 selected, `truncated=true`), `LICENSE` artefact digest `6f9997b6…` verified.
- `backend/services/sources.py`: HTTPS registration validation (exact approved name/canonical location/pin/licence), deferred-candidate blocking (cannot enable/sync), licence gate preserved, approval-bound sync requirement for real HTTPS sources (applied approved `source_registry_change` required), pin-match checks on version/licence updates, immutable snapshot manifest JSON stored per snapshot with page digests + licence/attribution + artefacts, snapshot artefact objects, provenance/licence propagation, unchanged re-sync zero-diff short-circuit, failure status events + audit, snapshot_diff approval binding, tenant-scoped queries.
- Tests: `tests/unit/test_iter006_source_fetch.py` (7 tests) and `tests/integration/test_iter006_real_sources.py` (3 tests) added; existing fixture regression tests preserved.
- Local operational helpers: `scripts/iter006_step2_local_setup.py`, `scripts/iter006_step2_local_serve.py`, `scripts/iter006_step2_verify.py`.
- Test-hermetic config fixes: `tests/unit/test_step2_oidc_login_routes.py`, `tests/unit/test_step3_security.py`, `tests/unit/test_step5_retrieval_answering_unit.py` now construct `Settings(_env_file=None)` in missing-config fail-closed assertions so the required local `configs/local.env` does not mask those tests (no application behavior changed).
- No schema migration, API contract change or OpenAPI change; OpenAPI draft unchanged.

## 3. Local environment setup and provisioning

- `configs/local.env` created from `configs/local.env.example` with generated local-only secrets (gitignored); no production credentials/data.
- `docker compose -f deployment/compose.yaml up -d --wait` started PostgreSQL 17/pgvector (127.0.0.1:5433) and Valkey 8 (127.0.0.1:6380); existing compose volumes created/used without resets.
- Migrations applied forward: `alembic upgrade head` → `0014_oidc_sessions`.
- D-096 records created: tenant `tenant_iter006_dev`, KB `kb_external_docs_test` (production classification for contract compatibility), least-privilege local actors:
  - Owner `actor_iter006_owner`: `tenant_admin` role (tenant-scoped) with `approve.source_registry_change` and governance/read capabilities; KB admin grant.
  - Ingestion service `actor_iter006_ingest`: `manage_sources`, `manage_kb`, `sync_source` only (required for manual ingestion); no approval capability; KB read grant.
  - Viewer `actor_iter006_viewer`: `viewer` role + `ask_question` only; KB read grant.
- Local test-fixture retrieval `config_version` (`cfg_retrieval_iter006`) and passing local `gate_result` (`gate_iter006_step2_pass`) created for the approval-bound lifecycle. These retrieval thresholds are test-fixture values, **not** owner-approved Q-010 thresholds; the deterministic test provider/embeddings are local fixtures only (Q-005/Q-011 unresolved).
- Verified `rag_eval` separation: database `rag_eval` exists, `evaluation` schema absent from main DB, `rag_app` and `rag_approval_writer` have no CONNECT on `rag_eval`, `rag_eval` has CONNECT, 0 evaluation-classified KBs in main DB.

## 4. Registry and approval-bound lifecycle evidence

- Five `add_source` registry changes were approved by the owner through the existing `source_registry_change` lifecycle (step-up re-authentication + approval decision) and applied by the ingestion service; DB check: 5 `add_source` changes `state=applied` / `approval_request.state=approved`; 29 `source.*` audit events.
- Registry final state:
  - PostgreSQL, Prometheus, OpenTelemetry: enabled, verified licence/pin, indexed.
  - FastAPI, Docker: disabled, `pending_verification`, licence SPDX/reference null (unverified), candidate pin/metadata retained in version + `allowed_use_note`; sync attempt → HTTP 409 `source_disabled`.
- Authorization checks: viewer `/api/v1/me` capabilities `["ask_question"]`; viewer sync → 403 `insufficient_capability`; viewer registry change → 403; ingestion service has no `approve.source_registry_change`; owner has `approve.source_registry_change` and tenant-scoped KB.
- Unrelated-tenant visibility check (RLS via `rag_app` with unrelated tenant context): `source=0`, `knowledge_base=0`, `snapshot=0`, `document_provenance=0`.
- Negative contracts covered in `tests/integration/test_iter006_real_sources.py`: wrong commit pin rejected (`pin_mismatch`), licence metadata mismatch rejected, deferred FastAPI add allowed only disabled/pending and enable rejected (`source_deferred`), real-source sync without an applied approved change rejected (`approval_required`), cross-tenant source hidden, approval-bound snapshot audit includes approval id, failure event `upstream_http_error` recorded, changed/unchanged snapshot behaviour.

## 5. Actual snapshots and ingestion results

All three active sources were fetched over the D3 allow-list and ingested through the existing six-stage pipeline into `kb_external_docs_test`; all snapshots have `status=complete`, all 376 pages indexed, 0 quarantined/failed/duplicate.

| Source | Pin | Snapshot | Pages (selected/discovered) | Docs / Chunks | Bytes | Licence / artefacts | Manifest digest | Unchanged re-sync |
|---|---|---|---|---|---|---|---|---|
| PostgreSQL | 19.0, `REL_19_0`, commit `5c839a2a08b9b87a349be97371fac6c5a2873b10` | `snap_6daa1ac3e0b444a7b4e1906717b1bb8e` | 106 / 106 (no truncation) | 106 / 1,383 | 3,055,521 | PostgreSQL Licence; version-specific legal notice `https://www.postgresql.org/docs/19/legalnotice.html`; `COPYRIGHT` artefact `3d6af92f…` | `35e11d6af5ced8d9e0414207abaa855f8330a9909797ce0b015e9acae3f7a1cd` | `unchanged=true`, job_id null, chunks 1,383→1,383, 1 snapshot |
| Prometheus | commit `2397028e2a89442aa38efd02d61b3c7cdff32b96` (`prometheus/docs`, `docs/` only) | `snap_7ebf7744a11f435cbf9a0b00a9413faf` | 70 / 70 (no truncation) | 70 / 2,444 | 834,162 | Apache-2.0; commit-pinned LICENSE; `LICENSE` `c71d239d…` + `NOTICE` `6fa92bb3…` artefacts | `bc02a4f8592ffec85e0354dd33c6b65b3cdd07b88351b8d11375e1d6dc8ba7fe` | `unchanged=true`, job_id null, chunks 2,444→2,444, 1 snapshot |
| OpenTelemetry | release `2026.09`, commit `f1a074a1d8dc390c2abcac98ad671f38d0c73d88` (`opentelemetry.io`, `content/en/docs` markdown; `_includes` excluded) | `snap_2a91f723b31c4967901b24f29f6f1848` | 200 / 430 (deterministic 200-page cap, `truncated=true`) | 200 / 3,997 | 1,397,385 | CC-BY-4.0 docs + Apache-2.0 software/spec (recorded); commit-pinned LICENSE; `LICENSE` `6f9997b6…` artefact | `d6cadb8b25676688ac4f22b206aa3a66be9a02de4fa85b2e4e2569a146118205` | `unchanged=true`, job_id null, chunks 3,997→3,997, 1 snapshot |

Verification performed:
- Manifest digest recomputed from manifest pages + artefacts equals `snapshot.manifest_digest` for all three; manifest page count equals `snapshot.page_count` and `snapshot_page` row count; every `snapshot_page` digest present in manifest; all `fetch_status=ok`; all MIME types in allowed set; every page ≤1 MiB; totals ≤5 MiB; all page URLs HTTPS/allow-listed; every manifest licence/attribution matches approved source metadata.
- Provenance: `document_provenance` row count equals page count per snapshot; canonical URLs, page checksums, source version label, licence SPDX and reference recorded.
- Pipeline parity: 6 succeeded `job_stage` rows per page (PostgreSQL 636, Prometheus 420, OpenTelemetry 1,200); documents/chunks/index activated through the shared ingestion pipeline.
- Snapshot manifest JSON saved under `docs/operations/evidence/ITER-006/step2/manifests/` and in the local object store under `tenant/tenant_iter006_dev/sources/<source_id>/<snapshot_id>/manifest.json`; licence artefacts stored under `.../artefacts/`.

## 6. Citation verification (unified answering and citation identity)

Asked a grounded question per source through the real API (`POST /api/v1/questions`, KB `kb_external_docs_test`); every answer was `answered` on first attempt and resolved its citation through `GET /api/v1/citations/{id}` to the same `doc_version_id` and `chunk_id`:

| Source | Answer id | Citation id | Cited document version / chunk | Canonical URL | Licence |
|---|---|---|---|---|---|
| PostgreSQL | `ans_de02e3f9f9624b7b902405b86453fd08` | `cit_0e8f3afa092142379254bc4029cb791e` | `docv_b26b2875074047e8b03f255ef8199ab8` / `chunk_0124d9ff2c394b64b0b92a0ef1d32b7b` | `https://www.postgresql.org/docs/19/wal.html` | PostgreSQL |
| Prometheus | `ans_2524eb44a6644b47ad7df89308d170d5` | `cit_8a56b95b5bc94193bfc633f6d7192bf1` | `docv_93fedcb7097c42a2856802d9811ebef1` / `chunk_32c54b4c41464ac49c9d8e9756250812` | `https://github.com/prometheus/docs/blob/2397028e2a89442aa38efd02d61b3c7cdff32b96/docs/guides/dockerswarm.md` | Apache-2.0 |
| OpenTelemetry | `ans_a6ad573383d34490a35586c3b54d83d0` | `cit_39fd0bcbc0f14e5fbcd40563b420976a` | `docv_463ce42ffd77460abddb266ebfdb587d` / `chunk_6f7098a4d1204bb59462927b785d4514` | `https://github.com/open-telemetry/opentelemetry.io/blob/f1a074a1d8dc390c2abcac98ad671f38d0c73d88/content/en/docs/compatibility/migration/_index.md` | CC-BY-4.0 |

All three citations carry `kind=preloaded`, `source_id`, `source_version_label`, canonical URL and `licence_spdx`. Mixed preloaded+uploaded citation identity and scope-denial are covered by the existing Step 6 regression test (`tests/integration/test_step6_sources_suggestions_evaluation.py`) using the same answering path.

## 7. Tests and verification

- `tests/unit/test_iter006_source_fetch.py`: 7 passed (allow-list/SSRF, redirect/content-type/size/status controls, exact pin rejection, PostgreSQL/Prometheus/OpenTelemetry connector scope/caps/artefacts/limits).
- `tests/integration/test_iter006_real_sources.py`: 3 passed (registration guards/deferred candidates, approval-bound lifecycle + manifest/provenance/unchanged/failure, unapproved-sync rejection).
- Full consolidated check **after final code/test changes**: `bash scripts/run_checks.sh --integration` → `RUN_CHECKS_EXIT=0`:
  - ruff check: all checks passed
  - ruff format check: 219 files already formatted
  - mypy: success, no issues in 70 source files
  - pytest unit: **84 passed**
  - pytest integration: **64 passed**
- Live verification script: all assertions passed (registration, snapshots, manifest digest, provenance, unchanged re-sync, citations, deferred blocking, authorization, tenant isolation, `rag_eval` separation).
- Frontend/backend functional check: `/health` ok, `/ready` ready, Streamlit `_stcore/health` ok; headless browser OIDC login succeeded as `actor_iter006_owner` / `tenant_iter006_dev` / `tenant_admin`; Overview rendered health/identity and Sources view rendered all five entries.
- No security control was weakened. One local-environment side effect was fixed in unit-test setup only (`Settings(_env_file=None)` in missing-config assertions) because the required local `configs/local.env` now exists.

## 8. Acceptance criteria status (Step 2 evidence)

| AC | Status | Evidence / notes |
|---|---|---|
| AC-59 (amended) | **Pass for amended Step 2 scope** | Five registry entries with all FR-SRC-01 fields; three active verified/ingested; two deferred disabled `pending_verification` with metadata preserved; 0 enabled without licence; all changes approval-bound and audited (`step2-live-verification.json`, `registry-export.json`, unit/integration tests). |
| AC-60 | **Pass (Step 2 evidence)** | All real-source pages passed validation/extraction/chunking/embedding/indexing with six succeeded stage rows per page; quarantine path unchanged and covered by existing parity/failure regression tests; 0 pages indexed without validation. |
| AC-61 | **Pass (Step 2 evidence)** | Per-source answered citations resolved to document version/chunk with source id, version label, canonical URL and licence; preloaded+uploaded mixed citation path and scope checks covered by existing Step 6 regression test; 0 out-of-scope citations in executed checks. |
| AC-62 | **Partial — see exceptions** | Unchanged re-ingestion verified live for all three active sources (0 new chunks/documents, 1 snapshot, no job); snapshot immutability/digests/manifests verified. Page-level diff + version replacement + old-citation resolution are covered by the existing fixture regression test; a real-source content update was not performed because pins are immutable and a changed pin requires separate owner approval. |
| AC-63 | **Partial — see exceptions** | Failure visibility (status `failed` + `source_status_event` with error code + audit) verified in integration test with injected HTTP failure; other sources continue (existing tests). No live failure injection on real sources; no staleness cadence tolerance configured because approved policy is manual-only (no schedule/cadence invented). |
| AC-64 | **Preserved / Pass for Step 2 isolation check** | 0 evaluation-classified KBs in main DB; `evaluation` schema absent from main; production roles lack CONNECT on `rag_eval`; existing evaluation isolation tests pass; no source content in evaluation datasets. Full 45-AC evidence update remains Step 3. |

## 9. Remaining exceptions, limitations and deferred obligations

- **FastAPI and Docker deferred** from ITER-006 Step 2 to a later authorised iteration (D-097); remain disabled pending candidates, not fetched/ingested, not represented as completed. Documentation-content licences remain unverified (D-092/D-097).
- **Licence/attribution open follow-ups (D-093/D-094/D-095):** PostgreSQL SPDX identifier confirmation and attribution for derived chunks/embeddings/answers remain owner/legal follow-ups; Prometheus LICENSE holder/NOTICE copyright-year discrepancy and Apache-2.0 mapping to derived content remain owner/legal follow-ups; OpenTelemetry attribution mapping/third-party assets/trademarks remain owner/legal follow-ups. Attribution/no-endorsement notices are preserved in source metadata, manifests and citations; unverified third-party assets/logos excluded.
- **OpenTelemetry scope cap:** 200 of 430 discovered markdown pages selected deterministically (max 200-page snapshot policy D-099); recorded `truncated=true`. Not a complete documentation snapshot; expansion requires a separate authorised approach/limits decision.
- **AC-62/AC-63 partials:** real-source immutability means a real version-change/diff replay and live failure/staleness injection were not performed; covered by regression tests where possible; no staleness cadence/SLO invented under manual-only sync policy.
- **Local-only environment:** local OIDC test IdP, deterministic test embeddings and deterministic test answering provider, test-fixture retrieval thresholds (not Q-010 approved), local `rag_dev`; no staging/production validation, no hosted CI, no SOPS runtime decryption, no external/corporate OIDC verification, no production promotion. ITER-005 outstanding obligations remain carried forward and are not closed by Step 2.
- **Retention:** only the temporary local-development policy (D-100) is approved; no production retention or legal-hold policy established; no automatic pruning implemented; deletion requires separate explicit owner approval.
- **Step 3:** evaluation datasets/golden sets and final 45-AC evidence matrix remain unauthorised (ITER-006 Step 3 not started).

## 10. Step 2 exit gate and closure

All applicable Step 2 exit conditions were genuinely verified on 2026-12-28: three active approved real sources fetched through the allow-listed connector path with verified pins/licences and provenance; FastAPI and Docker present as explicitly deferred disabled pending candidates and never ingested; immutable snapshot manifests/artefacts and page digests verified; unchanged re-sync verified; approval-bound registry lifecycle enforced; failure visibility verified by integration test; tenant isolation and `rag_eval` separation verified; frontend/backend functional checks passed; consolidated checks passed (ruff, format, mypy, 84 unit, 64 integration).

**Step 2 is CLOSED 2026-12-28 under D-101.** Step 3 remains unauthorised. Production promotion, production data/credentials and new dependencies remain out of scope.
