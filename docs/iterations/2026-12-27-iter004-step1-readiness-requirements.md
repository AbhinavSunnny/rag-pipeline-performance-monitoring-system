# ITER-004 Step 1 — Readiness and Dependency Confirmation

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Implementation Phase 2 — Step 0 readiness / Step 1 authorisation record |
| Date | 2026-12-27 |
| Status | Step 0 readiness recorded; Step 1 authorised and implemented; awaiting owner review |
| Basis | ITER-004 plan approved by owner instruction "Approve ITER-004 plan and begin Step 1 only." |

## 1. Environment and resource check

- Host: Apple Silicon arm64, 16 GB RAM (17,179,869,184 bytes), 8 CPUs.
- Disk at Step 0 check: 22 GiB available of 228 GiB (90% used) — improved from the earlier ITER-003 15 GiB check; no cleanup or Docker pruning performed.
- Docker Desktop present; existing images include pgvector/pgvector:pg17, valkey/valkey:8-alpine, and local Grafana/Prometheus images. No production data or credentials used.
- Open questions Q-001..Q-016 remain unresolved; no answers assumed. Test policies/fixtures only for any threshold-like values; no production SLO, retention, provider, source pin or approver values invented.

## 2. Dependencies authorised and installed for Step 1

Installed into `.venv` and pinned in `requirements.lock` / `pyproject.toml`:

- `opentelemetry-api==1.46.2`, `opentelemetry-sdk==1.46.2`, `opentelemetry-proto==1.46.2`, `opentelemetry-semantic-conventions==0.67b2`;
- `opentelemetry-exporter-otlp-proto-http==1.46.2`, `opentelemetry-exporter-otlp-proto-common==1.46.2`, `opentelemetry-exporter-otlp-common==0.67b2`, `opentelemetry-exporter-http-transport==0.67b2`;
- `opentelemetry-instrumentation==0.67b2`, `opentelemetry-instrumentation-fastapi==0.67b2`, `opentelemetry-instrumentation-asgi==0.67b2`, `opentelemetry-instrumentation-sqlalchemy==0.67b2`, `opentelemetry-instrumentation-httpx==0.67b2`, `opentelemetry-instrumentation-celery==0.67b2`;
- transitive `asgiref==3.14.0`, `googleapis-common-protos==1.76.0`.

Optional observability profile images pinned by tag + digest in `deployment/compose.observability.yaml` (not started):

- `otel/opentelemetry-collector-contrib:0.142.0@sha256:38c349c3b7a2fd7ea46700cde8fa13d35b699ef2ce245bdf34dae2a413512f76` (collector image pulled only for config validation; arm64 manifest digest verified: `sha256:4faa8c47703b885e6677f249657545941fa8a9fb469b5ab70dbfcac9db13651c`);
- `victoriametrics/victoria-metrics:v1.122.0@sha256:0156d3e9c4be6a29dbb45b6b551a1a09d48fed3858143f1e3e0ad16d6e875cc9` (arm64 manifest verified);
- `grafana/loki:3.5.0@sha256:4c431d2e6b9b38718694b31c5d56be7c80dc69c513215fde1aeb5b02cd4e2665` (arm64 manifest verified; AGPLv3 noted);
- `grafana/tempo:2.8.0@sha256:3cbb1b4eae79b158d25006d88abadb1f87ef98f8a902cd54c3bdffff78ea6cda` (arm64 manifest verified; AGPLv3 noted).

Not installed in Step 1 (deferred to their authorised steps): Plotly, Playwright/axe-core, k6, Toxiproxy, pgBackRest, parser libraries, OpenTelemetry SDK bridge for production collector/stores runtime, Keycloak, Kubernetes tooling. `streamlit==1.69.0` was previously installed in `.venv` during the owner-authorised Step 7 closure check and remains unlisted in requirements; this Step 1 lock update records only the OTel dependencies added here.

## 3. Step 1 scope and reporting boundary

Step 1 delivers OpenTelemetry SDK instrumentation, redaction/gap/health foundations, pinned collector configuration and the optional local observability Compose profile. It does not deliver Step 2 Operations API/console or later platform services; no production deployment, SLO/retention/provider/source values or architecture/AC changes.
