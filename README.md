# RAG Pipeline Performance Monitoring System (Project 08)

ITER-003 Implementation Phase 1 is approved/completed and closed 2026-12-27 (Steps 1–7; see `docs/operations/2026-12-27-iter003-step7-streamlit-ui-instrumentation-report.md`).
ITER-004 Implementation Phase 2 plan is approved; **Step 1 — OpenTelemetry telemetry instrumentation, collector and stores foundations** is approved/completed 2026-12-27; **Step 2 — Operations API, console views and UI closure** is approved/completed 2026-12-27; **Step 3 — Detection, alerting, notification and suppression** is approved/completed 2026-12-27; **Step 4 — Incidents, timeline, corrective actions and evidence workbench** is approved/completed 2026-12-27; **Step 5 — Release, verification, waiver and rollback foundations** and **Step 6 — Hardening verification pass** are approved/completed 2026-12-27. Step 7 conditional acceptance review is approved and **ITER-004 is closed 2026-12-27** by owner decision with blocked/deferred items recorded (`docs/operations/2026-12-27-iter004-step7-final-acceptance-review.md`); production deployment is not approved.
ITER-005 implementation plan is approved; Step 1, Step 2 and Step 3 are approved and **ITER-005 is closed 2026-12-28** by owner decision with recorded blocked/pending criteria and outstanding obligations carried forward (Step 2 approved 2026-12-28 with all reported limitations explicitly carried forward — hosted CI, licence/OSV review, SOPS runtime, full staging stack and external OIDC verification outstanding; no dependency upgrades or production promotion; no next iteration started). The final 45-AC evidence matrix records 8 verified-automated, 23 partial and 14 blocked/pending criteria, with conditional provider/real-source/golden-set evaluation blocked/pending owner-supplied decisions (Q-005/Q-007/Q-010/Q-011/Q-012/Q-013): `docs/operations/2026-12-28-iter005-step3-ac-evidence-matrix.md`; closure review: `docs/operations/2026-12-28-iter005-step3-conditional-acceptance-and-exit-review.md`. Step 2 final runbooks: `docs/operations/2026-12-28-iter005-step2-deployment-runbook.md` and `docs/operations/2026-12-28-iter005-step2-operational-runbook.md`.
API OpenAPI draft: `docs/api/openapi-3.1-draft.json` (regenerate with `scripts/export_openapi.py`).
ITER-006 (Data-Source Completion) is approved at revision 0.2 with exactly three integrated gated steps: (1) **User Document Upload** — end-to-end Streamlit document upload, ingestion, validation, quarantine, version history, retrieval and citation verification on real PostgreSQL/API/browser; (2) **Real External Data Sources** — integrate the five approved sources (FastAPI, PostgreSQL, Docker, OpenTelemetry, Prometheus) with HTTPS fetching, licence verification, pinned versions, provenance, snapshots, version synchronisation and source-change approvals; (3) **Evaluation Datasets and Final Closure** — owner-approved evaluation dataset acquisition, reviewed golden question-answer sets, evaluation only when provider/threshold decisions are approved, all 45 AC evidence records updated, and the final implementation exit review (including the original closure activities). Step 1 is approved; Step 2 is at its pre-execution gate only (no Step 2 execution authorised) and Step 3 remains unauthorised; evaluation isolation (`rag_eval`) is preserved and fixture/synthetic data is not treated as real-source evidence: `docs/iterations/2026-12-28-iter006-data-source-completion-plan.md`. Q-001..Q-016 remain unresolved; production promotion remains separate. Step 1 (end-to-end Streamlit document upload verification on the real local stack) was approved 2026-12-28 with oversized-upload verification recorded as outstanding: `docs/operations/2026-12-28-iter006-step1-document-upload-report.md`. Step 2 is at its pre-execution gate only, awaiting owner decisions on Q-012/Q-013 pins/licences/ownership, the HTTPS egress allow-list and dependency approval; no external fetch, installation or source ingestion has occurred: `docs/operations/2026-12-28-iter006-step2-pre-execution-gate.md`. **Update 2026-12-28 (D-097..D-101): ITER-006 Step 2 was authorised, executed and CLOSED — three active real sources (PostgreSQL 19.0, Prometheus docs commit `2397028e…`, OpenTelemetry release `2026.09`) registered via the approval-bound `source_registry_change` lifecycle and ingested over the D3 HTTPS allow-list into `tenant_iter006_dev` / `kb_external_docs_test`; FastAPI and Docker formally deferred as disabled pending candidates (not fetched/ingested); snapshot policy and temporary local retention policy approved and recorded; evidence `docs/operations/evidence/ITER-006/step2/`; completion report `docs/operations/2026-12-28-iter006-step2-real-external-sources-report.md`; Step 3 remains unauthorised.** **Update 2026-12-28 (D-102): ITER-006 Step 3 was executed and verified for the authorised local-development scope — evaluation datasets and runs in isolated `rag_eval` (candidate-labelled local fixtures; test-fixture gate thresholds), live application validation (OIDC login, health, KB selection, all 7 upload formats, Ask & Answer citations/abstention, Sources, Evaluations), final test suite and the 45-AC evidence matrix (11 verified / 25 partial / 9 blocked-pending); owner-approved provider/golden-set/threshold evidence remains blocked/pending (Q-005/Q-007/Q-010/Q-011); reports `docs/operations/2026-12-28-iter006-step3-evaluation-report.md`, `docs/operations/2026-12-28-iter006-step3-ac-evidence-matrix.md`, `docs/operations/2026-12-28-iter006-final-project-report.md`; owner sign-off/closure of ITER-006 recommended; production promotion not approved.** On 2026-12-28 the owner approved **D4** (no new dependencies — existing locked libraries only; D-085) and **D5 for local development/testing only** (D-086: no production KB or environment targeted; separate `rag_eval` database/role isolation preserved; specific target KB/access scope open until explicitly selected); D1–D3 remain owner-supplied — their unverified candidate values are NOT approved (D-087) — and Step 2 execution remains blocked at the pre-execution gate.

## Local development

Prerequisites on this machine (confirmed 2026-12-27):

- Homebrew Python 3.12 (`/opt/homebrew/bin/python3.12`, currently 3.12.16)
- Docker Desktop with Compose v5 (arm64)
- No Caddy in the minimal profile

```bash
cd ~/Desktop/rag-pipeline-performance-monitoring-system

# Create the virtual environment and install the exact Step 1 lock
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.lock

# Optional local overrides (never production secrets)
cp configs/local.env.example configs/local.env

# Start PostgreSQL 17 + pgvector and Valkey 8 only
docker compose -f deployment/compose.yaml up -d --wait
docker compose -f deployment/compose.yaml ps

# Checks (unit tests only)
scripts/run_checks.sh
# Checks including Docker-container smoke tests
scripts/run_checks.sh --integration

# Apply Step 2 core schema to the local PostgreSQL container (optional manual run)
docker compose -f deployment/compose.yaml up -d --wait
RAG_DATABASE_URL=postgresql+psycopg://rag_dev:rag_dev_local_only@127.0.0.1:5433/rag_dev .venv/bin/alembic upgrade head
docker compose -f deployment/compose.yaml down -v
```

Local services listen only on `127.0.0.1`: PostgreSQL on port **5433**, Valkey on port **6380**.
The database is a local development database only; no production data or credentials belong here.

ITER-006 Step 2 local verification helpers (local development only; use `configs/local.env`):

```bash
# Provision D-096 local tenant tenant_iter006_dev / KB kb_external_docs_test + local actors
.venv/bin/python scripts/iter006_step2_local_setup.py
# Serve local OIDC test IdP (8765) + API (127.0.0.1:8010) + Streamlit (127.0.0.1:8510)
.venv/bin/python scripts/iter006_step2_local_serve.py
# Register sources via approval-bound lifecycle, ingest real pinned snapshots, verify evidence
.venv/bin/python scripts/iter006_step2_verify.py
```

Real-source fetcher/connectors are in `backend/services/source_fetch.py`; registry/snapshot integration is in `backend/services/sources.py`; D3 HTTPS allow-list, exact pins, snapshot limits and attribution metadata are enforced in code. Evidence JSON and manifests: `docs/operations/evidence/ITER-006/step2/`.

ITER-006 Step 3 local verification helpers (local development only; use `configs/local.env`, running Step 2 stack):

```bash
# Grant run_evaluation + manage_quarantine to the existing local tenant_admin role (idempotent)
.venv/bin/python scripts/iter006_step3_local_setup.py
# Build evaluation datasets in isolated rag_eval, run evaluations, verify isolation/citations/repeatability
.venv/bin/python scripts/iter006_step3_verify.py
# Live application validation through Streamlit UI + API (needs an ingestion worker: celery -A backend.services.celery_tasks:celery_app worker -Q ingestion --pool=solo)
.venv/bin/python scripts/iter006_step3_app_validation.py
```

Step 3 evidence: `docs/operations/evidence/ITER-006/step3/`; reports: `docs/operations/2026-12-28-iter006-step3-evaluation-report.md`, `docs/operations/2026-12-28-iter006-step3-ac-evidence-matrix.md`, `docs/operations/2026-12-28-iter006-final-project-report.md`.

`requirements.lock` includes the approved TD-14 parser libraries (pypdf, python-docx, trafilatura/lxml, markdown-it-py, tiktoken) and their transitive pins; supply-chain checks are in `scripts/check_supply_chain.py` and the licence/OSV report is `docs/operations/2026-12-28-iter005-step2-supply-chain-licence-report.md`.

## Telemetry configuration (ITER-004 Step 1)

Local defaults use in-memory exporters. Set `RAG_OTEL_TRACES_EXPORTER`, `RAG_OTEL_METRICS_EXPORTER` and `RAG_OTEL_LOGS_EXPORTER` to `memory`, `console`, `otlp` or `none`; for OTLP set `RAG_OTEL_EXPORTER_OTLP_ENDPOINT` (default `http://127.0.0.1:4318`). Redaction allowlists, bounded export queues and telemetry gap/no-data states are implemented in `rag/telemetry.py`; no production SLO/retention values are assumed.

Optional local observability profile (collector config validated; profile not started by default):

```bash
docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml \
  --profile observability config
# Start only when disk/memory allow (observability stack):
# docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml \
#   --profile observability up -d
```

Collector config: `deployment/observability/otel-collector-config.yaml`; Loki/Tempo configs in `deployment/observability/`.

## Layout

- `rag/` — RAG Application plane package; `rag/config.py` holds validated settings and `rag/telemetry.py` the telemetry/redaction hooks
- `backend/` — FastAPI app, API routes, services (ingestion, retrieval/answering, sources/evaluation, alerts, incidents, releases) and Alembic migrations (`backend/db/migrations`, head `0014_oidc_sessions`)
- `frontend/` — Streamlit UI with server-side OIDC/login session wiring
- `mlops/`, `evaluation/` — package placeholders for later authorised steps
- `deployment/` — minimal local Compose profile, optional observability overlay, staging/integration profile with Caddy TLS and SOPS/age templates, Kubernetes Kustomize base and Helm chart
- `configs/local.env.example` — development environment example (copy to ignored `configs/local.env`)
- `requirements.lock` / `pyproject.toml` — exact pinned lock (104 packages) and tool configuration
- `scripts/` — `run_checks.sh`, `export_openapi.py`, `generate_sbom.py`, `check_supply_chain.py`, `backup_restore_drill.sh`, `k8s_server_lint.sh`
- `tests/` — unit, integration, load (k6) and e2e (Playwright/axe) suites
- `docs/` — approved requirements/architecture, iterations, operations reports, final deployment/operational runbooks and the Step 3 AC evidence matrix (`docs/operations/2026-12-28-iter005-step3-ac-evidence-matrix.md`)
