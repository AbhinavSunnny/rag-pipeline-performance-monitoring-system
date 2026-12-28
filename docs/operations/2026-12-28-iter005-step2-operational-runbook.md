# ITER-005 Step 2 — Final Operational Runbook

| Field | Value |
|---|---|
| Status | **Final — ITER-005 Step 2 approved 2026-12-28 with reported limitations carried forward.** Outstanding: hosted CI, licence/OSV review, SOPS runtime, full staging stack and external OIDC verification. Supersedes the operational sections of `docs/operations/2026-12-27-iter004-step6-runbook-draft.md`; that draft file is left untouched for history. |
| Scope | Day-2 operations for the local/integration platform: health, identity/sessions, telemetry, detection/alerts, incidents/evidence, releases/rollback, ingestion/retrieval/evaluation, backup/restore, load/failure drills, accessibility baseline, supply chain/SBOM. |
| Not covered | Live production operations, on-call paging providers, production credentials/data, cloud provisioning, real embedding/answering providers, real source ingestion. Q-001..Q-016 remain unresolved; examples are not approved values. |

## 1. Service map and ports

- PostgreSQL 17/pgvector (`127.0.0.1:5433`, local) with Alembic schema through `0014_oidc_sessions`; separate `rag_eval` database/role in the same local cluster for evaluation (schema/role/RLS isolation, not a physically separate server).
- Valkey 8 (`127.0.0.1:6380`, local) as Celery broker; named `ingestion` queue, PostgreSQL remains authoritative for job/stage checkpoints.
- FastAPI API (`127.0.0.1:8000`, staging exposes `8000` internally); Streamlit UI (`127.0.0.1:8501`, staging `8501` internally); Caddy TLS ingress (`127.0.0.1:8443` HTTPS, `8080` redirect) in the staging profile.
- Optional observability overlay (`--profile observability`): OpenTelemetry Collector, VictoriaMetrics/Loki/Tempo services pinned in `deployment/compose.observability.yaml` (AGPLv3 components; start only with approval).

## 2. Health, readiness and dependency states

- `/health` and `/ready` remain the stable probes. `/ready` returns `200 {"status":"ready"}` when healthy and `503` `dependency_degraded` when PostgreSQL (or another registered dependency) is unavailable; recovery is automatic without restarting the API (verified in the Toxiproxy PostgreSQL outage drill).
- Internal health registry states are `unknown`, `healthy`, `degraded`, `unhealthy` with last-success timestamps; telemetry gap states are `no_data`, `stale`, `degraded`, `healthy`. Detailed health is exposed only through authorised Operations API endpoints with capability checks.
- Startup order: `migrate` one-shot (`alembic upgrade head`) must complete before API/worker; API must be healthy before the frontend and Caddy start.

## 3. Identity, sessions and secrets

- OIDC authorization-code flow with PKCE (S256), state/nonce, JWKS signature verification, issuer/audience/expiry/algorithm checks, persistent single-use login transactions and subject-to-active-actor mapping (no provisioning).
- Server-side opaque `api_session` rows: HttpOnly/Secure/SameSite cookie `rag_session`, CSRF token required for cookie-authenticated unsafe methods, absolute/idle expiry configurable through settings, `POST /api/v1/auth/logout` revokes the session. Existing Bearer tokens remain supported. Provider tokens are never returned to the browser.
- Session idle/warning timeouts and reauthentication policy TTL are unresolved policy questions (`Q-016`): no defaults are invented; missing values fail closed as dependency errors where required.
- Reauthentication proofs: HMAC secret supplied only via `RAG_REAUTH_HMAC_SECRET` or a `chmod 600` file (`RAG_REAUTH_HMAC_SECRET_FILE`), >=32 bytes, exactly one source, no default. Raw prompt/response encryption key has the same fail-closed provisioning (`RAG_RAW_CONTENT_ENCRYPTION_KEY`/`_FILE`).
- Rotation: replace the secret file/secret value on the deployment host, restart the API/worker; existing HMAC proofs become invalid and sessions remain resolvable unless explicitly revoked. Only self-logout is implemented — there is no admin bulk session-revocation route yet (recorded limitation).

## 4. Telemetry and observations

- OTel SDK instrumentation (FastAPI, SQLAlchemy, httpx, Celery) with bounded queues, drop counters and error-biased sampling; exporters `memory`, `console`, `otlp`, `none`; staging sets `otlp` to `http://otel-collector:4318`.
- Emit-side redaction allowlists safe attributes and drops auth/cookie/query/URL/raw prompt-response/evidence/statement keys, masking Bearer tokens in free text. Structured logs recursively redact sensitive keys.
- Operations API returns explicit `partial`/`not_implemented`/`not_configured`/`no_data` states rather than zeros. No SLO thresholds or burn-rate values are configured (`Q-001`, `Q-003` unresolved); alerting rules therefore require explicit caller-supplied thresholds/baselines.

## 5. Detection, alerting and suppression

- Rule policies are explicit only: threshold (numeric threshold + operator), baseline (approved baseline + deviation percent/direction), trend (trend delta/direction plus previous/baseline); missing metrics/baselines yield `no_data`/`missing_baseline`/`invalid_policy`, never fabricated alerts.
- Rule create/PATCH creates a `config_change` approval and change record; the rule stays disabled until the approved binding is applied via `POST /api/v1/config-changes/{id}/apply`. Approvals require bound validation gates; the schema-validation gate is deterministic and is not independent evidence.
- Alert lifecycle transitions are allowlisted and append-only audited; dispositions require reviewer, classification and cause. Suppressions require `starts_at`/`expires_at` with `expires_at > starts_at` and APR-04 approval; auto-expire is swept; extensions create a fresh approval and suppression row. No open-ended suppression.
- Notification adapters are bounded local test sink/webhook/SMTP with isolated failures and audit; a real pager/provider remains unresolved.

## 6. Incidents, evidence and audit

- Manual incidents require `reported_by_actor_id`; alert-triggered incidents require linked alerts. Timeline events and annotations are append-only and ordered; corrective actions are transition-audited.
- Evidence bundles go pending -> items -> validate (reference existence, DB-computed manifest digest, validation record, immutable after validation). Exports are append-only immutable rows; export before validation returns `409 evidence_not_ready`.
- Raw export requires `approval_id` plus an active grant bound to an approved `raw_content_access` request; redacted export returns manifest/item metadata only and writes a redacted audit entry. Preserve evidence bundles and audit-chain anchors (signed Ed25519 anchors; verify chain and anchors before investigations close).

## 7. Releases, verification, waivers and rollback

- Promotion fails closed: failed bound gates return `gate_not_passed`; production/controlled stages require an approved `production_release` binding (`approval_required`); failed environment verification requires an active unexpired waiver or approved rollback (`waiver_required`).
- `POST /api/v1/releases/{release_id}/verify` supports read-only database probes (`include_read_only_probes: true`) over pinned artifact roles, failed gates and linked validated evidence. Live external probes are not implemented (`Q-002` unresolved).
- Waivers are time-bound and approval-gated; rollback targets must be same-tenant known-good, same-environment, and `verified` requires `verification_result='pass'` and completion time. Rollback request creation mints a pending `rollback` approval bound to the rollback record; the approval hook activates it to `executing` and appends a deployment event.
- Streamlit "Releases & Rollbacks" view exposes list/request/verify/rollback using the same server-side capability and approval enforcement; it was not browser-smoke-tested in the Step 1 continuation.

## 8. Knowledge bases, ingestion, retrieval and evaluation

- Upload formats now use the approved TD-14 parser libraries: **pypdf** for PDF, **python-docx** for DOCX, **trafilatura + lxml** for HTML main content (deterministic stdlib fallback recorded as warning `fallback_stdlib_html` when no main content is found), **markdown-it-py** for Markdown, stdlib for TXT/CSV/JSON.
- Token counting defaults to deterministic whitespace words for the local test provider; set `RAG_TOKENIZER_ENCODING` (for example `cl100k_base`) to count with tiktoken when the configured model tokenizer matches. A bad/unavailable encoding fails closed with `tokenizer_unavailable`.
- Quarantine reason codes include `unsupported_format`, `invalid_encoding`, `corrupt_document`, `empty_extraction`, `empty_file`, `file_too_large`, `missing_metadata`, `file_unavailable`; DLQ after max attempts, resume skips succeeded stages, reconciliation records repairs. Duplicate content digest is a no-op.
- Index activation supersedes prior active index versions (one active per document); old chunks stay resolvable. Only single-document `POST /api/v1/documents/{doc_id}/reindex` exists; **bulk re-index remains blocked** by the approved contracts (no bulk endpoint or action/target mapping).
- Retrieval/answering uses the deterministic test embedding and extractive test provider only; production provider/model/thresholds are unresolved (`Q-005`, `Q-007`, `Q-010`, `Q-011`). Citations are exact-slice validated; unsupported claims are dropped; provider failure returns 503 with no answer row.
- Evaluation runs against an exact production index version read-only in the separate `rag_eval` database/role; gate thresholds must be explicit (no defaults). Fixture sources only; real source pins/licences are unresolved (`Q-012`, `Q-013`).
- Config/retention: `GET /api/v1/retention-policies` and `PUT /api/v1/retention-policies/{policy_id}` (creates a pending `config_change`; apply through `/config-changes/{id}/apply`); no retention duration defaults invented (`Q-006`, `Q-008`). Document deletion is approval-bound soft-delete (`deletion_purge`), never physical purge; the applicable retention duration/approvers remain unresolved.

## 9. Backup and restore

- Run `scripts/backup_restore_drill.sh` with `PGHOST`/`PGPORT`/`PGUSER`/`PGPASSWORD`/`PGDATABASE` set and `ALLOW_RESTORE_DRILL=yes` only after owner approval; without the guard it exits 3. The script dumps the source database, restores into a disposable `restore_drill_%` database, compares the ordered public base-table list and per-table row counts, and drops the disposable database on exit.
- Verified in Step 2 against the current schema head `0014_oidc_sessions`: `restore drill passed: tables=94 rows=8`, guard refusal exit 3, cleanup left 0 `restore_drill_%` databases.
- Limitations: local logical dump/restore inside the same PostgreSQL cluster with synthetic rows; no pgBackRest/PITR, offsite storage, encryption-key backup, cross-cluster role creation or object-store/raw-content file backup. Schedule, retention cadence and offsite target are unresolved.

## 10. Load and failure drills

- k6 scenarios live in `tests/load/k6/{steady,ramp,spike,soak}.js`; p95 thresholds are applied only when `RAG_K6_P95_MS` is explicitly set (no SLO invented). Verified results against local FastAPI + ephemeral PostgreSQL 17/pgvector, `/health` only with 1s sleep per iteration:

| Run | Requests | Checks | HTTP failures | Avg | p90 | p95 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|
| steady (2 VUs, 30s) | 60 | 60/60 | 0 | 6.26 ms | 7.36 ms | 8.72 ms | 9.28 ms |
| ramp (15s->2->0) | 38 | 38/38 | 0 | 4.13 ms | 4.74 ms | 5.80 ms | 5.82 ms |
| spike (20s, up to 10 VUs) | 102 | 102/102 | 0 | 4.92 ms | 5.85 ms | 6.14 ms | 57.84 ms |
| soak (1 VU, 2m) | 120 | 120/120 | 0 | 4.28 ms | 5.61 ms | 5.98 ms | 6.59 ms |

  Spike recorded 8 dropped iterations (arrival-rate scheduling under the 1s sleep), not server errors. These runs are `/health` only and not capacity/SLO evidence.
- Toxiproxy failure/kill drills live in `tests/integration/test_step2_failure_drills.py` and require `toxiproxy-server` (`toxiproxy 2.13.0` installed via Homebrew) and Docker. Verified 4 passed: Valkey broker outage/reconnect with queued `rag.health.ping` work, PostgreSQL outage `/ready` 503 `dependency_degraded` -> 200 recovery without API restart, API SIGKILL then replacement ready, worker SIGKILL then replacement drains the queued task. Limitations: disable/enable outages only, ping tasks not mid-ingestion kills, local ephemeral containers only.

## 11. Accessibility baseline

- `tests/e2e/test_accessibility_baseline.py` visits all 17 Streamlit views against the read-only mock API with axe WCAG 2.22 AA tags and fails on any critical/serious violation outside three documented Streamlit theme contrast signatures. Baseline: 0 critical, 30 serious `color-contrast` nodes; known ratios: sidebar session timer 3.81:1, `st.caption` helper text 3.88:1, Audit `st.json` token 3.87:1. Re-run: `.venv/bin/pytest -q tests/e2e/test_accessibility_baseline.py -x`. Automated axe checks do not certify WCAG 2.2 AA; manual keyboard/screen-reader checks remain required.

## 12. Supply chain, SBOM and licence review

- Generate SBOM: `.venv/bin/python scripts/generate_sbom.py --requirements requirements.lock --output dist/sbom.cdx.json` (CycloneDX 1.5, 104 locked components; venv-only Playwright/Streamlit tools excluded).
- Validate: `.venv/bin/python scripts/check_supply_chain.py --requirements requirements.lock --licences-out dist/licence-inventory.json --sbom dist/sbom.cdx.json --secret-scan`; add `--osv` for a real OSV advisory lookup (network; reports explicit `unavailable` on failure).
- Recorded licence review list (no denied licences, 100 allowed, 4 review): `psycopg==3.3.11` and `psycopg-binary==3.3.11` (LGPL-3.0-only); `certifi==2026.11.20` and `pathspec==1.1.1` (MPL-2.0). Legal/distribution review is an owner decision.
- Recorded OSV advisories on pinned packages (no upgrade made): `cryptography==46.0.7` (GHSA-537c-gmf6-5ccf, CVE-2026-69247/GHSA-g6cj-pr64-35w5, CVE-2026-69249/GHSA-jwv3-5hgf-82ww, CVE-2026-69248/GHSA-m2h6-j472-rp4c), `pytest==8.4.2` (CVE-2025-71176/GHSA-6w46-j5rx-g56g), `starlette==0.52.1` (CVE-2026-54283/GHSA-82w8-qh3p-5jfq, CVE-2026-48710/GHSA-86qp-5c8j-p5mr, CVE-2026-54282/GHSA-jp82-jpqv-5vv3, CVE-2026-48818/GHSA-wqp7-x3pw-xc5r, CVE-2026-48817/GHSA-x746-7m8f-x49c). Fixed versions reported by OSV are in the supply-chain report; upgrades require owner approval.
- Hosted CI (`.github/workflows/ci.yml`) is authored and statically validated but not executed: no project Git repository/remote exists and `gh` is unauthenticated. Run the three job command sets locally or from a hosted repository after authorisation.

## 13. Escalation and evidence handling

1. Check `/ready` and the Operations API health view; identify whether the dependency state is degraded/unhealthy or telemetry is `no_data`/`stale`.
2. For dependency outages, follow the Toxiproxy-verified behaviour: let `/ready` reflect `dependency_degraded`; restore PostgreSQL/Valkey connectivity; confirm recovery without restart; investigate broker backlog/reconnect.
3. For incidents, open or link an incident, record timeline events and annotations, and collect an evidence bundle with typed references; validate it before export.
4. For releases, attach gate evidence; never bypass failed gates. If verification fails and production impact requires time, request an approval-bound time-limited waiver or an approved rollback; preserve deployment events and rollback outcome.
5. Never paste secrets, raw prompts/responses or provider tokens into tickets or logs. Use redacted evidence exports; raw access requires an approved request and active grant.
6. Notify via approved channels; pager/notification provider selection is unresolved (`Q-009`/`Q-015` etc.), so escalation targets remain owner-supplied.

## 14. Known limitations and unresolved questions

- Local/integration verification only; no production deployment, HA validation, resource telemetry baseline, real IdP, real S3 object-lock store, real provider, real sources or production SLO/retention/approver values.
- Single-document re-index only (bulk re-index blocked); admin session revocation missing; full stack browser smoke not run in this pass; external probe targets unresolved.
- Supply-chain licence/OSV findings and hosted CI blockage require owner decisions.
- Q-001..Q-016 remain unresolved and tracked by the owner; do not treat runbook examples as approved values.
