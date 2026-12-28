# ITER-004 Step 1 — Telemetry Instrumentation, Collector and Stores Report

| Field | Value |
|---|---|
| Iteration / step | ITER-004 Implementation Phase 2 — **Step 1 only** (RP-INSTR/RP-COL/RP-STORE foundations) |
| Document status | **Approved — 2026-12-27** by the project owner (Step 1 complete; Step 2 implemented — awaiting owner approval) |
| Revision | 0.1 (2026-12-27) |
| Date | 2026-12-27 |
| Approval of prior plan | ITER-004 plan approved 2026-12-27 per owner instruction "Approve ITER-004 plan and begin Step 1 only."; Step 0 readiness recorded in `docs/iterations/2026-12-27-iter004-step1-readiness-requirements.md` |
| Basis | ITER-004 plan Step 1; approved architecture/component design §2.11–2.13 (RP-INSTR/RP-COL/RP-STORE), TD-09..TD-12, FR-OBS-01..05/FR-OBS-30, FR-HEALTH-01..03, FR-INT-04, REL-05/06; Q-001..Q-016 remain unresolved |

> Step 1 only has been implemented. No Step 2 Operations API/console, alerting, incidents, releases, CI/CD, provider/golden-set or production deployment work was started. No cleanup/Docker pruning or Git operations were performed.

## 1. Files changed

Created:
- `rag/telemetry.py` — OpenTelemetry SDK runtime: `TelemetryConfig`/`TelemetryRuntime`, resource metadata (service/version/environment), bounded asynchronous `SanitizingSpanProcessor` (queue/drop counters, error-biased sampling preserving 100% error spans, exporter exception isolation), OTLP HTTP exporters (traces/metrics/logs), in-memory/console test exporters, allowlist redaction (`sanitize_attributes`, `redact_log_fields`), `TelemetryGapTracker` (no_data/stale/degraded/healthy), explicit FR-OBS-30 signal instruments (`rag.http.server.*`, `rag.ingestion.*`, `rag.retrieval.*`, `rag.answering.*`, `rag.suggestions.*`, `rag.telemetry.*`), W3C trace-context inject/extract, HTTP server-span/metrics middleware, SQLAlchemy/httpx/Celery auto-instrumentation hooks.
- `rag/health.py` — independent `DependencyHealthRegistry` with unknown/healthy/degraded/unhealthy states, check failures captured safely, last-success/last-failure timestamps.
- `rag/instrumentation.py` — compatibility facade for Step 7 callers/tests, now backed by the OTel SDK runtime; legacy `Span`/in-memory/console exporter views converted from SDK spans.
- `deployment/observability/otel-collector-config.yaml` — OTLP HTTP/gRPC receivers; memory_limiter; batch; `attributes/redact` deleting auth/cookie/query/url/raw prompt/response/evidence/db.statement/user-agent/client-address keys; resource scope processor; exporters to VictoriaMetrics remote write, Loki OTLP HTTP and Tempo OTLP HTTP; health_check extension; validated by `otelcol-contrib validate`.
- `deployment/observability/loki-config.yaml`, `deployment/observability/tempo-config.yaml` — local optional-store configurations (filesystem backend, short local retention placeholder; no production retention claim).
- `deployment/compose.observability.yaml` — optional `observability` profile with pinned collector/VictoriaMetrics/Loki/Tempo images, memory/CPU bounds, loopback-only ports and named volumes; merged Compose config validated with `docker compose config`.
- `tests/unit/test_step1_telemetry.py` (11 tests) — redaction allowlist/log redaction; SDK span attributes/context propagation; bounded queue/drop and exporter-failure isolation; error-biased sampling; gap states; FR-OBS-30 signal metrics; dependency health states; SQLAlchemy/httpx/Celery instrumentation wiring; collector/compose pin/config assertions; app runtime/middleware wiring.
- `docs/iterations/2026-12-27-iter004-step1-readiness-requirements.md` — Step 0 readiness/dependency/licence record.

Modified:
- `rag/config.py` — telemetry settings (`otel_*`, `telemetry_gap_expected_interval_seconds`), local defaults in-memory; OTLP selected via environment; no retention/SLO/provider defaults invented.
- `backend/api/app.py` — configures telemetry runtime on app creation, wires HTTP telemetry middleware, attaches answering/ingestion/suggestion telemetry sinks where services are injected; existing health/ready/routes preserved.
- `backend/services/ingestion.py` — optional `telemetry_sink`, records stage outcomes; no behavior change when unset.
- `backend/services/suggestions.py` — optional `telemetry_sink`, records completed job.
- `backend/api/ingestion_routes.py` — lazily-created `IngestionService` receives the runtime stage sink.
- `requirements.lock`, `pyproject.toml` — OpenTelemetry SDK/instrumentation/OTLP exporter pins added (Step 1 authorised dependencies only).
- `tests/unit/test_step7_instrumentation_ui.py` — existing token-redaction/instrumentation test remains compatible with the SDK-backed facade (span fields preserved).
- `README.md`, `configs/local.env.example` — telemetry configuration and optional observability profile instructions.

Unchanged: approved requirements, acceptance criteria, architecture/data model/API/UI contracts; no Step 2+ implementation; no production credentials/data; Q-001..Q-016 unresolved.

## 2. Step 1 implementation details

- **Instrumentation (RP-INSTR):** OpenTelemetry SDK providers with service/version/environment resource attributes; HTTP server spans use manual OTel middleware with allowlisted attributes only (`http.request.method`, `http.route`, `url.path`, `http.response.status_code`, `correlation.id`), never headers, query values, bodies, raw prompt/answer or evidence payloads; SQLAlchemy, httpx and Celery instrumented via the official OTel instrumentation packages (engine/client wiring with selected provider); manual `start_span`/child spans and W3C `traceparent` inject/extract helpers available.
- **Bounded queues/drop/sampling (RP-INSTR):** custom asynchronous span processor with bounded queue, visible `spans_dropped_queue`, `spans_exported`, `export_failures` counters and error-biased sampling (error spans always retained; success sample ratio configurable, default 1.0 locally); exporter exceptions never propagate into serving; telemetry gap tracker degrades explicitly.
- **Redaction:** emitter-side allowlist and recursive log-field redaction plus secret-pattern masking; collector-side defensive delete actions for sensitive attribute keys. No raw content/authorization/cookie/query values are exported; tests assert absence.
- **Signals (FR-OBS-30):** metric instruments registered for HTTP requests/duration, ingestion stage/extraction failures, retrieval duration/score, answering requests/duration/status/reason, grounding score, citations/citation failures, grounding violations, abstentions, suggestion jobs and telemetry drops/gaps; answering sink wired when `AnsweringService` is injected; ingestion/suggestion optional sinks wired when those services are constructed/injected.
- **Health (FR-HEALTH-01..03 foundation):** independent dependency registry with explicit states and last-success timestamps; checks run outside request path via caller; `/health`/`/ready` unchanged (Operations `/health/details` API is Step 2).
- **Collector/stores (RP-COL/RP-STORE foundations):** collector config validated by actual pinned `otelcol-contrib` binary (`validate --config=...`, exit 0); Compose overlay validated; local profile remains optional and was not started/pulled for stores in this stage (disk/memory conservation and profile optionality); no production collector/store deployment or retention policy claimed.
- **Local/OTLP config:** local defaults use in-memory exporters; staging/production can set `RAG_OTEL_*_EXPORTER=otlp` and `RAG_OTEL_EXPORTER_OTLP_ENDPOINT`; `RAG_OTEL_ENABLED=false` disables export intent in config (providers still initialized for safe hooks). No secrets or credentials configured.

## 3. Actual verification results

- `otelcol-contrib validate --config=deployment/observability/otel-collector-config.yaml` (pinned 0.142.0 image): exit 0 after correcting initial invalid exporter/config keys; no collector process was started for stores runtime.
- `docker compose -f deployment/compose.yaml -f deployment/compose.observability.yaml --profile observability config`: valid config output.
- Final `scripts/run_checks.sh --integration` run once after all Step 1 code changes:
  - ruff check: All checks passed
  - ruff format --check: 133 files already formatted
  - mypy: Success, no issues found in 52 source files
  - pytest unit: **41 passed** (30 prior + 11 new Step 1 tests)
  - pytest integration: **43 passed**
- Earlier targeted unit run: `pytest -q tests/unit/test_step1_telemetry.py -x` → 11 passed.

## 4. Recorded limitations and remaining work

- The optional local observability profile (`docker compose ... --profile observability up`) was not started; VictoriaMetrics/Loki/Tempo configs were authored and Compose-validated but not runtime-validated or connected in this stage. Collector config itself was validated with the pinned collector binary.
- Step 1 did not implement Step 2 Operations API endpoints (`/operations/overview`, `/health/details`, `/metrics/query`, `/telemetry/gaps`, `/slo/status`) or console/Plotly/Playwright/OIDC work; these remain Step 2.
- FR-OBS-30 signal instruments and hooks exist and are tested; live emission coverage is wired for HTTP requests, answering (when service injected), ingestion stage outcomes and suggestion job completion; retrieval duration and some citation/grounding-specific events are exposed as explicit hooks rather than fully wired into every existing retrieval/answering branch. This is recorded as a Step 1 gap to close during Step 2/3 wiring, not silently claimed complete.
- No production SLOs, thresholds, retention values, approvers or provider/source/golden-set choices were invented (Q-001..Q-016 remain unresolved); Q-016 has no default.
- Step 1 remains waiting for owner review/approval; no Step 2 work, no Git operations, no Docker cleanup/pruning, no unrelated changes.
