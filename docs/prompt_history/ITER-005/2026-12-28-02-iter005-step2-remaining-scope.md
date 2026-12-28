# 2026-12-28 — ITER-005 Step 2 remaining scope (Kubernetes/Helm approval recorded)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-005, Step 2 (remaining scope) |
| Record id | 2026-12-28-02 |
| Mode | Implementation pass (owner-authorised Step 2 scope; no Step 3) |
| Outcome | Kubernetes/Helm validation approval recorded (D-076; D-075 already staging/TLS); SOPS/age template, lock-based SBOM + licence/supply-chain checks, approved parser dependencies and final deployment/operational runbooks completed; `scripts/run_checks.sh --integration` exit 0 (unit 77, integration 60); awaiting owner review |

## Prompt (verbatim)

`````text
Continue PROJECT 08 — ITER-005 Step 2 from the existing tracker.

1. Record owner approval of the completed Kubernetes/Helm validation (D-075).
2. Complete only the remaining Step 2 scope:
   - Staging Docker Compose profiles, Caddy TLS and SOPS/age templates.
   - Hosted CI, SBOM, dependency licence and supply-chain checks.
   - Approved parser dependencies and integrations.
   - Final deployment and operational runbooks.
3. Reuse existing OIDC, Playwright, k6, Toxiproxy, backup/restore and Kubernetes evidence. Do not repeat completed drills.
4. Update requirements.lock only for necessary approved dependencies.
5. Run scripts/run_checks.sh --integration exactly once after final code changes.
6. Validate configuration, CI and SBOM separately where needed.

Preserve all security controls and unresolved Q-001–Q-016. No production deployment, destructive cleanup, unrelated changes or Hermes skill edits. Do not start Step 3.

Report exact changed files, installations, actual test results, remaining blockers and disk space. Stop for owner approval.
`````

## Execution outcome

- Recorded owner approval of the completed Kubernetes/Helm validation in the tracker as D-076 (the tracker's D-075 was already the staging/TLS approval); updated tracker status and the Step 2 report.
- Added `deployment/staging/.sops.yaml.example` and README documentation; re-validated Compose base/staging/staging+observability configs and pinned-image `caddy validate`.
- Installed approved TD-14 parser libraries with `-c requirements.lock`: pypdf 7.4.2, python-docx 1.2.0, trafilatura 2.4.0, lxml 6.2.1, markdown-it-py 4.4.0, tiktoken 0.14.0 plus 7 transitive packages; `requirements.lock` gained those 13 pins only; `pip check` clean.
- Integrated pypdf/python-docx/trafilatura+lxml/markdown-it-py behind `backend/services/parsers.py`; added `backend/services/tokenization.py` with optional tiktoken encoding wired via `RAG_TOKENIZER_ENCODING`.
- Added `scripts/check_supply_chain.py`, `--requirements` lock mode in `scripts/generate_sbom.py`, updated `.github/workflows/ci.yml`; generated/validated CycloneDX 1.5 SBOM (104 locked packages), licence inventory (100 allowed/4 review/0 denied), secret scan 0 findings; OSV lookup recorded 10 unique advisories; report at `docs/operations/2026-12-28-iter005-step2-supply-chain-licence-report.md`.
- Added final deployment and operational runbooks; reused existing OIDC, Playwright/axe, k6, Toxiproxy, backup/restore and Kubernetes evidence without repeating drills.
- Fixed stale Alembic head assertion in `tests/integration/test_step2_data_approval_audit.py` (0013 → 0014) after the first full-check attempt exposed it; reformatted 16 pre-existing Step 2 files (format-only) for the format check.
- Final `scripts/run_checks.sh --integration` exit 0: ruff check pass, 194 files formatted, mypy 69 source files, unit 77 passed, integration 60 passed. Disk 17Gi free.
- Hosted CI not executed (no project Git repository/remote, `gh` unauthenticated); no production deployment, no destructive cleanup, no dependency upgrades, no Hermes skill edits, Step 3 not started; Q-001..Q-016 unresolved.
