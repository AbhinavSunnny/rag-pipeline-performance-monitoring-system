# ITER-005 Step 2 — Hardening Verification Report (Accessibility Slice)

| Field | Value |
|---|---|
| Status | **Approved — 2026-12-28** by owner with all reported limitations explicitly carried forward (accessibility slice, backend OIDC session foundation, Streamlit OIDC wiring, full-stack PostgreSQL browser smoke, all-view accessibility baseline, k6 steady/ramp/spike/soak runs, Toxiproxy failure/kill drills, backup/restore drill verification, staging/integration Compose profile + TLS, server-side kubectl/helm lint, SOPS/age template, hosted CI definition + lock-based SBOM + dependency licence/supply-chain checks, approved parser dependency integrations and final deployment/operational runbooks); Step 2 complete; hosted CI, licence/OSV review, SOPS runtime, full staging stack and external OIDC verification recorded outstanding; Step 3 approved 2026-12-28; **ITER-005 closed 2026-12-28** by owner decision with blocked/pending criteria and outstanding obligations carried forward; production promotion not approved |
| Authorisation | Step 2 installs/pulls/Git authorised 2026-12-27 (D-066); isolated slice only |

## Implemented slice

- Added `tests/e2e/test_releases_accessibility.py` (one focused Playwright + axe-core test): starts existing Streamlit app against a read-only mock API (temp-patched to return empty `/releases` and `/retention-policies`), opens Releases & Rollbacks via sidebar navigation, verifies Request promotion / Verify deployment (read-only probes) / Request rollback render, checks keyboard focus reaches an interactive control, and runs axe WCAG 2.2 AA checks.
- Installed venv-only tools (requirements/lock untouched): `playwright`, `axe-playwright-python`; Playwright Chromium headless shell/browser downloaded to local cache.

## Actual targeted test result

Command: `.venv/bin/pytest -q tests/e2e/test_releases_accessibility.py -x`
- Final result: **1 passed** (exit 0).
- Earlier attempts exposed and fixed fixture/test issues (missing mock releases route; strict locator; AxeResults API shape).

## Known accessibility issue

- Axe reports **serious `color-contrast` on Streamlit sidebar session timer** (`Session active for Ns.`): foreground `#7f7e7d` on `#f8f8f7`, contrast ratio **3.81:1**, below WCAG 2.2 AA 4.5:1 for 14px normal text. This is a pre-existing Streamlit/sidebar caption outside the Releases view; recorded, not fixed in this slice. The test excludes only this known issue and fails on any other serious/critical WCAG 2.2 AA violation.

## Files changed

- `tests/e2e/test_releases_accessibility.py` (new)
- `docs/operations/2026-12-27-iter005-step2-hardening-verification-report.md` (new)
- `docs/iteration_tracker.md`

## Not done / limitations

- Full suite not run (per instruction); no OIDC, k6, Toxiproxy, CI, full-stack PostgreSQL browser smoke or unrelated feature work.
- Accessibility smoke uses read-only mock API, not PostgreSQL-backed full stack; no full WCAG certification claimed.

## OIDC authorization-code helper slice (2026-12-27)

- Added `rag/oidc.py`: authorization-code + PKCE (S256) session URL builder with state/nonce; callback state/code validation; token-endpoint code exchange; id_token nonce/expiry claim check. HTTPS-or-localhost endpoint restriction; errors typed `OidcError`.
- Added `tests/unit/test_step2_oidc_helpers.py` (2 tests) using a local HTTP token endpoint fixture.
- Targeted verification: `.venv/bin/ruff check` passed; `.venv/bin/pytest -q tests/unit/test_step2_oidc_helpers.py -x` → **2 passed**.
- Limitations: helpers are not yet wired into FastAPI session/cookie login or Streamlit auth-code redirect/callback; id_token signature verification is **not** in this helper (must be validated separately against trusted JWKS/public key); no logout/session revocation flow. Full OIDC authorization-code login remains open.

## OIDC login route slice (2026-12-27)

- Added `GET /api/v1/auth/oidc/login` (302 redirect with PKCE/state/nonce) and `GET /api/v1/auth/oidc/callback` (single-use state, code exchange, nonce/expiry check, returns provider tokens) in `backend/api/oidc_routes.py`; registered in `backend/api/app.py`.
- Added `Settings` fields `oidc_client_id`, `oidc_client_secret`, `oidc_authorization_endpoint`, `oidc_token_endpoint`, `oidc_redirect_uri`; endpoints fail closed with 503 when client/authorization/token config is absent.
- Added `tests/unit/test_step2_oidc_login_routes.py`; targeted test `pytest -q tests/unit/test_step2_oidc_login_routes.py -x` → **1 passed**; targeted ruff check passed.
- **Security/limitations (not full production login)**: pending state is in module memory (single-process local slice); token response returns provider tokens in JSON rather than setting an HttpOnly session cookie/internal API token; `id_token` signature is NOT verified (only nonce/expiry claims); Streamlit has not been wired to redirect/callback; API principal still accepts only existing Bearer tokens. Do not treat this as production authentication.

## Backend OIDC session foundation (2026-12-28)

Implemented the persistent backend OIDC authorization-code + PKCE login flow and server-side opaque cookie sessions while preserving existing Bearer authentication, RLS, least-privilege roles and approval controls.

### Changes

- `rag/config.py`: added `oidc_jwks_uri` and `oidc_tenant_claim` settings.
- `backend/api/auth.py`: added `IdTokenClaims`, `OidcIdTokenValidator` (cached JWKS fetch, RSA/Ed25519 JWK parsing, signature/algorithm/issuer/audience/nonce/expiry validation), and dev-issuer `issue_id_token`/`jwks` helpers for tests.
- `backend/api/oidc_routes.py`: replaced module-memory pending state with persistent single-use login transactions bound to a browser-binding cookie; added strict ID-token validation, subject-to-active-actor mapping with no provisioning, persistent API session creation, HttpOnly/Secure/SameSite cookies, response payload without provider tokens, and `POST /api/v1/auth/logout` with CSRF/revocation.
- `backend/api/context.py`: `get_principal` now resolves either existing Bearer tokens or server-side `rag_session` cookies; cookie auth enforces revocation, absolute expiry, configured idle expiry, active actor/tenant, verified issuer and CSRF token for unsafe methods. Tenant identity comes only from the session record, never request headers/query params.
- `backend/api/app.py`: wires `OidcIdTokenValidator` from JWKS configuration (optional injection hook for tests).
- `backend/db/sessions.py` (new): hashed-token persistence helpers for login transactions, subject/actor mapping, session create/resolve/touch/revoke.
- `backend/db/migrations/versions/0014_oidc_sessions.py` + `backend/db/sql/0014_oidc_sessions.sql` (new): additive migration on `0013_retention_policy` adding `oidc_login_transaction`, `api_session`, tenant RLS on `api_session`, security-definer hashed lookups/atomic consume, and least-privilege grants (no direct `rag_app` table access to login transactions).
- `docs/api/openapi-3.1-draft.json`: regenerated to include the OIDC/login/logout routes and existing paths.
- Tests updated/added: `tests/unit/test_step2_oidc_security.py` (new), `tests/unit/test_step2_oidc_login_routes.py` (updated fail-closed checks), `tests/integration/test_step2_oidc_sessions.py` (new full-flow/PostgreSQL security tests).
- `docs/operations/2026-12-27-iter005-step2-hardening-verification-report.md`: this update.

### Actual targeted test results

- `.venv/bin/pytest -q tests/unit/test_step2_oidc_security.py tests/unit/test_step2_oidc_login_routes.py tests/unit/test_step2_oidc_helpers.py -x` → **5 passed** (exit 0).
- `.venv/bin/pytest -q tests/integration/test_step2_oidc_sessions.py -x` → **5 passed** (exit 0); exercises migration upgrade to head, login/callback/PKCE, cookie attributes, invalid signature/issuer/audience/nonce/expiry, state replay/binding/expired state, no provisioning, tenant isolation/RLS, CSRF, logout, revocation, expiry/idle expiry and Bearer compatibility.
- `.venv/bin/pytest -q tests/unit/test_step3_security.py tests/unit/test_config.py tests/integration/test_step3_api_identity.py -x` → **13 passed** (exit 0) confirming existing Bearer/approval/identity behaviour remains intact.
- `.venv/bin/pytest -q tests/unit/test_step3_openapi.py -x` → **1 passed** (exit 0) after OpenAPI regeneration.
- `.venv/bin/ruff check` on changed Python files → passed (no findings).

### Remaining security limitations

- Provider access/refresh tokens are used only server-side during code exchange and are never persisted or returned to the browser; however there is no refresh-token/offline-session flow, OIDC back-channel logout, IdP token introspection/revocation check, or session binding to the IdP `sid`.
- `code_verifier` is stored in the transient persistent login transaction for callback exchange (protected by DB access controls and security-definer functions; not separately encrypted at rest).
- Session idle timeout is enforced only when `session_idle_timeout_seconds` is explicitly configured (Q-016 remains unresolved; no default invented); absolute expiry is bounded by the verified ID-token `exp`. CSRF token is session-scoped and returned in the login response for client storage; no rotation/refresh flow and Streamlit wiring is not implemented in this slice.
- OIDC login/callback endpoints rely on existing general limits; no dedicated login-state rate limit/abuse control beyond bounded 600s single-use state and DB lookup hashing.
- Browser cookies are always `Secure` (local HTTP browser use requires HTTPS or an approved local TLS setup); cookie name is `rag_session`/`rag_oidc_login` without `__Host-` prefix.

## Streamlit OIDC login wiring (2026-12-28)

Wired the Streamlit thin client to the server-side backend OIDC flow while keeping bearer-token compatibility.

### Changes

- `frontend/streamlit_app/oidc_auth.py` (new): safe callback query-parameter parsing, safe HTTPS/localhost redirect markup with HTML escaping, authorization-URL state extraction, and a TTL single-use server-side pending-login store keyed by OIDC state.
- `frontend/streamlit_app/api_client.py`: added `start_oidc_login()`, `complete_oidc_login()` and `logout()`; holds opaque `rag_session`/`rag_oidc_login` cookies and CSRF token only server-side; sends `X-CSRF-Token` on cookie-authenticated mutations; keeps existing bearer token path; maps `unauthenticated` 401 responses to `SessionExpiredError`; redacts all session/CSRF values from `repr`.
- `frontend/streamlit_app/app.py`: handles OIDC callback query params via `POST`-free server-side callback exchange, clears callback query params, shows OIDC sign-in control when unauthenticated, shows sign-out for cookie sessions, and adds 400 callback errors to the visible error state.
- `frontend/streamlit_app/ui_core.py`: updated the Overview empty-state message to mention OIDC sign-in.
- `tests/unit/test_step2_streamlit_oidc.py` (new): pending-store TTL/replay/redirect safety, mocked backend login-callback-CSRF-logout flow, no token leakage in metadata/repr, and app login-button/callback wiring with a fake Streamlit UI.

### Actual targeted test results

- `.venv/bin/pytest -q tests/unit/test_step2_streamlit_oidc.py tests/unit/test_step7_instrumentation_ui.py -x` → **9 passed** (exit 0).
- `.venv/bin/ruff check frontend/streamlit_app/oidc_auth.py frontend/streamlit_app/api_client.py frontend/streamlit_app/app.py frontend/streamlit_app/ui_core.py tests/unit/test_step2_streamlit_oidc.py` → passed (no findings).

### Remaining security/operational limitations

- Pending login bindings use a single-process Streamlit server-side store (TTL 600s, single-use); multiple Streamlit replicas need a shared server-side store or sticky sessions, and a Streamlit restart requires restarting login.
- The Streamlit session cookie/CSRF state lives in server-side Streamlit session state; a full browser refresh/new Streamlit session may require re-authentication (no browser cookie/storage or URL token fallback is permitted).
- Streamlit performs the token exchange and callback call server-side against `RAG_API_URL`; `RAG_OIDC_REDIRECT_URI` must point at the Streamlit root with query parameters (default `http://127.0.0.1:8501/?oidc_callback=1`; a path such as `/auth/callback` breaks Streamlit's relative static asset loading) and Streamlit must be served with matching scheme/host/port. The browser receives only the OIDC authorization code/state callback query params (cleared immediately after server-side exchange), never provider access/id tokens.
- The Streamlit sign-out control is shown for cookie sessions; the legacy `RAG_UI_ACCESS_TOKEN` dev bearer path has no server-side logout endpoint and clears local state only. Existing UI pages/approval flows and authentication state were not changed beyond login/logout wiring.

## Full-stack PostgreSQL browser smoke (2026-12-28)

Added a focused end-to-end browser smoke exercising the real PostgreSQL schema, real FastAPI API, local OIDC test IdP, server-side Streamlit OIDC wiring and Chromium browser.

### Changes

- `tests/e2e/test_full_stack_postgres_smoke.py` (new, marked integration): starts PostgreSQL 17/pgvector via testcontainers, applies Alembic through `0014_oidc_sessions`, seeds tenant/actor/role/capability/knowledge-base/access grant, runs a local OIDC test IdP (authorize, token/PKCE, JWKS) and seeded `DevOidcIssuer`, runs the real FastAPI app with uvicorn, runs Streamlit in a subprocess without a dev bearer token, and drives Chromium via Playwright:
  - clicks Sign in with OIDC, completes authorization-code/PKCE callback through Streamlit and backend, verifies sidebar actor/tenant/roles/session timer and callback URL query clearing;
  - verifies persistent `api_session` and consumed `oidc_login_transaction` rows in PostgreSQL;
  - verifies browser URL/DOM/localStorage/sessionStorage/document cookies contain no provider access/refresh/id tokens or backend session cookie;
  - verifies real DB-backed `/api/v1/me` summary, creates a knowledge base through the Streamlit UI with cookie+CSRF auth and confirms the PostgreSQL row, then signs out and confirms server-side session revocation.
- `rag/config.py`: corrected default `oidc_redirect_uri` to `http://127.0.0.1:8501/?oidc_callback=1` after the browser smoke exposed that Streamlit's `/auth/callback` path serves the shell but breaks relative static assets; query-param callback on the root path works with the existing Streamlit callback handler.

### Actual targeted test result

- `.venv/bin/pytest -q tests/e2e/test_full_stack_postgres_smoke.py -x` → **1 passed** (exit 0) against real PostgreSQL/API/OIDC/Streamlit/Chromium; rerun after cleanup also **1 passed** (exit 0).
- `.venv/bin/ruff check tests/e2e/test_full_stack_postgres_smoke.py rag/config.py` → passed (no findings).

### Remaining limitations

- Full-stack smoke uses a local auto-approving OIDC test IdP and synthetic seeded identity/data; Keycloak/external IdP integration and real provider/retrieval/evaluation data remain unverified.
- Smoke covers OIDC login, real DB read/write via KB create, and logout; it does not exhaustively browser-test all 17 views or approval/rollback flows against PostgreSQL, and no WCAG claim is added by this slice.
- Temporary PostgreSQL container, uvicorn backend, local IdP and Streamlit subprocess are started/stopped per test run; no Git operations or dependency changes.

## Playwright axe accessibility baseline (2026-12-28)

Added a WCAG 2.2 AA axe baseline across all 17 Streamlit UI views, superseding the single-view Releases accessibility smoke as the baseline record while keeping the existing focused keyboard/Releases test.

### Changes

- `tests/e2e/test_accessibility_baseline.py` (new): starts Streamlit against the local read-only mock API (patched for empty releases/retention-policy responses), visits all 17 sidebar views, waits for each expected view heading, and runs axe-core with WCAG 2.2 AA tags (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`). Fails on any critical/serious violation outside the three documented known contrast signatures and requires the shared sidebar baseline issue to remain observed on every view.

### Actual targeted test result

- `.venv/bin/pytest -q tests/e2e/test_accessibility_baseline.py tests/e2e/test_releases_accessibility.py -x` → **2 passed** (exit 0).
- `.venv/bin/ruff check tests/e2e/test_accessibility_baseline.py` → passed (no findings).
- Exploratory baseline scan (same views/tags) recorded **0 critical** and **30 serious `color-contrast` nodes** across the 17 views:

| View | Serious nodes | View | Serious nodes | View | Serious nodes |
|---|---:|---|---:|---|---:|
| Overview | 2 | Knowledge Bases | 3 | Documents & Upload | 2 |
| Document detail | 1 | Ask & Answer | 1 | Suggestions | 1 |
| Sources | 2 | Evaluations | 2 | Quality review | 1 |
| Approvals | 2 | Audit | 3 | Alerts | 2 |
| Incidents | 1 | Detection | 2 | Operations | 2 |
| Config & Governance | 2 | Releases & Rollbacks | 1 | | |

### Known baseline issues (recorded, not fixed)

- Streamlit sidebar session timer caption `Session active for Ns.`: `#7f7e7d` on `#f8f8f7` = **3.81:1** (<4.5:1), present on every view.
- Streamlit `st.caption` helper text: `#828180` on `#ffffff` = **3.88:1** (<4.5:1), present on views with helper captions.
- Streamlit `st.json` syntax token in Audit redacted audit export: `#dc322f` on `#ebebeb` = **3.87:1** (<4.5:1), Audit only.
- Out-of-WCAG-tag minor issues also observed during exploratory all-rules scan (not gated by the WCAG-tag baseline): `presentation-role-conflict` on the Streamlit file uploader (Documents & Upload) and `empty-table-header` in read-only JSON tables (Sources/Audit).

### Remaining limitations

- Baseline uses the read-only mock API and dev bearer header, not the PostgreSQL/OIDC full stack; it establishes the WCAG 2.2 AA violation baseline rather than fixing the documented Streamlit theme contrast debt.
- Axe automated checks cannot certify WCAG 2.2 AA; manual keyboard/screen-reader and content checks remain required, and no browser run covers authenticated OIDC views with real data beyond the separate full-stack smoke.
- No package installations, UI styling changes, migrations, Git operations or Step 3 work occurred in this slice.

## k6 steady and ramp runs (2026-12-28)

Executed the authored k6 steady and ramp scenarios once each against a real FastAPI API process backed by an ephemeral PostgreSQL 17/pgvector container with Alembic upgraded through `0014_oidc_sessions` and `/ready` confirmed `{"status":"ready"}` before the runs.

### Tooling and environment

- Installed `k6 2.4.0` on the host via Homebrew (owner-approved Step 2 harness installation under D-066; no repository dependency/lock changes).
- Target: local uvicorn single-process FastAPI app on `127.0.0.1`, real PostgreSQL container; no production data/credentials.
- Scenarios: `tests/load/k6/steady.js` (2 VUs, 30s) and `tests/load/k6/ramp.js` (ramping-vus 15s to 2 VUs then 15s to 0, 30s total), default `RAG_K6_P95_MS` omitted so no SLO threshold was invented or claimed.

### Actual results

| Run | Iterations / HTTP requests | Checks | HTTP failures | Avg latency | p90 | p95 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|
| Steady (2 VUs, 30s) | 60 | 60/60 (100%) | 0 (0.00%) | 6.26 ms | 7.36 ms | 8.72 ms | 9.28 ms |
| Ramp (15s→2→0, 30s) | 38 | 38/38 (100%) | 0 (0.00%) | 4.13 ms | 4.74 ms | 5.80 ms | 5.82 ms |

Both `k6 run` invocations exited 0; throughput was ~1.99 req/s steady and ~1.26 req/s ramp; observed VU range was 2 steady and 1–2 ramp.

### Remaining limitations

- The authored k6 scenarios currently exercise the lightweight `/health` endpoint with a 1s sleep per iteration; they do not load authenticated RAG answering/ingestion/monitoring paths, and throughput is bounded by the scenario sleep rather than server capacity.
- No p95/p99 pass/fail against an SLO (Q-001/Q-003/Q-007/Q-013 unresolved; no target invented); spike and soak scenarios were not run in this slice.
- Baseline reflects a single local uvicorn process and ephemeral PostgreSQL container on this host, not production-like staging or resource telemetry; no Toxiproxy/failure/kill drills or Git operations occurred.

## k6 spike and soak runs (2026-12-28)

Executed the remaining authored k6 spike and soak scenarios once each against the same local FastAPI + ephemeral PostgreSQL 17/pgvector setup (Alembic through `0014_oidc_sessions`, `/ready` confirmed ready).

### Environment and scenarios

- `k6 2.4.0` already installed under D-066; no new packages/dependency changes.
- `tests/load/k6/spike.js`: `ramping-arrival-rate`, startRate 1/s, 10s to 10/s then 10s to 1/s (20s total), preAllocatedVUs 2, default maxVUs 10; default `RAG_K6_MAX_VUS` and `RAG_K6_P95_MS` omitted.
- `tests/load/k6/soak.js`: `constant-vus`, 1 VU for default 2m duration.

### Actual results

| Run | Iterations / HTTP requests | Checks | HTTP failures | Avg latency | p90 | p95 | Max | Other |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Spike (20s, up to 10 VUs) | 102 | 102/102 (100%) | 0 (0.00%) | 4.92 ms | 5.85 ms | 6.14 ms | 57.84 ms | 8 dropped iterations (0.38/s) |
| Soak (1 VU, 2m) | 120 | 120/120 (100%) | 0 (0.00%) | 4.28 ms | 5.61 ms | 5.98 ms | 6.59 ms | 1 VU entire run |

Both `k6 run` invocations exited 0; throughput ~4.86 req/s spike and ~0.99 req/s soak. All four authored k6 scenarios (steady, ramp, spike, soak) have now been executed once each; no p95 pass/fail threshold was applied.

### Remaining limitations

- As with steady/ramp, these runs exercise only `/health` with a 1s sleep per iteration, not authenticated RAG answering/ingestion/monitoring workloads or capacity limits.
- Spike recorded 8 dropped iterations from arrival-rate scheduling under the 1s iteration sleep; this is a scenario-configuration characteristic and is not hidden or interpreted as a server failure.
- No SLO threshold or production-like staging/resource telemetry claim; no Toxiproxy/failure/kill drills or Git operations occurred in this slice.

## Toxiproxy failure and kill drills (2026-12-28)

Added and executed focused integration drills using real PostgreSQL 17/pgvector, real Valkey 8, a real local Toxiproxy server, real Celery worker subprocesses and a real uvicorn API subprocess.

### Changes and tooling

- Installed `toxiproxy 2.13.0` on the host via Homebrew (owner-approved Step 2 harness installation under D-066; no repository dependency/lock changes).
- `tests/integration/test_step2_failure_drills.py` (new, marked integration): starts a local Toxiproxy server and ephemeral PostgreSQL/Valkey testcontainers; creates Toxiproxy proxies in front of Valkey and PostgreSQL; executes four drills:
  1. Valkey broker outage: Celery worker connected through a Toxiproxy proxy; proxy disabled, a `rag.health.ping` task queued against Valkey during the outage, verified not processed while disabled, then proxy re-enabled and the same worker reconnected and processed the queued task.
  2. PostgreSQL outage: FastAPI app using an engine routed through a Toxiproxy PostgreSQL proxy; `/ready` returned 200, degraded to **503 `dependency_degraded`** when the proxy was disabled, and recovered to **200 `{"status":"ready"}`** after re-enable without API restart.
  3. API process kill: real uvicorn subprocess killed with SIGKILL (exit `-9`), endpoint unreachable, replacement process started against the same PostgreSQL database and `/ready` returned 200 `{"status":"ready"}`.
  4. Worker process kill: live Celery worker SIGKILLed (exit `-9`), a ping task queued while no worker was alive was not processed immediately, then a replacement worker drained and processed it.

### Actual targeted test result

- `.venv/bin/pytest -q tests/integration/test_step2_failure_drills.py -x` → **4 passed** (exit 0).
- `.venv/bin/ruff check tests/integration/test_step2_failure_drills.py` → passed (no findings).

### Remaining limitations

- Drills cover proxy disable/enable outages (not latency/timeout toxic profiles), lightweight `rag.health.ping` queue tasks and `/ready` dependency probes; they do not kill a worker mid-ingestion processing a real document job or exercise full RAG answering/ingestion workloads.
- Drills use local ephemeral containers and a local Toxiproxy process, not a production-like staging deployment, resource telemetry or SLO comparison; no Toxiproxy latency/traffic-control baseline is claimed.
- No Git operations or Step 3 work occurred in this slice.

## Backup/restore drill verification (2026-12-28)

Verified the guarded backup/restore drill against the current schema head (`0014_oidc_sessions`) with representative seeded rows.

### Changes

- `scripts/backup_restore_drill.sh`: strengthened verification from public table count only to ordered public base-table list comparison plus per-table row-count comparison between source and restored disposable database; still requires `ALLOW_RESTORE_DRILL=yes`, uses `pg_dump`/`pg_restore --exit-on-error --no-owner`, and drops the disposable database on exit.
- `tests/integration/test_step2_backup_restore_drill.py` (new, marked integration): starts ephemeral PostgreSQL 17/pgvector, upgrades Alembic to head, seeds tenant/actor/role/capability/actor-role/KB/grant rows, verifies the script refuses without `ALLOW_RESTORE_DRILL=yes` (exit 3), runs the drill inside the container, checks parsed `tables=`/`rows=` output, and verifies no `restore_drill_%` database remains.

### Actual targeted verification result

- `bash -n scripts/backup_restore_drill.sh` → passed.
- `.venv/bin/ruff check tests/integration/test_step2_backup_restore_drill.py` → passed (no findings).
- `.venv/bin/pytest -q tests/integration/test_step2_backup_restore_drill.py -x -s` → **1 passed** (exit 0); drill restored **94 public base tables and 8 seeded rows**, output matched `restore drill passed: tables=94 rows=8`, and cleanup left 0 `restore_drill_%` databases.

### Remaining limitations

- Drill is a local logical dump/restore inside the same PostgreSQL container/cluster with synthetic seeded rows; it does not verify pgBackRest/PITR, offsite storage, encryption keys, cross-cluster role creation, or object-store/raw-content files.
- Scheduling, retention cadence and offsite target remain unresolved (no Q values invented); no production/live data touched, no Git operations or Step 3 work.

## Staging/integration Compose profile and TLS (2026-12-28)

Added a staging/integration Compose overlay, hard-coded TLS ingress configuration, container images/entrypoints and secret templates without committing credentials.

### Changes

- `deployment/compose.staging.yaml` (new): `staging` profile overlay on `deployment/compose.yaml` adding one-shot `migrate`, `api`, `worker`, `frontend` and `caddy` services; digest-pinned Caddy/Python bases; loopback-only Caddy ports (`8443` HTTPS, `8080` HTTP redirect); read-only containers with tmpfs, `cap_drop: ALL`, `no-new-privileges`, CPU/memory limits, object-store volume, healthchecks, ordered dependency starts; runtime secrets via Docker secret files for DB password, reauth HMAC and raw-content key; optional SOPS/age-decrypted secret env file with `required: false`.
- `deployment/staging/Caddyfile` (new): Caddy 2 TLS termination (`tls internal` local CA only) with routes `/api/*`, `/health`, `/ready` to `api:8000` and fallback to `frontend:8501`; security headers (`HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, removes `Server`).
- `deployment/docker/api.Dockerfile`, `deployment/docker/frontend.Dockerfile` (new): digest-pinned Python 3.12 base, exact lock where available, non-root UID/GID 10001, entrypoint bootstrap. Frontend pins `streamlit==1.69.0` explicitly because Streamlit is not yet in `requirements.lock`.
- `deployment/docker/api_entrypoint.py`, `deployment/docker/container_entrypoint.py` (new): FastAPI startup and Docker-secret bootstrap (constructs `RAG_DATABASE_URL` from `RAG_DB_PASSWORD_FILE` with URL encoding; does not require password in Compose/env templates).
- `deployment/staging/staging.env.example`, `deployment/staging/secrets.env.example` (new): non-secret staging configuration and empty secret-key template; OIDC endpoints are `.invalid` placeholders pending approved IdP; `deployment/staging/README.md` documents SOPS/age + Docker-secret workflow and commands.
- `.gitignore`: ignores runtime `deployment/staging/secrets/`, `secrets.env`, `*.sops.env`, `*.decrypted.env`.
- `tests/unit/test_step2_staging_profile.py` (new): static profile/TLS/secret hygiene assertions and entrypoint DB URL materialization test.
- `tests/integration/test_step2_tls_ingress.py` (new, integration): validates Caddyfile with the pinned Caddy image, starts Caddy on an isolated Docker network with a dummy `api` upstream, verifies real TLS handshake (SNI `localhost`), proxying and HSTS/nosniff/frame headers.

### Actual targeted verification results

- `.venv/bin/pytest -q tests/unit/test_step2_staging_profile.py tests/integration/test_step2_tls_ingress.py -x` → **4 passed** (exit 0).
- `.venv/bin/ruff check tests/unit/test_step2_staging_profile.py tests/integration/test_step2_tls_ingress.py deployment/docker/api_entrypoint.py deployment/docker/container_entrypoint.py` → passed (no findings).
- `docker compose -f deployment/compose.yaml -f deployment/compose.staging.yaml --profile staging --env-file deployment/staging/staging.env.example config -q` → exit 0; rendered services: `postgres`, `migrate`, `valkey`, `api`, `frontend`, `caddy`, `worker`.
- `docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml -f deployment/compose.staging.yaml --profile staging --profile observability --env-file deployment/staging/staging.env.example config -q` → exit 0.
- `caddy validate`/actual TLS ingress test → valid config; TLS handshake and proxied 200 with security headers verified via pinned `caddy:2-alpine` image.

### Remaining limitations

- Local staging overlay was config-validated and Caddy TLS-smoke-tested, not a full `docker compose --build up` application run; API/worker/frontend image builds, migrations through the overlay, Keycloak/external IdP integration and runtime SOPS decryption were not executed in this slice.
- Caddy uses `tls internal` local CA only for this local staging profile; production/staging certificate issuance, corporate IdP, object-lock S3 storage, HA and resource/load evidence remain separate/unverified. No production credentials or data were used, and no Git operations or Step 3 work occurred.

## Server-side kubectl/helm lint (2026-12-28)

Added a production-reference Helm chart for the existing Kubernetes base workloads and a repeatable ephemeral-cluster server-side lint script; installed the approved Step 2 tooling `kind 0.33.0` and `helm 4.3.3` via Homebrew under D-066 (no repository dependency/lock changes).

### Changes

- `deployment/k8s/helm/rag-platform/` (new chart): `Chart.yaml`, `values.yaml`, `.helmignore`, `templates/_helpers.tpl`, `templates/api.yaml`, `templates/worker.yaml`, `templates/frontend.yaml` mirroring the Kustomize base deployments/services with values-driven images/replicas/resources, external `secretRef` only (no Secret objects/values), non-root/seccomp/read-only/cap-drop security contexts and health probes.
- `scripts/k8s_server_lint.sh` (new): creates an ephemeral kind cluster with cleanup trap, renders Kustomize base, runs `kubectl apply --dry-run=server --validate=strict -k deployment/k8s/base`, runs `helm lint deployment/k8s/helm/rag-platform`, and pipes `helm template` into server-side `kubectl apply --dry-run=server --validate=strict -f -`.
- `tests/unit/test_step2_k8s_helm_lint.py` (new): static chart hardening/secret-free assertions and lint-script guard/cleanup/server-dry-run checks.

### Actual targeted verification results

- `bash scripts/k8s_server_lint.sh` → exit 0 against an ephemeral kind cluster (`kindest/node:v1.37.0`), then cluster deleted (`kind get clusters` → none):
  - Kustomize base server dry-run: 5 resources accepted (`service/rag-api`, `service/rag-streamlit`, `deployment.apps/rag-api`, `deployment.apps/rag-celery-worker`, `deployment.apps/rag-streamlit`).
  - `helm lint` → 1 chart linted, 0 failed.
  - Helm-rendered templates server dry-run: same 5 resources accepted.
- `.venv/bin/pytest -q tests/unit/test_step2_k8s_helm_lint.py tests/unit/test_step6_ci_manifests.py -x` → **6 passed** (exit 0).
- `.venv/bin/ruff check tests/unit/test_step2_k8s_helm_lint.py` → passed.

### Remaining limitations

- Lint validates schema/API-server admission via an ephemeral local kind cluster only; no production cluster, real admission controllers/policy engines, image pulls, Helm install/upgrade runtime or workload startup was exercised.
- Chart mirrors the existing 5-resource Kustomize workload set (API/worker/frontend deployments and services) and does not add production ingress/database/observability components; no production credentials/data, Git operations or Step 3 work occurred.

## Kubernetes/Helm validation owner approval (2026-12-28)

- Recorded owner approval of the completed server-side kubectl/helm validation pass (Kustomize base + Helm chart server dry-runs, `helm lint`, ephemeral kind cluster cleanup) in `docs/iteration_tracker.md`.
- The owner instruction labelled this approval D-075, but the tracker already recorded D-075 for the preceding staging/integration Compose + TLS approval; the Kubernetes/Helm approval is therefore recorded as the next decision **D-076** and D-075 is left unchanged.

## SOPS/age template completion (2026-12-28)

- Added `deployment/staging/.sops.yaml.example` (creation rule for `deployment/staging/.*\.sops\.env$`, `encrypted_regex` over `RAG_*` values, placeholder public age recipient) and documented it in `deployment/staging/README.md`; the existing `staging.env.example`/`secrets.env.example` and `.gitignore` exclusions are unchanged.
- Re-validated configuration only (no drill repeated): base, staging and staging+observability `docker compose ... config -q` exit 0; pinned `caddy:2-alpine` image `caddy validate` → `Valid configuration`.

### Remaining limitations

- `sops` and `age` are not installed in the local profile; no encryption/decryption run was executed. The placeholder recipient must be replaced on the deployment host with the approved public age key; no real secret values were written.

## Approved parser dependency integrations (2026-12-28)

Implemented the approved TD-14 parser libraries behind the existing parser registry and wired token counting, updating only the lock entries needed for those dependencies.

### Installations and lock

- Installed under the approved TD-14 parser baseline: `pypdf==7.4.2`, `python-docx==1.2.0`, `trafilatura==2.4.0`, `lxml==6.2.1`, `markdown-it-py==4.4.0`, `tiktoken==0.14.0`, plus transitive dependencies `courlan==1.5.0`, `dateparser==1.5.1`, `htmldate==1.11.0`, `mdurl==0.1.2`, `pytz==2026.6`, `regex==2026.12.31`, `tzlocal==5.4.5`.
- Installed with `-c requirements.lock` constraints so no existing pin changed; `pip check` reported no broken requirements. `requirements.lock` grew from 91 to 104 lines with these 13 additions only.
- No other package installations, no Docker cleanup/pruning, no Git operations.

### Changes

- `backend/services/parsers.py`: `PdfParser` uses pypdf (encrypted/corrupt → `corrupt_document`, no text → `empty_extraction`); `DocxParser` uses python-docx (heading styles → `#` markers, tables as pipe-joined rows, explicit page breaks counted); `HtmlParser` uses trafilatura + lxml main-content extraction with a stdlib fallback recorded as warning `fallback_stdlib_html`; `MarkdownParser` uses markdown-it-py preserving `#` heading markers and list markers. TXT/CSV/JSON remain stdlib adapters. Parser names/versions are recorded (`pypdf`, `python_docx`, `trafilatura_lxml`, `markdown_it`).
- `backend/services/tokenization.py` (new): deterministic whitespace-word default for the local test provider; optional tiktoken encoding via `count_tokens(text, encoding_name)` with fail-closed `TokenizerError` (`tokenizer_unavailable`); `PipelineConfig.tokenizer_encoding` and `Settings.tokenizer_encoding` (`RAG_TOKENIZER_ENCODING`) wired in `backend/api/ingestion_routes.py` and `backend/services/celery_tasks.py`; chunk `token_count` uses the adapter.
- Tests: `tests/unit/test_step2_parser_integrations.py` (new, 6 tests); `tests/unit/test_step4_parsers_storage.py` DOCX/PDF fixtures generated with the real libraries and expected parser name updated; `tests/integration/test_step4_ingestion_api.py` expects `markdown_it` and compares `char_count` with extracted text.

### Actual targeted results

- `.venv/bin/pytest -q tests/unit/test_step2_parser_integrations.py tests/unit/test_step4_parsers_storage.py -x` → **11 passed** (exit 0).
- Manual tiktoken check: `tiktoken.get_encoding("cl100k_base")` loaded successfully and counted `"hello world from tiktoken"` as 5 tokens; an unknown encoding failed closed with `TokenizerError`.

### Remaining limitations

- tiktoken encoding data is fetched/cached at first use when `RAG_TOKENIZER_ENCODING` is configured (network or pre-seeded cache needed); the default stays deterministic word count because no production model tokenizer is configured.
- pypdf text quality depends on the PDF; scanned/complex/encrypted PDFs may quarantine. DOCX page count uses explicit page breaks only. No OCR. HTML fragments fall back to stdlib extraction with a recorded warning.

## Hosted CI, SBOM, dependency licence and supply-chain checks (2026-12-28)

Added deterministic lock-based SBOM generation, licence/supply-chain/secret checks and CI wiring; executed them locally; hosted CI remains blocked.

### Changes

- `.github/workflows/ci.yml`: all jobs install exactly `requirements.lock` then `pip install --no-deps -e .` (removed unpinned `pytest pytest-asyncio`/`testcontainers` extras); added per-job timeouts; `security-and-sbom` generates the lock-based SBOM, runs dependency licence + SBOM validation, runs the secret-pattern scan and uploads `dist/sbom.cdx.json` and `dist/licence-inventory.json`.
- `scripts/generate_sbom.py`: `--requirements` lock mode (deterministic, excludes venv-only tooling) alongside the installed-distribution default.
- `scripts/check_supply_chain.py` (new): lock pinning/duplicate validation, installed version consistency, licence classification from installed package metadata, SBOM coverage validation, secret-pattern scan (locations only) and optional OSV lookup that reports explicit `unavailable` on network failure.
- Tests: `tests/unit/test_step2_supply_chain.py` (new, 7 tests).
- Report: `docs/operations/2026-12-28-iter005-step2-supply-chain-licence-report.md`.

### Actual results

- Lock: 104 pinned packages, no duplicates; installed: 104 matched, 0 missing, 0 mismatched; 22 installed-but-not-locked (pip plus venv-only Playwright/Streamlit tooling).
- Licences: 100 allowed, 4 review (`psycopg`/`psycopg-binary` LGPL-3.0-only, `certifi` MPL-2.0, `pathspec` MPL-2.0), 0 denied.
- SBOM: valid CycloneDX 1.5 covering all 104 locked packages; deterministic (two runs identical). Secret scan: 0 findings.
- OSV: 10 unique advisories (`cryptography 46.0.7` ×4, `pytest 8.4.2` ×1, `starlette 0.52.1` ×5) with OSV-reported fixed versions recorded in the supply-chain report; no package upgraded.
- CI YAML parses and tests assert workflow jobs/steps; local equivalents of all jobs executed.

### Remaining limitations / blockers

- **Hosted CI was not executed:** the project directory is not a Git repository, the enclosing home-directory worktree has no commits and no remote, and `gh auth status` reports no logged-in host. No commit/push was made; hosted SBOM artifact publication is unverified.
- `pip-audit`, Trivy and Syft are not installed; the stdlib OSV lookup supplies the vulnerability evidence. OSV's starlette fixed-version values do not align with the pinned 0.x line and need owner review before any upgrade decision.

## Final deployment and operational runbooks (2026-12-28)

- `docs/operations/2026-12-28-iter005-step2-deployment-runbook.md` (new, final for this step): local minimal profile, observability overlay, staging Compose profile with SOPS/age secret workflow and Caddy TLS, container images, Kubernetes Kustomize/Helm reference and `scripts/k8s_server_lint.sh`, release/promotion/rollback gate, CI/SBOM gate, post-deployment checklist and limitations.
- `docs/operations/2026-12-28-iter005-step2-operational-runbook.md` (new, final for this step): service map, health/dependencies, OIDC/session/secret handling, telemetry, detection/alerts/suppression, incidents/evidence, releases/waivers/rollback, ingestion/retrieval/evaluation, backup/restore, k6 and Toxiproxy drills, accessibility baseline, supply-chain checks, escalation and unresolved Q-001..Q-016.
- Existing OIDC, Playwright/axe, k6, Toxiproxy, backup/restore and Kubernetes evidence was reused; no completed drill was repeated. The ITER-004 runbook draft is left untouched and recorded as superseded.

## Final verification (2026-12-28)

- Configuration validation (separate from the drill evidence): `docker compose -f deployment/compose.yaml config -q` exit 0; staging profile and staging+observability profile configs exit 0; pinned Caddy image `caddy validate` → `Valid configuration`; `kubectl kustomize deployment/k8s/base` rendered 5 resources; `helm template` exit 0; CI YAML parsed with 3 jobs; `.sops.yaml.example` parsed.
- `scripts/run_checks.sh --integration` attempt 1: exit 1 — ruff check pass, format 194 files, mypy 69 source files, unit 77 passed, integration 59 passed + 1 failed: `tests/integration/test_step2_data_approval_audit.py::test_migration_creates_core_schema_and_hardening` expected stale Alembic head `0013_retention_policy` while the head was `0014_oidc_sessions` (pre-existing stale assertion from the OIDC session slice). Fixed the assertion to `0014_oidc_sessions`.
- `scripts/run_checks.sh --integration` final run after that fix: **exit 0** — ruff check all passed; ruff format 194 files already formatted; mypy success 69 source files; pytest unit **77 passed**; pytest integration **60 passed**.
- Sixteen pre-existing ITER-005 Step 2 files that had never been format-checked (OIDC/API/UI/e2e/drill/staging test files) were reformatted with `ruff format` (format-only changes) before the final run so `ruff format --check .` passes; no logic changes.
- Disk: `df -h ~` → 228Gi total, 184Gi used, **17Gi available** (92% used). Docker `system df` (read-only): 18 images / 12.72GB, 63 build-cache entries / 7.282GB; no pruning or cleanup performed.
- Remaining blockers/limitations: hosted CI not executable without a Git repository/remote/auth; full staging `up --build` and runtime SOPS decryption not executed; licence review items and OSV advisories await owner/legal decisions; no production deployment; Q-001..Q-016 unresolved; Step 3 not started.

## Owner approval and carried-forward outstanding items (2026-12-28)

Owner instruction (2026-12-28): "Approve ITER-005 Step 2 with all reported limitations explicitly carried forward. Record hosted CI, licence/OSV review, SOPS, staging and external OIDC verification as outstanding. Begin Step 3 only: conditional provider, real-source and golden-set evaluation using owner-approved decisions. No automatic dependency upgrades or production promotion."

- Step 2 approved 2026-12-28 with every limitation in this report explicitly carried forward; recorded as tracker D-077.
- Outstanding obligations recorded in `docs/iteration_tracker.md` ("Outstanding obligations carried forward"): (1) hosted CI execution and hosted SBOM artifact publication; (2) dependency licence and OSV advisory review (LGPL-3.0-only psycopg/psycopg-binary, MPL-2.0 certifi/pathspec; 10 OSV advisories on cryptography/pytest/starlette; no automatic dependency upgrades); (3) SOPS/age runtime secret encryption/decryption; (4) full staging/integration stack run (build, overlay migrations, approved certificates); (5) external/corporate OIDC provider verification.
- Step 3 opened only; no production promotion, dependency upgrade, code change, Git operation or destructive action was performed by the approval/Step 3 pass.
