# ITER-004 Step 6 — CI Definitions and Production-Reference Slice Report

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Step 6 (authorised; **verification pass complete with documented deferrals — awaiting owner approval**) |
| Status | **Approved — 2026-12-27** by the project owner (Step 6 approved; Step 7 authorised only) |
| Revision | 0.2 (2026-12-27) |
| Prior approval | Step 5 approved/completed 2026-12-27 |

## Implemented in this slice

- `.github/workflows/ci.yml`: authored GitHub Actions workflow for quality, integration (pgvector PostgreSQL service + checks script), and security/SBOM job (secret scan fallback, SBOM validation/artifact upload). Hosted CI not run (no Git/repo authorization).
- `scripts/generate_sbom.py`: CycloneDX 1.5 JSON SBOM generator from installed distributions; unit tested.
- `deployment/k8s/base/{api,worker,frontend,kustomization}.yaml`: production-reference Kubernetes manifests with probes, non-root/seccomp/drop-ALL/read-only-rootfs security contexts, secretRef-only env (no secret values), resource requests/limits. Authored/parsed only; not kubectl-linted or deployed.
- `tests/unit/test_step6_ci_manifests.py`: SBOM, CI workflow and manifest security checks, k6 script shape and backup script bash syntax checks.
- `tests/load/k6/{lib,steady,ramp,spike,soak}.js`: authored load scenarios; p95 threshold opt-in via `RAG_K6_P95_MS` (no invented SLO); k6 not installed/executed.
- `scripts/backup_restore_drill.sh`: guarded restore drill script (requires `ALLOW_RESTORE_DRILL=yes`, pg_dump/restore into disposable DB, table-count check, cleanup); syntax-checked, not executed against a live database in this turn.
- `docs/operations/2026-12-27-iter004-step6-runbook-draft.md`: draft operational runbook (deploy/promote, rollback, backup/restore, load/failure drills, escalation), explicitly marked draft with unresolved questions.

## Verification pass (2026-12-27)

- Live Celery/Valkey: added `rag.health.ping` worker liveness task and integration test starting a real Celery worker subprocess against an ephemeral `valkey/valkey:8-alpine` broker; ping round-trip passed. Targeted `pytest -q tests/integration/test_containers_smoke.py -k "live_celery or valkey_container" -x`: 2 passed. Targeted ruff/mypy on changed files clean.
- Backup/restore: executed `scripts/backup_restore_drill.sh` inside an ephemeral local `pgvector/pgvector:pg17` container (fresh temp DB, no host data; probe table created then dumped/restored); result: `restore drill passed: tables=1`. Container removed after run; no destructive host operations.
- Deployment checks: `docker compose -f deployment/compose.yaml config` passed; `docker compose -f deployment/compose.observability.yaml config` passed; `kubectl kustomize deployment/k8s/base` passed. No deployment applied and no kubectl/helm server-side lint performed.
- Load/failure: k6 not installed; Toxiproxy CLI/image not available locally; no dependency installs or pulls were performed without approval, so steady/ramp/spike/soak and failure/kill drills were **deferred and not executed**; no baselines fabricated.
- Per owner instruction, the full suite was not repeated; only targeted container/Celery checks and changed-file lint/type checks were run.

## Remaining Step 6 scope (not implemented or deferred)

k6 scenarios authored but deferred (k6 unavailable, no install approval); Toxiproxy failure injections and kill drills deferred; live Celery/Valkey integration; parser dependency approvals; approval-bound delete/bulk re-index and broader config/retention APIs; SOPS/age templates; Caddy/TLS; pgBackRest backup/restore drill; full Compose integration/staging profiles; kubectl/helm lint and runbook; Playwright/axe-core; OIDC authorization-code login; full-stack browser smoke; Q-001..Q-016 unresolved; Step 7 not started.
