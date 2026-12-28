# ITER-003 Step 1 — Local Development Foundation Implementation Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 Implementation Phase 1 — **Step 1 only** (local development foundation) |
| Document status | **Approved — 2026-12-27** by the project owner: Step 1 complete; Step 2 complete — awaiting owner review (Steps 3–7 not authorised) |
| Revision | 0.1 (2026-12-27) — Step 1 implementation and verification report; owner approval recorded 2026-12-27; Step 2 report: `docs/operations/2026-12-27-iter003-step2-data-audit-approval-report.md` |
| Approval | Approved 2026-12-27 by the project owner ("Correct Step 4's Kombu compatibility entry to 5.5.x for Celery 5.5.x. Preserve all other technology decisions and installed packages. Record the narrow documentation correction. Then approve Step 1 and begin Step 2 only. No unrelated files, skill changes, installations, cleanup or Git operations. Stop for owner review.") |
| Date | 2026-12-27 |
| Owner confirmation | 2026-12-27: "Confirm requirements: Homebrew Python 3.12, venv+pip, no Caddy, proceed Step 1." |
| Basis | Approved ITER-003 plan (2026-12-27); Step 1 requirements report `docs/iterations/2026-12-27-iter003-step1-foundation-requirements.md`; approved ITER-002 baseline |

> Step 1 only has been implemented. The local minimal foundation is installed and verified; no application/business logic, data schema/migrations, API implementation, ingestion/retrieval/answering, UI, full observability platform or Steps 2–7 work was started.

## 1. What was installed

Owner-confirmed options: **Homebrew Python 3.12**, **venv + pip**, **no Caddy**.

| Item | Installed/selected | Notes |
|---|---|---|
| Python | **3.12.16** via Homebrew (`/opt/homebrew/bin/python3.12`) | Homebrew Cellar size 78 MB; earlier system Python 3.11.4 untouched |
| Virtual environment | `.venv/` (189 MB measured) | Created from Python 3.12.16; pip upgraded; exact lock at `requirements.lock` (72 lines) |
| Python packages | 72 locked lines; direct deps pinned in `pyproject.toml` ranges, installed exact versions in `requirements.lock` | `pip check`: "No broken requirements found." |
| Container runtime | Existing Docker 29.10.2 / Compose v5.8.1 | Not reinstalled |
| PostgreSQL 17 + pgvector image | `pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061` | arm64; 711 MB unpacked; `vector` extension available in image (checked via `pg_available_extensions`; extension creation/schema belongs to Step 2) |
| Valkey image | `valkey/valkey:8-alpine@sha256:082126f460d612af52b7266ca1b20e870a2f03487c680fabd1d6c053f6d2d6b1` | arm64; 63.9 MB unpacked |
| Caddy | **Not installed / not pulled** | Per owner confirmation; Compose contains no Caddy service |

### 1.1 Actual installed Python versions (key packages)

| Package | Installed version |
|---|---|
| fastapi | 0.128.8 |
| uvicorn | 0.58.0 |
| pydantic / pydantic-settings | 2.14.4 / 2.16.4 |
| sqlalchemy | 2.0.59 |
| psycopg / psycopg-binary | 3.3.11 / 3.3.11 |
| alembic | 1.20.1 |
| celery | 5.5.3 |
| kombu | **5.5.4** |
| redis | 6.4.0 |
| httpx | 0.29.0 |
| structlog | 25.5.0 |
| cryptography | 46.0.7 |
| pytest / pytest-cov / pytest-asyncio | 8.4.2 / 6.3.0 / 1.5.0 |
| ruff / mypy / pre-commit | 0.17.8 / 1.20.2 / 4.7.0 |
| testcontainers | 4.16.0 |

## 2. Compatibility finding — Celery/Kombu correction needed

During installation, pip reported a real dependency conflict with the Step 4 compatibility matrix:

- Step 4 §5 proposed **Celery 5.5.x + Kombu 5.7.x**.
- **Celery 5.5.3 (and 5.5.0–5.5.2) requires `kombu>=5.5.2,<5.6`**; Kombu 5.7.x cannot be installed with Celery 5.5.x.
- Step 1 therefore installed **Celery 5.5.3 with Kombu 5.5.4**, which resolves and passes `pip check`. Celery/Valkey connectivity is exercised by the integration test broker config foundation only; full task execution belongs to Steps 4–5.
- The approved Step 4 document was **not modified** in this Step 1 task. This discrepancy should be corrected in the Step 4 compatibility matrix (Kombu 5.5.x, not 5.7.x) via a future owner-approved amendment; the Step 1 report records it for the owner.
- No other installation conflict occurred. `pgvector` extension version within the pinned `pg17` image is not asserted here; extension enablement/version verification belongs to Step 2 schema work (Step 4 expected 0.8.x).

## 3. Disk usage recheck and actual result

| Checkpoint | Filesystem | Size | Used | **Avail** | Capacity |
|---|---|---|---|---|---|
| Before Step 1 installs (2026-12-27) | `/System/Volumes/Data` | 228 GiB | 186 GiB | **15 GiB** | 93% |
| After Python 3.12 + venv + image pulls | `/System/Volumes/Data` | 228 GiB | 187 GiB | **14 GiB** | 94% |
| After checks/caches (current) | `/System/Volumes/Data` | 228 GiB | 187 GiB | **13 GiB** | 94% |

- Actual installed footprint: Python Cellar 78 MB; `.venv` 189 MB; pulled images 711 MB + 64 MB = 775 MB; additional Homebrew dependencies and caches account for the remainder of the observed reduction (roughly ~2 GB total observed from before installs to current 13 GiB free).
- The Step 1 estimate was ~2.3–4.6 GB; actual consumption so far is lower than the upper estimate but **free disk is now 13 GiB (94% full)** and remains a tight constraint. No cleanup/pruning was performed; existing unrelated Docker images/build cache were untouched. Continue to monitor free disk before each later-step installation.
- No Compose volumes or containers remain after verification (`docker compose down -v` completed); only the two Step 1 images remain cached for later steps.

## 4. Files created in Step 1

Foundation/config:
- `pyproject.toml` (project metadata, dependency ranges, Ruff/mypy/pytest configuration)
- `requirements.lock` (72 exact pinned lines from the Step 1 venv)
- `.python-version` (`3.12`), `.gitignore`
- `rag/__init__.py`, `rag/config.py` (Pydantic Settings local defaults; env prefix `RAG_`; untracked `configs/local.env`)
- `backend/__init__.py`, `mlops/__init__.py`, `evaluation/__init__.py` (package placeholders)
- `configs/local.env.example` (local-only values; no production secrets)
- `deployment/compose.yaml` (minimal profile: PostgreSQL 17+pgvector digest-pinned and Valkey 8 digest-pinned; no Caddy)
- `.pre-commit-config.yaml`, `scripts/run_checks.sh`, `.github/workflows/ci.yml` (skeleton only; no Git operations)
- `tests/unit/test_config.py`, `tests/unit/test_foundation.py`, `tests/integration/test_containers_smoke.py`
- `README.md` (local setup/smoke commands)

Documentation/audit:
- `docs/operations/2026-12-27-iter003-step1-foundation-report.md` (this report)
- `docs/iteration_tracker.md` (Step 1 status, D-033, change log)
- `docs/phase_execution_log.md` (Entry 022)
- `docs/prompt_history/ITER-003/2026-12-27-03-iter003-step1-confirmed-implemented.md`
- `docs/iterations/2026-12-27-iter003-step1-foundation-requirements.md` (status updated to confirmed/completed)

No application business logic, API endpoints, database schema/migrations, OpenAPI artefact or Step 2–7 files were created. `.venv/` and tool caches are local untracked artifacts ignored by `.gitignore`.

## 5. Verification evidence

| Check | Command | Result |
|---|---|---|
| Dependency consistency | `.venv/bin/pip check` | `No broken requirements found.` |
| Lint | `.venv/bin/ruff check .` | `All checks passed!` |
| Format | `.venv/bin/ruff format --check .` | `47 files already formatted` |
| Types | `.venv/bin/mypy` | `Success: no issues found in 5 source files` |
| Unit tests | `.venv/bin/pytest -q -m "not integration"` | `5 passed` |
| Integration tests | `.venv/bin/pytest -q -m integration -s` | `2 passed` — pgvector/pgvector:pg17 container: `SELECT 1` = 1 and `vector` in `pg_available_extensions`; Valkey container: `PING` → `True` |
| Compose validation | `docker compose -f deployment/compose.yaml config -q` | exit 0 |
| Compose smoke | `docker compose ... up -d --wait`, psql, valkey-cli, `down -v` | both services healthy; psql returned `1` for `SELECT 1` and `1` for `vector` availability; Valkey returned `PONG`; containers/volumes removed cleanly |
| Pre-commit config | `.venv/bin/pre-commit validate-config` | exit 0 (hooks not installed; no Git operation) |
| Full check script | `scripts/run_checks.sh` | pass (ruff/format/mypy/unit) |

Notes/deviations:
- Added `pythonpath = ["."]` to pytest configuration because the console-script pytest entry did not include the repository root; unit tests now import packages reliably without editable install.
- A unit test initially checked static port strings; it was corrected to assert the environment-expanded Compose port mappings; final checks pass.
- No Docker cleanup or image deletion of unrelated workloads occurred.
- Open questions Q-001..Q-016 remain unresolved; Q-017 resolved only via approved AM-01. Step 1 foundation does not answer any of them.

## 6. Boundary and next step

- **Done:** Step 1 local development foundation (Python 3.12, locked venv, minimal PostgreSQL 17+pgvector/Valkey 8 Compose profile without Caddy, package/config/test/check/CI skeleton, smoke verification).
- **Not done:** Step 2 (data layer, audit and approval core), Steps 3–7, any business logic, migrations/DDL, API implementation, UI implementation, real providers/sources, full Reliability Platform, production/staging deployment, dependency installation beyond the Step 1 set, disk cleanup.
- **Status:** Step 1 **complete — awaiting owner review/approval**. Step 2 is not authorised and not started. Owner action requested: review Step 1 verification report and, if acceptable, authorise Step 2; also consider approving a Step 4 compatibility correction for Kombu 5.5.x (Celery 5.5 constraint).
