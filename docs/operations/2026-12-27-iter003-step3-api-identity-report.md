# ITER-003 Step 3 — API Foundation and Identity Implementation Report

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration / step | ITER-003 Implementation Phase 1 — **Step 3 only** (API foundation and identity; security-focused slice) |
| Document status | **Approved — 2026-12-27** by the project owner: Step 3 deliverables accepted; Step 4 started only under separate owner instruction |
| Revision | 0.1 (2026-12-27) — Step 3 API foundation, authenticated tenant-context binding, least-privilege approval/evidence writer role, secure reauthentication-secret provisioning; **0.2 (2026-12-27) — owner approval recorded; no content change** |
| Date | 2026-12-27 |
| Approval of prior step | Step 1 approved 2026-12-27; **Step 2 approved 2026-12-27**; **Step 3 approved 2026-12-27**; Step 4 started only per owner instruction "Approve Step 3 and begin Step 4 only." |
| Basis | Approved ITER-002 API/UI contracts revision 0.3 (APIC-01..APIC-14; FR-API, SEC-01/02/04); approved data model revision 0.6; ITER-003 plan Step 3; Step 2 security-hardened report revision 0.2; owner instruction "Approve Step 2 and begin Step 3 only" with authenticated tenant-context binding, least-privilege approval/evidence writing and secure reauthentication-secret provisioning |
| Approval | Approved 2026-12-27 by the project owner ("Approve Step 3 and begin Step 4 only."); Step 3 accepted; Step 4 authorised and reported separately in `docs/operations/2026-12-27-iter003-step4-ingestion-report.md`; Q-001..Q-016 remain open |

> Step 3 only has been implemented: FastAPI application foundation, development OIDC test issuer/JWT validation, authenticated tenant-context binding via RLS-scoped database connections, secure reauthentication-secret provisioning and step-up proof flow, least-privilege `rag_approval_writer` role plus writer-scoped approval decision and evidence validation endpoints, error/idempotency/pagination/rate-size hooks, audit-write enforcement, and an OpenAPI 3.1 draft. No retrieval/answering/ingestion/UI logic and no Steps 4–7 work. No new dependencies, no package changes, no Docker pruning/cleanup, no Git operations. Q-001..Q-016 remain unresolved.

## 1. Files changed

Created:
- `backend/api/__init__.py`, `backend/api/auth.py` — development EdDSA OIDC test issuer (`DevOidcIssuer`) and JWT validator (`JwtValidator`) enforcing signature, issuer, audience, token-use, expiry and identity claims; public-key PEM file loader.
- `backend/api/secret.py` — fail-closed reauthentication HMAC secret provisioning from environment `SecretStr` or protected file, plus explicit Q-016 TTL resolution (no default).
- `backend/api/errors.py`, `backend/api/context.py` — stable error envelope, request correlation id, authenticated `Principal`, JWT bearer dependency, tenant-scoped connection helper enforcing `SET LOCAL ROLE` + transaction-local `app.tenant_id`, role/capability/KB-scope resolution.
- `backend/api/app.py` — FastAPI app factory and implemented Step 3 endpoints.
- `backend/api/idempotency.py`, `backend/api/limits.py`, `backend/api/pagination.py`, `backend/api/schemas.py`, `backend/api/audit.py` — idempotency record helper, optional per-identity rate limiter, body-size middleware hook, cursor pagination primitives, Pydantic schemas, denied-attempt audit helper.
- `backend/db/sql/0003_api_roles.sql`, `backend/db/migrations/versions/0003_api_roles.py` — Alembic revision `0003_api_roles` (down_revision `0002_security_hardening`) creating least-privilege writer role and gate-result binding RLS policy; migration 0001 and 0002 unchanged.
- `docs/api/openapi-3.1-draft.json` — generated OpenAPI 3.1 draft (6 implemented paths).
- `scripts/export_openapi.py` — reproducible OpenAPI draft generator.
- `tests/unit/test_step3_security.py`, `tests/unit/test_step3_openapi.py`.
- `tests/integration/test_step3_api_identity.py` — 6 container-backed Step 3 integration tests.
- `docs/prompt_history/ITER-003/2026-12-27-06-step2-approved-step3-api-identity.md` — verbatim prompt record.

Modified:
- `rag/config.py` — Step 3 non-secret settings (`oidc_issuer`, `oidc_audience`, `oidc_key_id`, `oidc_public_key_file`, body/rate settings) and secret/policy fields with no defaults (`reauth_hmac_secret` **SecretStr**, `reauth_hmac_secret_file`, `reauth_policy_ttl_seconds`, session metadata).
- `backend/db/reauth.py` — added `issue_with_claims` returning token + issued/expiry while preserving existing `issue` API.
- `configs/local.env.example` — non-secret OIDC defaults and commented secret/TTL placeholders; no real secret.
- `tests/integration/test_step2_data_approval_audit.py` — expected migration head updated to `0003_api_roles`.
- `docs/operations/2026-12-27-iter003-step2-data-audit-approval-report.md` (revision 0.3 approval), `docs/operations/2026-12-27-iter003-step3-api-identity-report.md` (new), `docs/iteration_tracker.md`, `docs/phase_execution_log.md`, `docs/iterations/2026-12-27-iter003-implementation-phase1-plan.md`, `README.md` — status/report/command records.

Unchanged: 0001/0002 migrations, approved requirements/AC/AD/data model/API contracts, installed packages/requirements.lock, Step 2 security controls (preserved; writer role is additive and rag_app's evidence function execution was revoked).

## 2. Migration 0003 details

- Created NOLOGIN role `rag_approval_writer` (NOSUPERUSER NOCREATEDB NOCREATEROLE), with explicit grants only:
  - SELECT on identity/role/capability, approval/evidence/gate, target/context tables and audit/proof/idempotency records;
  - INSERT/UPDATE on `approval_request`, `reauthentication_proof`, `idempotency_record`;
  - INSERT on `approval_decision`, `approval_gate`, `evidence_bundle`, `evidence_item`, `audit_event`;
  - EXECUTE on `validate_evidence_bundle`, `app_current_tenant`, `app_quarantine_tenant`.
- Revoked `EXECUTE ON FUNCTION validate_evidence_bundle(text,text)` from `rag_app`; evidence validation execution is writer-only for application roles.
- Replaced `gate_result` RLS policy so a gate result bound to a tenant approval remains visible under tenant context even with null `release_candidate_id` (closing a writer-role gate visibility gap).
- No writes on role/capability/tenant/actor mappings, destructive deletes, gate result/approval decision mutation or approval evidence tampering; existing Step 2 triggers/RLS remain authoritative.
- PostgreSQL 17 compatible; no new packages; migration chain head is `0003_api_roles`.

## 3. Required Step 3 security outcomes

1. **Authenticated tenant-context binding:**
   - Bearer JWT validated by `JwtValidator` (signature, alg, issuer, audience, `token_use`, expiry/iat, actor/tenant/session claims). Identity/tenant/session come only from the token; query/header tenant values are ignored and tested (`?tenant_id=...`, `X-Tenant-Id`).
   - Principal resolution opens a transaction with `SET LOCAL ROLE rag_app` and transaction-local `app.tenant_id` from the token, verifies active actor and tenant, and reads tenant-scoped roles/capabilities/KB grants under RLS.
   - `/api/v1/me` returns actor/tenant/session, DB-resolved roles/capabilities, authorised KB ids only for the tenant, and session metadata; missing/invalid/expired/tampered/wrong-tenant tokens return `401 unauthenticated`; cross-tenant actor/tenant mismatch returns 401.
   - `tenant_scope`/`scoped_connection` role whitelist and transaction-local settings prevent pooling leakage; Step 2 RLS fail-closed policies are preserved.

2. **Least-privilege approval/evidence writing:**
   - API decision endpoint runs its approval write transaction as `rag_approval_writer`; evidence validation endpoint likewise runs as writer; ordinary identity reads use `rag_app`.
   - `rag_app` has no approval/evidence/gate/identity write privileges and can no longer execute the evidence validation function (tested).
   - Writer role cannot modify role/capability/actor/tenant mappings, mutate decisions/gate results or delete records; RLS applies to writer role (tenant A only; missing tenant context returns no rows).
   - API decisions follow the Step 2 fail-closed engine (quorum, SoD, capability/role scope, bound gates, binding digest/snapshot, expiry, single-use proof); evidence validation uses the Step 2 SECURITY DEFINER validation function and records validation.

3. **Secure reauthentication-secret provisioning:**
   - The HMAC secret has no default and is never stored in the repository. `load_reauth_service` accepts exactly one of `RAG_REAUTH_HMAC_SECRET` (Pydantic `SecretStr`) or `RAG_REAUTH_HMAC_SECRET_FILE` (regular file with no group/other permissions, chmod 600 expected), rejects both, rejects missing/empty/short (<32 bytes), and never includes secret material in errors/logs.
   - Policy TTL (`RAG_REAUTH_POLICY_TTL_SECONDS`) has no default (Q-016 open); missing TTL returns `503 dependency_degraded`, not an invented window.
   - `POST /api/v1/session/reauthenticate` requires an IdP step-up assertion JWT (`token_use="step_up"`, actor/tenant/session/purpose bound to the specific approval decision) in addition to the authenticated session; access tokens, wrong-session, wrong-purpose and expired assertions are rejected (`401 step_up_required`/`step_up_expired`). It then issues a short-lived HMAC proof via `ReauthProofService`, returns `{step_up_id, reauthenticated_at, expires_at}` and audits issuance; the secret/token is not logged.
   - `POST /api/v1/approvals/{approval_id}/decisions` accepts `step_up_id`, never a timestamp, and consumes it once through the Step 2 proof service; successful and denied attempts are audited.

## 4. API foundation deliverables

- Implemented endpoints: `GET /health`, `GET /ready` (minimal probe, no operational data), `GET /api/v1/me`, `POST /api/v1/session/reauthenticate`, `POST /api/v1/approvals/{approval_id}/decisions`, `POST /api/v1/evidence-bundles/{bundle_id}/validate`.
- Stable error envelope (`error.code/message/details/correlation_id`), `X-Request-Id`/`X-Schema-Version` headers, Pydantic 422 validation details, 404/413/429/401/403/409 mapping, no stack traces/secrets.
- Idempotency-Key support on decision/evidence writes backed by tenant-scoped `idempotency_record` (same key + same payload returns stored response; changed payload returns `409 idempotency_conflict`).
- Optional per-identity in-memory rate-limit hook, request body-size limit middleware, cursor pagination helpers (default 50, max 200), audit-write rule for successful and denied authenticated mutations.
- OpenAPI 3.1 draft generated from the app at `docs/api/openapi-3.1-draft.json`; bearer HTTP security scheme present; no secrets.
- No model/retrieval/answering or Steps 4–7 endpoints/logic implemented.

## 5. Tests and actual verification results

Unit tests (`tests/unit/test_step3_security.py`, `test_step3_openapi.py`):
- JWT access/step-up validation, token-use separation, expired/wrong-key/wrong-issuer/wrong-audience/malformed rejection, public-key PEM loading; secret provisioning missing/weak/world-readable/both-configured/file/env, TTL Q-016 enforcement, no secret leakage; pagination cursor and rate limiter hooks; OpenAPI 3.1 paths/bearer scheme/artefact consistency and no secret content.

Integration tests (`tests/integration/test_step3_api_identity.py`, 6 tests):
- health/ready/error envelope/correlation/headers/validation errors/payload-too-large;
- `/me` authenticated tenant/role/capability/KB resolution and spoofed tenant query/header ignored; missing/expired/tampered/cross-tenant tokens rejected;
- reauth secret missing/TTL missing fail closed; access token/wrong-session/expired step-up assertions rejected; valid assertion issues proof with hashed DB record and audit;
- decision API success with writer role, Step 2 engine, proof consumption, audit, idempotent retry, idempotency conflict, 404, self-approval 403 with denied audit, insufficient capability 403 with denied audit;
- evidence validation API success/retry/audit/idempotency, insufficient capability 403, cross-tenant 404, writer-role least-privilege/RLS/privilege-escalation and rag_app execute revocation tests;
- rate-limit 429 + Retry-After.

Final verification run — `scripts/run_checks.sh --integration` run once after implementation:
- ruff check: All checks passed
- ruff format --check: **80 files already formatted**
- mypy: Success — no issues found in **26 source files**
- pytest unit: **14 passed**
- pytest integration: **22 passed** (2 Step 1 + 14 Step 2 + 6 Step 3)
- exit code 0. Only a pre-existing Starlette TestClient anyio deprecation warning appeared; no test failures.
- No packages installed; no Docker pruning/cleanup; no Git commits/pushes.

## 6. Remaining risks / open items

- Production OIDC discovery/JWKS/Keycloak integration is not implemented; the Step 3 local profile uses the development EdDSA test issuer and explicit public-key PEM configuration. Production identity provider adapter remains later work.
- `/api/v1/session/logout`/server-side session revocation and full session persistence are not implemented; tokens remain valid until `exp`. This must be completed before a production session security claim.
- The rate limiter is in-memory single-process and optional (no shared store/Redis); it is a hook only, not a production rate-limiting control.
- Pagination primitives are implemented/tested but not yet wired to collection endpoints (Steps 4–7).
- `rag_approval_writer` must be granted/mapped to the deployment's login/service connection in non-local environments; local owner/migration user can `SET ROLE`. Migration 0003 does not embed credentials.
- The OpenAPI draft covers only the implemented Step 3 subset, not the full approved endpoint catalogue; Steps 4–7 will add routes/contracts within the approved revision 0.3.
- Secret provisioning is env/protected-file based; integration with an external managed secret store is deployment work. No default secret or Q-016 TTL value is invented; Q-001..Q-016 remain open.
- Denied-attempt audit covers authenticated mutation failures; unauthenticated attempts have no tenant/actor identity to audit. `GET /ready` performs only a minimal DB connectivity check.

## 7. Boundary and status

- **Done:** Step 3 API foundation/identity slice, authenticated tenant-context binding, least-privilege approval/evidence writer role and endpoints, secure reauthentication-secret provisioning + step-up flow, error/idempotency/pagination/rate-size/audit hooks, OpenAPI 3.1 draft, tests.
- **Not done in Step 3:** Step 4 KB/documents/ingestion (implemented separately after approval; see Step 4 report), Step 5 retrieval/answering, Step 6 sources/evaluation, Step 7 UI, full Reliability Platform/production identity, session revocation/logout, full endpoint catalogue.
- **Status:** Step 2 **approved/completed** 2026-12-27; **Step 3 approved/completed** 2026-12-27; **Step 4 complete — awaiting owner review**; Steps 5–7 remain unauthorised. Open questions Q-001..Q-016 remain unresolved.
