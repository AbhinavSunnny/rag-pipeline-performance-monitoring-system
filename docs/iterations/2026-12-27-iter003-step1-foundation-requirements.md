# ITER-003 Step 1 — Local Development Foundation: Dependency and Disk Requirements (Pre-Installation Confirmation)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 — Implementation Phase 1; **Step 1 only** (local development foundation) |
| Document status | **Approved 2026-12-27 by the project owner** (Homebrew Python 3.12, venv+pip, no Caddy); Step 1 implemented and approved; Step 2 implemented — awaiting owner review (implementation reports: `docs/operations/2026-12-27-iter003-step1-foundation-report.md`, `docs/operations/2026-12-27-iter003-step2-data-audit-approval-report.md`) |
| Revision | 0.1 (2026-12-27) — initial Step 1 dependency and disk requirements report; owner confirmation recorded, Step 1 executed and approved; Step 2 implemented |
| Date | 2026-12-27 |
| Basis | Owner-approved ITER-003 plan (2026-12-27); approved ITER-002 baseline incl. Step 4 technology baseline TD-01..TD-20 and compatibility matrix; measured host/tool/disk checks on 2026-12-27 |
| Confirmation | Confirmed by owner 2026-12-27: "Confirm requirements: Homebrew Python 3.12, venv+pip, no Caddy, proceed Step 1." Step 1 implemented; actual results in `docs/operations/2026-12-27-iter003-step1-foundation-report.md` (including Celery 5.5/Kombu 5.5 compatibility finding) |
| Not in this task | Dependency installation, package manager choice implementation, Docker image pulls, cleanup/pruning, repository/scaffold files, code, DDL/migrations, tests, Step 2 work |

> This report was prepared before installation to confirm Step 1 requirements; it was produced by read-only environment checks. The owner confirmed it on 2026-12-27 (Homebrew Python 3.12, venv+pip, no Caddy), after which Step 1 was implemented; actual results are in `docs/operations/2026-12-27-iter003-step1-foundation-report.md`. Steps 2–7 remain unauthorised.

## 1. Measured development environment (rechecked 2026-12-27)

| Item | Measured / known value | Implication for Step 1 |
|---|---|---|
| Architecture / OS | Apple Silicon **arm64**; macOS **27.2.1** (build 26B131) | All images/wheels must support linux/arm64 or macOS arm64; verify manifests and pin digests |
| Memory | **16 GiB RAM** (17,179,869,184 bytes) | Minimal local profile only; no Keycloak/heavy observability locally; keep worker concurrency low |
| Internal storage | Owner-stated **256 GB**; data volume `/System/Volumes/Data` **228 GiB** | Volume is nearly full; see below |
| **Free disk now** | **15 GiB available** (186 GiB used of 228 GiB; **93% capacity**) | **Tighter than the ~32 GB reported earlier.** Step 1 is estimated at ~2.3–4.6 GB; owner should confirm headroom/cleanup before installation |
| Python | System **Python 3.11.4**; framework versions 3.10/3.11 present; **Python 3.12 not found** (`which python3.12` empty; not in `/opt/homebrew/bin` or `/usr/local/bin`) | Python 3.12 installation is required for Step 1 (TD-01) and is a new host installation; not performed |
| Package tooling | `pip3` present at `/usr/local/bin/pip3`; `uv` not found; `poetry` not found; Homebrew present at `/opt/homebrew/bin/brew` | Proposed path: Homebrew Python 3.12 + stdlib venv/pip (or owner-approved alternative); package-manager choice requested below |
| Containers | Docker **29.10.2** (build 57d3ebd) at `/Applications/Docker.app`; Docker Compose **v5.8.1**; `colima` not found; `caddy` CLI not found | Docker Desktop already present; no container runtime installation needed; Caddy can be an optional container image |
| Existing Docker usage (read-only) | 11 images total **10.09 GB** (3.476 GB reported reclaimable); 8 active containers; 6 local volumes 578.9 MB; build cache **7.282 GB** (1.446 GB reported reclaimable) | Existing images belong to other workloads; **do not prune/delete anything without owner approval**. Cleanup approval may be needed for comfortable headroom |
| Project files | Only Markdown documentation exists; all skeleton directories empty | No implementation files to preserve; Step 1 scaffold has not started |

Notes: "reclaimable" figures are Docker's own reported values; no cleanup was performed. Existing containers/images are not part of Project 08 and must not be modified by this task.

## 2. Planned dependencies for Step 1 only

Step 1 installs only the local development foundation. Application libraries for later steps (Streamlit/Plotly/Pandas, parser libraries, Playwright/axe-core, k6, OTel/observability stack, Keycloak, pgBackRest) are **not installed in Step 1**; they remain to be pinned when their authorised step is reached. Versions follow Step 4's compatibility matrix; exact patch versions and digests are confirmed at installation and recorded.

### 2.1 Host and container prerequisites

| Dependency | Proposed pin/selection | Status before install | Estimated installed/disk footprint | Notes |
|---|---|---|---|---|
| Python interpreter | **3.12.x** (latest security patch at install) | Not installed; 3.11.4 system present | ~0.25–0.5 GB | Proposed via Homebrew `python@3.12` (Homebrew present) or official installer; owner confirmation requested |
| Package/venv tooling | Python stdlib **venv + pip** with a pinned lock file (proposed); `uv` alternative not installed | pip3 present; uv absent | venv tooling negligible; optional uv ~50–100 MB if chosen | Choice affects lock/install workflow only; no new tool assumed without confirmation |
| PostgreSQL + pgvector image | **pgvector/pgvector:pg17** (PostgreSQL 17 + pgvector 0.8.x; digest pinned at install) | Not pulled | ~0.5–0.8 GB image | Replaces separate Postgres + extension build; verify linux/arm64 manifest and extension version at install |
| Valkey broker image | **valkey/valkey:8-alpine** or `valkey/valkey:8` (digest pinned at install) | Not pulled | ~0.1–0.2 GB | Broker only; PostgreSQL remains workflow/idempotency authority; verify arm64 |
| Caddy image (optional) | **caddy:2-alpine** (optional local TLS ingress) | Not pulled | ~0.05–0.1 GB | May be omitted in Step 1 minimal smoke runs; include only if confirmed needed for local ingress |
| Docker Desktop / Compose | Existing 29.10.2 / v5.8.1 | Present | No new install | No Colima required |

### 2.2 Python packages for the Step 1 foundation

Proposed versions from the approved Step 4 compatibility matrix; pin exact patches in the Step 1 lock file at installation. Estimated aggregate venv footprint ~0.3–0.5 GB (estimate; measure after install).

| Package | Planned version line | Purpose in Step 1 |
|---|---|---|
| fastapi | 0.128.x | API foundation (requires Pydantic v2) |
| uvicorn | current 0.x | ASGI server |
| pydantic / pydantic-settings | 2.x / 2.x | Request models and validated environment configuration |
| sqlalchemy | 2.0.x | PostgreSQL access foundation |
| psycopg | 3.x (binary wheel if available) | PostgreSQL driver |
| alembic | 1.x | Migration tooling foundation (no schema changes in Step 1 beyond migration setup) |
| celery | 5.5.x | Worker/queue foundation |
| kombu | 5.7.x | Celery transport layer (Kombu docs support Redis 6.2+ / Valkey 7.2+) |
| Redis-protocol broker client | current stable as required by Celery/Kombu (pin at install) | Valkey-compatible client |
| httpx | current 0.x | HTTP client foundation |
| structlog | current stable (pin at install) | Structured JSON logging foundation |
| cryptography | current stable (pin at install) | Encryption primitive foundation (no production keys in Step 1) |
| pytest, pytest-cov, pytest-asyncio (if needed) | current stable | Test runner, coverage, async test support |
| ruff | current stable | Lint/format |
| mypy | current stable | Type checking |
| pre-commit | current stable | Git hook runner (no Git operation/commit in this task) |
| testcontainers | current stable | Disposable PostgreSQL/Valkey containers for integration tests |

Deliberately not in Step 1 installs: Streamlit, Plotly, Pandas, pypdf/python-docx/trafilatura/lxml/markdown-it-py/tiktoken, OpenTelemetry SDK/Collector, VictoriaMetrics/Loki/Tempo clients/stores, Playwright/axe-core, k6, Keycloak, pgBackRest, OpenTofu, SOPS/age, and any real LLM/embedding provider SDK. These belong to later authorised steps; no provider or tool is silently selected.

## 3. Disk requirement estimate for Step 1

All figures are **planning estimates, not measured installation results**; actuals will be measured after installation with `df -h`/`du` and recorded in the phase execution log.

| Item | Estimated persistent disk | Notes |
|---|---|---|
| Python 3.12 installation | 0.25–0.5 GB | Interpreter/stdlib; Homebrew or installer footprint |
| Step 1 Python venv + packages | 0.3–0.5 GB | Aggregate; includes wheels cached separately if pip cache retained |
| Container images (pgvector/pgvector:pg17, valkey:8-alpine, optional caddy:2-alpine) | 0.7–1.1 GB | Unpacked image size estimate; pgvector image dominates; verify after pull |
| PostgreSQL data/WAL + Valkey test volumes | 0.5–1.5 GB | Initial local database, WAL, test fixtures; no production data |
| Build cache / temp / logs headroom | 0.5–1.0 GB | Includes Docker build cache growth and temporary test files |
| **Estimated total Step 1 addition** | **~2.3–4.6 GB** | Range estimate; could be lower if images are shared/layers cached |

**Current free disk is 15 GiB.** After a ~2.3–4.6 GB Step 1 addition, projected free space would be roughly **10.4–12.7 GiB** if nothing else grows, against 93% current utilization. Recommendation: keep a safety floor of ≥5 GiB free; if the owner wants more margin, approve cleanup of Docker-reported reclaimable build cache (1.446 GB) and/or unused images (3.476 GB) **before** installation — this report does not delete anything. Even without cleanup the estimated Step 1 need fits in 15 GiB, but disk is the binding local constraint and must be rechecked again immediately before any install.

## 4. Proposed installation sequence after requirements confirmation

1. Owner confirms §2 dependency choices (Python 3.12 install method, venv/pip vs uv, whether Caddy image is included) and disk plan/cleanup approval.
2. Recheck `df -h` immediately before install; record free space in the phase execution log.
3. Install Python 3.12 by the confirmed method; verify `python3.12 --version` and arm64; create project venv; pin Step 1 dependency versions in a lock/requirements file; install into the venv; measure `du` for the venv.
4. Pull pinned linux/arm64 images with exact digests; verify manifests/digests; start the minimal profile (PostgreSQL 17 + pgvector, Valkey 8; Caddy only if confirmed); run foundation smoke checks.
5. Only then create the Step 1 scaffold/config/pre-commit/CI skeleton as defined in the approved plan; no application business logic.
6. Record actual disk usage and deviations; stop at Step 1 review gate. Do not start Step 2 or install later-step dependencies without owner authorisation.

## 5. Open questions and decisions tracked

- All open questions **Q-001..Q-016 remain unresolved** (Q-017 resolved via AM-01). Step 1's foundation dependencies do not require answering them; where later steps depend on them, the plan §3 mapping remains in force and blocks only those steps:
  - Q-002/Q-009 (first-release scope/KBs) — Steps 4–7;
  - Q-005/Q-011 (provider/self-hosting/unavailable behaviour) — Steps 5–6, final acceptance;
  - Q-006/Q-016 (approval roles/quorum/re-auth policy) — Steps 2–3, 7;
  - Q-004/Q-015 (redaction/retention/legal hold) — Steps 2, 5, 7, 8;
  - Q-007 (golden set) — Steps 6, 8;
  - Q-010 (thresholds/conflict policy) — Steps 5–6;
  - Q-012 (source pins) — Step 6 real-source ingestion only;
  - Q-013 (source ownership/governance) — Step 6 platform sources only;
  - Q-008 (monitoring storage/cost) — ITER-004;
  - Q-003/Q-001 (SLOs/efficiency baseline) — ITER-004;
  - Q-014 (historical prompt-truncation note) — tracker record only.
- Additional Step 1 decisions requested: Python 3.12 install method; package manager (stdlib venv+pip proposed vs uv); include/omit optional Caddy image in Step 1; disk cleanup approval (if desired); confirmation that no installation should begin until this report is confirmed.
- Unchanged from the plan: no real provider/SDK, no real preloaded-source ingestion, no golden data, no production credentials/data in development.

## 6. Status and boundary

- **Produced:** read-only environment/disk recheck; Step 1 dependency and disk requirements report; updated tracker/log/prompt records for approval and Step 1 start.
- **Not produced by the pre-installation report:** installed dependencies, pulled images, Python 3.12 installation, venv, scaffold/config/code files, tests, migrations, cleanup/pruning, Step 2 work. (Step 1 was subsequently implemented after owner confirmation; see the implementation report.)
- **Status:** Step 1 implemented and verified — awaiting owner review; see `docs/operations/2026-12-27-iter003-step1-foundation-report.md`. Steps 2–7 remain unauthorised; open questions Q-001..Q-016 remain unresolved. No further installation or code beyond Step 1 was performed.
