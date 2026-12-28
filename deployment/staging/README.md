# Staging / integration Compose profile

This directory holds the single-host staging/integration overlay and its TLS
configuration. The minimal local profile in `deployment/compose.yaml` is
unchanged; this overlay adds the application services, migration job and Caddy
TLS ingress behind the `staging` profile.

## Files

- `Caddyfile` — Caddy 2 TLS termination and reverse proxy (`/api/*`, `/health`,
  `/ready` to the API; all other paths to the Streamlit frontend). It uses
  Caddy's local internal CA (`tls internal`) for this local staging profile
  only; production/staging certificates must use the approved corporate/ACME or
  platform ingress strategy.
- `staging.env.example` — non-secret staging configuration template (OIDC
  endpoint placeholders, service URLs, Docker-secret file paths, telemetry OTLP
  collector endpoint). Copy/decrypt to a runtime file and set
  `RAG_STAGING_ENV_FILE` if overriding.
- `secrets.env.example` — empty secret-key template; never put real values in
  version control.
- `.sops.yaml.example` — SOPS creation-rule template for `*.sops.env` files
  with an age recipient placeholder; copy to a deployment-host `.sops.yaml`
  (or pass with `sops --config`) after replacing the placeholder with the
  approved public recipient key. `sops`/`age` are not installed in the local
  development profile.
- `secrets/` — gitignored runtime directory for SOPS/age-decrypted or
  platform-injected Docker secret files (`rag_db_password`,
  `rag_reauth_hmac`, `rag_raw_content_key`).

## SOPS/age and platform-secret approach

1. Copy `.sops.yaml.example` to a deployment-host `.sops.yaml` (or pass it via
   `sops --config`) and replace the placeholder age recipient with the approved
   public key. Create a SOPS/age-encrypted environment file (for example
   `staging-secrets.sops.env`) using that recipient; decrypt it only in the
   deployment environment into a gitignored `secrets.env` or inject the values
   through the platform secret manager.
2. Place file-based secrets under `deployment/staging/secrets/` and keep them
   mode `0600`. `deployment/docker/container_entrypoint.py` reads
   `RAG_DB_PASSWORD_FILE` and constructs `RAG_DATABASE_URL` inside the
   container; the password is not stored in Compose or committed env files.
3. Set `RAG_STAGING_ENV_FILE` / `RAG_STAGING_SECRET_ENV_FILE` only in the
   deployment environment; never commit decrypted files or real credentials.

## Validate and run

```bash
docker compose -f deployment/compose.yaml -f deployment/compose.staging.yaml \
  --profile staging --env-file deployment/staging/staging.env.example config -q

# Optional observability stores/collector overlay (profile observability):
docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml \
  -f deployment/compose.staging.yaml --profile staging --profile observability \
  --env-file deployment/staging/staging.env.example config -q

# Start after provisioning runtime secrets and env files:
# docker compose -f deployment/compose.yaml -f deployment/compose.staging.yaml \
#   --profile staging up -d --build
```

The Caddy ports bind only to `127.0.0.1` by default (`8443` HTTPS, `8080`
HTTP redirect); override `RAG_STAGING_HTTPS_PORT`/`RAG_STAGING_HTTP_PORT` only
for an isolated host/network. This profile is not a production HA deployment;
no production credentials/data or retention/SLO values are configured here.
