# ITER-005 Step 2 — Final Deployment Runbook

| Field | Value |
|---|---|
| Status | **Final — ITER-005 Step 2 approved 2026-12-28 with reported limitations carried forward.** Outstanding: hosted CI, licence/OSV review, SOPS runtime, full staging stack and external OIDC verification. Supersedes the deployment sections of `docs/operations/2026-12-27-iter004-step6-runbook-draft.md`; that draft file is left untouched for history. |
| Scope | Local development profile, optional observability overlay, staging/integration Compose profile with Caddy TLS and SOPS/age secret templates, container image builds, Kubernetes Kustomize/Helm production reference, release/promotion gate, CI/SBOM/supply-chain gate. |
| Not covered | Live production deployment, production credentials/data, cloud provisioning, real corporate IdP/certificate issuance, pager/notification providers. Q-001..Q-016 remain unresolved and no values are invented here. |

## 1. Prerequisites and configuration sources

- Homebrew Python 3.12 (`python3.12`), Docker Desktop with Compose, project `.venv` installed from `requirements.lock`.
- Pinned parser/third-party dependencies are in `requirements.lock` (see §8); install with `.venv/bin/pip install -r requirements.lock` and `pip check`.
- Never commit `configs/local.env`, `deployment/staging/secrets/`, `secrets.env`, `*.sops.env` or `*.decrypted.env` (all gitignored).
- Configuration templates: `configs/local.env.example` (local), `deployment/staging/staging.env.example` (non-secret staging), `deployment/staging/secrets.env.example` (empty secret keys), `deployment/staging/.sops.yaml.example` (SOPS creation rule with an age recipient placeholder).

## 2. Local minimal profile

```bash
docker compose -f deployment/compose.yaml up -d --wait
docker compose -f deployment/compose.yaml ps
RAG_DATABASE_URL=postgresql+psycopg://rag_dev:***@127.0.0.1:5433/rag_dev .venv/bin/alembic upgrade head
scripts/run_checks.sh            # unit checks
scripts/run_checks.sh --integration
docker compose -f deployment/compose.yaml down
```

PostgreSQL 17/pgvector listens only on `127.0.0.1:5433`, Valkey 8 only on `127.0.0.1:6380`. The local database is development-only; no production data or credentials belong there.

## 3. Optional observability overlay

```bash
docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml \
  --profile observability config
# Start only with owner approval and disk/memory headroom:
docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml \
  --profile observability up -d
```

Validate the collector configuration with the pinned collector image before starting:
`docker run --rm -v "$PWD/deployment/observability:/etc/otelcol:ro" <otelcol-image> validate --config=/etc/otelcol/otel-collector-config.yaml`.
Loki/Tempo are optional AGPLv3 components (licence register §3.1 of the technology selection); do not start or delete optional stores without authorisation.

## 4. Staging/integration Compose profile (Caddy TLS, SOPS/age)

The staging overlay `deployment/compose.staging.yaml` adds `migrate`, `api`, `worker`, `frontend` and `caddy` services behind the `staging` profile. It is a single-host integration profile, not a production HA deployment.

1. **Provision runtime secrets (deployment host step).** Copy `deployment/staging/.sops.yaml.example` to a host `.sops.yaml` (or pass `--config`) and replace the placeholder with the approved public age recipient. Encrypt `deployment/staging/secrets.env` per those rules (`*.sops.env`), decrypt only on the deployment host into a gitignored env file, and place file-based Docker secrets under `deployment/staging/secrets/` (`rag_db_password`, `rag_reauth_hmac`, `rag_raw_content_key`) with mode `0600`. `sops` and `age` are not installed in the local profile; runtime SOPS decryption was not executed. OIDC endpoints in `staging.env.example` use `.invalid` placeholders until an approved IdP is supplied.
2. **Validate configuration (executed in Step 2):**
   ```bash
   docker compose -f deployment/compose.yaml -f deployment/compose.staging.yaml \
     --profile staging --env-file deployment/staging/staging.env.example config -q
   docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml \
     -f deployment/compose.staging.yaml --profile staging --profile observability \
     --env-file deployment/staging/staging.env.example config -q
   ```
   Both exited 0; rendered services: `postgres`, `migrate`, `valkey`, `api`, `frontend`, `caddy`, `worker`.
3. **Start (not executed in Step 2; recorded limitation):** after secrets exist, `RAG_STAGING_ENV_FILE`/`RAG_STAGING_SECRET_ENV_FILE` may point at runtime files and `docker compose -f deployment/compose.yaml -f deployment/compose.staging.yaml --profile staging up -d --build`. API/worker/frontend image builds, migrations through the one-shot `migrate` service and a full stack run were not executed.
4. **Caddy TLS configuration.** `deployment/staging/Caddyfile` terminates TLS with `tls internal` (local CA only; no production certificate claim), redirects HTTP `8080` to HTTPS `8443`, routes `/api/*`, `/health`, `/ready` to `api:8000` and everything else to `frontend:8501`, and sets HSTS, `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy` while removing `Server`. Loopback-only ports by default. The Caddyfile was validated with the pinned `caddy:2-alpine` image and a real local TLS handshake/proxied 200 smoke test; `caddy fmt` is required before re-validation after edits.
5. **Post-start smoke:** `curl -k https://localhost:8443/health`, `/ready`, and check the security headers on a 200 response; confirm the `migrate` service exited 0 and API `/ready` is healthy.

## 5. Container images

- `deployment/docker/api.Dockerfile` and `frontend.Dockerfile` use digest-pinned `python:3.12-slim` bases, install `requirements.lock` (the frontend also pins `streamlit==1.69.0` explicitly because Streamlit is not in the lock — recorded limitation), run as non-root UID/GID 10001 and use `container_entrypoint.py` to build `RAG_DATABASE_URL` from `RAG_DB_PASSWORD_FILE` with URL encoding.
- Build tags used by the staging overlay: `rag-platform-api:staging`, `rag-platform-frontend:staging`. Record image digests when built; no image build was executed in the Step 2 verify pass.

## 6. Kubernetes production reference

- Kustomize base: `deployment/k8s/base` (5 resources: `service/rag-api`, `service/rag-streamlit`, `deployment.apps/rag-api`, `deployment.apps/rag-celery-worker`, `deployment.apps/rag-streamlit`). Manifests are secret-free: `envFrom.secretRef` only (`rag-api-secrets`), no `Secret` objects or literal values, non-root, `allowPrivilegeEscalation: false`, read-only root filesystem, `capabilities.drop: [ALL]`, resource limits and probes.
- Helm chart: `deployment/k8s/helm/rag-platform` mirrors the same workload set with values for images/replicas/resources and external `secretRef` only (`values.yaml`). Render with `helm template rag-platform deployment/k8s/helm/rag-platform`.
- Server-side validation (executed in Step 2 with `kind 0.33.0` / `helm 4.3.3`): `bash scripts/k8s_server_lint.sh` creates an ephemeral kind cluster, accepts the 5 Kustomize resources and the 5 Helm-rendered resources via `kubectl apply --dry-run=server --validate=strict`, lints 1 chart with 0 failures, and deletes the cluster (trap). Result: exit 0, no clusters left.
- Limitations: validation is API-server schema/admission on an ephemeral local cluster only; no production cluster, policy engine, image pull, Helm install/upgrade or workload startup was exercised. The chart adds no ingress/database/observability components.

## 7. Release, promotion and rollback gate

- Register a release candidate with pinned required artifact roles (`code_image`, `model`, `prompt`, `embedding_model`, `index`); promotion fails closed on failed bound gates (`gate_not_passed`), requires an approved `production_release` binding for production/controlled stages (`approval_required`), and requires an active unexpired verification waiver or approved rollback when the environment has a failed verification (`waiver_required`).
- `POST /api/v1/releases` for production/controlled stages without `approval_id` creates a pending `production_release` approval bound to the newly created pending release using caller-supplied policy version/quorum/expiry; the approval-decision hook promotes to `deployed` with a deployment event and audit.
- Verification is read-only: `POST /api/v1/releases/{release_id}/verify` with `include_read_only_probes: true` checks pinned artifact roles, failed gates and linked validated evidence with database reads only. External URL probes are not implemented (Q-002 probe-target policy unresolved).
- Rollback: `POST /api/v1/rollbacks` creates a pending `rollback` approval bound to the preallocated rollback record when `approval_id` is omitted; the approval hook activates it to `executing` with a `rollback_started` deployment event. Rollback targets must be same-tenant known-good releases in the same environment and `verified` requires `verification_result='pass'` plus completion time. Deployment-level rollback also means redeploying the previous image tag/digest with `docker compose` or `kubectl rollout undo`; that infrastructure action is separate from the product rollback record.
- **No production promotion is authorised.** Production release approval, real environment targets and live verification probe wiring remain owner decisions.

## 8. CI, SBOM and supply-chain gate

- CI definition: `.github/workflows/ci.yml` with `permissions: contents: read`, separate `quality` (ruff, format, mypy, unit), `integration` (`scripts/run_checks.sh --integration` with pgvector service) and `security-and-sbom` jobs. All jobs install exactly `requirements.lock` and the project with `pip install --no-deps -e .`.
- SBOM: `.venv/bin/python scripts/generate_sbom.py --requirements requirements.lock --output dist/sbom.cdx.json` emits a deterministic CycloneDX 1.5 JSON locked to the 104 locked packages (venv-only tools such as Playwright/Streamlit are excluded).
- Supply-chain validation: `.venv/bin/python scripts/check_supply_chain.py --requirements requirements.lock --licences-out dist/licence-inventory.json --sbom dist/sbom.cdx.json --secret-scan` checks lock pinning/duplicates, installed versions, licence classification (allowed/review/denied), SBOM coverage and secret patterns. Optional `--osv` performs a real OSV API lookup and reports advisories or an explicit `unavailable` status.
- Current local results and findings (4 review licences, 10 unique OSV advisories) are recorded in `docs/operations/2026-12-28-iter005-step2-supply-chain-licence-report.md`; no dependency upgrades were made.
- **Hosted CI execution is blocked**, not passed: the project directory is not a Git repository, the enclosing home-directory worktree has no commits and no remote, and `gh` is not authenticated. No commit/push was made. Re-run the three jobs' commands locally or in a hosted repository once Git access is authorised.

## 9. Post-deployment verification checklist

1. `docker compose ... config -q` exits 0; `migrate` completed; `alembic current` matches the latest revision (`0014_oidc_sessions`).
2. `/health` and `/ready` return 200; dependency degradation (PostgreSQL/Valkey) returns `503 dependency_degraded` and recovers without an API restart (verified with Toxiproxy drills).
3. TLS handshake succeeds for the configured hostname and security headers are present on 200 responses (local `tls internal` CA only).
4. OIDC sign-in completes through the configured issuer (local test IdP verified; corporate IdP not verified), cookies are HttpOnly/Secure/SameSite, and logout revokes the server-side session.
5. Generate the lock-based SBOM and run the supply-chain/licence/secret checks; attach results to the release evidence.

## 10. Known limitations and unresolved items

- No full staging stack `up --build` run, no runtime SOPS decryption, no real corporate IdP, no production certificate issuance, no object-lock S3 storage, no production data/credentials.
- Hosted CI not executed (no Git repository/remote/auth); SBOM artifact publication therefore unverified.
- Kubernetes validation is client/ephemeral-cluster admission only; no live cluster workloads.
- Supply-chain findings (LGPL-3.0-only `psycopg`/`psycopg-binary`, MPL-2.0 `certifi`/`pathspec`; OSV advisories on `cryptography 46.0.7`, `pytest 8.4.2`, `starlette 0.52.1`) are recorded for owner/legal and upgrade decisions; no upgrade or waiver was invented.
- Q-001..Q-016 remain unresolved: no SLO thresholds, retention values, provider/IdP choices, approver/quorum defaults or production environment targets are set here.
