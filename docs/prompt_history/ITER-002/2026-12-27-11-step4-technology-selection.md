# Prompt History — ITER-002 — Step 4 started: technology selection per component

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | ITER-002 / 2026-12-27-11 |
| Iteration / step | ITER-002 — Step 4 (technology selection per component) |
| Date | 2026-12-27 |
| Status | Executed — Step 4 started; technology-selection draft produced for owner approval; Step 4 not complete; Step 5 not started |
| Prompt source | Session message row 2632 (`~/.hermes/state.db`), exact content below; length 48 characters |

## Prompt (verbatim)

````text
Begin Step 4: select technologies per component.
````

## Execution outcome

- Created `docs/architecture/2026-12-27-iter002-step4-technology-selection.md` (draft for owner approval) selecting technologies per Step 1 component (RA-*/RP-*) and shared stores/deployment, with trade-offs, development hardware profile, risk register and FR/NFR/AC traceability:
  - Python 3.12; FastAPI + Pydantic v2 + Uvicorn (OpenAPI 3.1); Streamlit (fixed) + Plotly/Pandas; Keycloak OIDC with JWT validation at RA-API (any OIDC IdP replaceable).
  - PostgreSQL 17 with pgvector HNSW + full-text tsvector/GIN; separate evaluation database; MinIO S3-compatible object storage; Celery 5 + Valkey 8 with PostgreSQL authoritative workflow state; OTel SDK/Collector; VictoriaMetrics; Loki; Tempo; custom Python RP-DET using PromQL and approval-gated suppressions.
  - Parser adapters (pypdf, python-docx, trafilatura/lxml, markdown-it-py; tiktoken; OCR deferred); provider adapter over httpx (no provider selected — Q-005/Q-011 open); Caddy 2; SOPS/age; AES-256-GCM field encryption; SHA-256 audit chain + Ed25519 signed anchors in object-locked MinIO; GitHub Actions + pre-commit + Ruff/mypy/pytest/testcontainers/Playwright+axe-core/k6/Toxiproxy + Trivy/Syft/pip-audit; Docker Compose dev/staging and Kubernetes reference; pgBackRest.
  - Development hardware profile: 16 GB RAM recommended (8 GB reduced profile with risks); no GPU baseline; production HA sizing/validation deferred to staging/production reference (INF-07/08, NFR-AVAIL-01).
  - Open questions Q-005, Q-008, Q-010, Q-011, Q-015, Q-012, Q-016 remain open; no silent answers.
- Updated `docs/iteration_tracker.md`: ITER-002 register/status rows, roadmap intro/item 4, Step 4 approvals row (draft awaiting approval), D-026, change log v0.19.
- Updated `docs/phase_execution_log.md`: Entry 015.
- No code, DDL/migrations, installations, downloads or Git operations; no changes to approved requirements, acceptance criteria, architecture, data model or API/UI contracts; no Hermes skill/reference/settings/bookkeeping edits.
- Prompt verbatim equality verified against session message row 2632.
