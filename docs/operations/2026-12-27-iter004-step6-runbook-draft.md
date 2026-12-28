# ITER-004 Step 6 — Operational Runbook (Draft)

Status: **Draft — awaiting owner approval** (2026-12-27). Thresholds/SLOs, retention, providers and approvers remain unresolved (Q-001..Q-016); do not treat examples as approved values.

## 1. Deployment and promotion
- Build immutable images, run CI quality/integration/security jobs, attach SBOM artifact.
- Record release candidate with pinned required artifacts; bind gate evidence; obtain approved production_release approval for production/staging controlled promotion; deploy; verify with health/smoke/latency/quality checks; mark known-good only after verification.
- Failed verification requires active time-bound verification waiver (APR-08) or approved rollback (R-21).

## 2. Rollback
- Rollback requires approved rollback approval and a known-good target release in the same environment; record failure incident id when post-recovery verification fails. Runbook note: approval-creation workflow gap for rollbacks remains open (Step 5 report).

## 3. Backup and restore drill
- Set PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE and `ALLOW_RESTORE_DRILL=yes` only after owner approval; run `scripts/backup_restore_drill.sh`.
- Script dumps source, restores into a disposable database, compares public table counts, drops the drill database. Schedule/retention and offsite storage (Q unresolved) are not configured.

## 4. Load and failure drills
- k6 scenarios under `tests/load/k6/{steady,ramp,spike,soak}.js`; p95 threshold is enabled only when `RAG_K6_P95_MS` is explicitly provided (no invented SLO). Run with `k6 run tests/load/k6/steady.js`.
- Toxiproxy/failure-injection/worker-kill drills and baseline comparison are not yet wired; no production readiness claim.

## 5. Escalation and evidence
- Preserve approval/audit records, deployment events, verification results, rollback outcome and evidence bundles; route incidents via the Step 4 incident workflow. Pager/notification providers remain unresolved (lacking approved provider config).
