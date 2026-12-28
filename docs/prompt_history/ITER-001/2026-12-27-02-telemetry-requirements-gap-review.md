# Prompt History — ITER-001 — Telemetry Requirements Gap Review

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-001 |
| Record | 2026-12-27-02 |
| Date | 2026-12-27 |
| Mode | READ-ONLY review |
| Outcome | Review completed; 16 gaps reported with proposed requirements; no document modified, no tracker or execution-log entry added |

## Prompt (verbatim)

````text
Perform a READ-ONLY telemetry requirements gap review for PROJECT 08.

Review:
- docs/business_requirements.md
- docs/acceptance_criteria.md
- docs/example_operational_scenarios.md
- docs/business_problem_analysis.md

Check whether requirements clearly define:

1. Telemetry sources and monitored RAG components.
2. Metrics, logs and distributed traces.
3. Collection methods (push/pull) and endpoints.
4. Common identifiers: request ID, trace ID, ingestion/run ID and model/config version.
5. Timestamps, service metadata and correlation across components.
6. Telemetry validation, missing data and duplicate events.
7. Authentication, retention, access control and sensitive-data redaction.
8. Behavior when the monitoring or telemetry pipeline becomes unavailable.

For every gap, report:
- Requirement or section reference.
- Missing detail.
- Operational impact.
- Proposed requirement and priority.

Do not modify existing documents or create application code.

Save the exact prompt and review outcome in:
docs/prompt_history/ITER-001/

Do not update trackers or execution logs in this task.

Stop after presenting the findings and await approval.
````

## Review outcome

Documents read: `docs/business_requirements.md` (§1.2, §1.4–1.7, §1.10, §1.13, §2, §5–§7), `docs/acceptance_criteria.md` (AC-03, AC-06, AC-17, AC-21, AC-23, AC-24, AC-26; T-04, T-12), `docs/example_operational_scenarios.md` (S-01, S-03, S-07 evidence and processing sections), `docs/business_problem_analysis.md` (§6 BP-01..BP-10, §7 proposed solution).

Existing coverage found: FR-OBS-01..05 (structured metrics, logs, traces; query; retention), FR-INT-04 (correlation/request ID propagation, span per stage), FR-INT-05 (token usage/model/latency per call), FR-INT-06 and REL-06 (monitoring outage must not fail serving; buffer/sample; report gaps), FR-PERF-01..05 (per-stage latency, error/retry rates, version labels), FR-HEALTH-01..04 (liveness/readiness, dependency health, unknown state with time since last check), FR-INFRA-01..04, FR-VER-03 (version attribution), FR-STATE-01/03/05, NFR-OBS-01 (self-observability), NFR-SCALE-02 (sampling rate recorded), NFR-DATA-01, INF-03, SEC-01..08, AC-03/06/17/23/24/26, T-04/T-12, S-01/S-03/S-07 evidence lists.

### Gaps

| Gap | Area | Reference | Missing detail | Operational impact | Proposed requirement (priority) |
|---|---|---|---|---|---|
| TG-01 | Sources | FR-OBS-01..03, FR-HEALTH-01, FR-PERF-01 | No enumerated telemetry source inventory: which components (RAG API, ingestion workers, evaluation runners, vector store, LLM provider, infrastructure) emit which signal types, who owns the instrumentation, how it is added (SDK/sidecar/agent), and what provider-side telemetry is unavailable | Signal coverage discovered during incidents; AC-06/AC-26 coverage cannot be proven from a defined inventory | FR-OBS-06 Telemetry source inventory and instrumentation ownership (M) |
| TG-02 | Metrics | FR-OBS-01, AC-06 | "Consistent naming, units, timestamps, labels" but no metric catalogue: no required metric list, metric types (counter/gauge/histogram), required labels, histogram bucket sets, or semantic conventions; AC-06 expects a "metric definitions document" as evidence but no requirement mandates it | Teams emit incompatible metrics; p95 comparison and baseline (AC-05) unreliable; dashboards/alerting built on ad-hoc names | FR-OBS-07 Metric catalogue and semantic conventions (M) |
| TG-03 | Logs | FR-OBS-02 | Log schema incomplete: no required field set beyond correlation ID/stage/severity, no log-level policy, no max volume or cost budget, and no requirement that trace ID/span ID appear in log records | Logs cannot be joined to traces; unbounded log volume; redaction fields vary per emitter | FR-OBS-08 Structured log schema, level policy and volume budget (M) |
| TG-04 | Traces | FR-OBS-03, FR-INT-04 | No trace contract: required span attributes, error/status recording, ingestion-path spans, links between async ingestion and query spans, or bounded span count per request; sampling only appears as an illustrative note in NFR-SCALE-02 | Traces explain the query path but not ingestion; incomplete spans on failures; high-cardinality cost without a contract | FR-OBS-09 Distributed trace contract (query and ingestion paths, error spans, attributes) (M) |
| TG-05 | Sampling | NFR-SCALE-02 | Sampling defined only for serving telemetry volume; no policy per signal type (metrics/logs/traces), no tail-based or error-biased rule, no requirement that sampled traces are still usable for incident evidence | Incident evidence may be missing exactly for failed requests; sampled and unsampled views disagree | FR-OBS-10 Sampling policy per signal with error-biased sampling (S) |
| TG-06 | Collection | FR-OBS-01, FR-HEALTH-01, INF-06 | No push/pull decision per signal type; no telemetry ingestion endpoint specification (protocol, ports, TLS, batching, compression, retry/ack semantics, max payload); Prometheus-style scrape paths/intervals are absent | Each component invents its own export path; gaps appear during collector changes; AC-26 collection cannot be verified against a spec | FR-OBS-11 Telemetry transport and ingestion endpoint contract (M) |
| TG-07 | Collection | INF-01, INF-04 | No requirement for collector/agent deployment: packaging, pinned version, CPU/memory limits, isolation from serving, horizontal scaling of the telemetry pipeline | Collector resource pressure can affect the monitored service; collector version drift | FR-OBS-12 Collector/agent packaging, resource limits and version pinning (S) |
| TG-08 | Identifiers | FR-INT-04, FR-OBS-02, FR-STATE-01, FR-VER-03, AC-03 | No identifier contract: formats and generation rule for request ID, trace ID/span ID (e.g. W3C trace context), ingestion/run ID, document/chunk ID, version/digest IDs and tenant/actor ID; no rule that all of these appear on logs, metric labels and span attributes; AC-03 lists lineage fields but not telemetry propagation | Cross-component correlation breaks at async boundaries (ingestion vs retrieval); AC-03/AC-17 audits find missing labels late; multiple ID schemes | FR-OBS-13 Identifier and context propagation contract (M) |
| TG-09 | Timestamps | FR-OBS-01, FR-INV-03, AC-23 | No timestamp standard: UTC ISO-8601 precision, event-time vs ingest-time distinction, monotonic clock for durations, late-arrival handling; no clock-synchronisation requirement or tolerated skew between hosts | Detection-latency measurement (AC-23) and incident timelines can be wrong by host skew; out-of-order events reorder evidence | FR-OBS-14 Timestamp standard: UTC, precision, event and ingest time (M); NFR-OBS-02 Clock sync and max skew with skew monitoring (M) |
| TG-10 | Metadata | FR-OBS-01, FR-VER-03 | No required service metadata on every signal: service/component name, environment, version or digest, instance/pod, region, stage; version attribution (FR-VER-03) is a goal without a field list | Metrics cannot be filtered per version/environment reliably; AC-17 attribution checks are ambiguous | FR-OBS-15 Required service and resource metadata attributes (M) |
| TG-11 | Validation | FR-OBS-01, NFR-OBS-01 | No telemetry schema validation: what happens to malformed events (reject/quarantine/repair), schema versioning, or accounting of rejected events | Bad telemetry silently corrupts series or is dropped unobserved; schema changes break consumers | FR-OBS-16 Telemetry schema validation and rejected-event accounting (M) |
| TG-12 | Missing data | REL-06, FR-HEALTH-02, NFR-OBS-01, S-07 | No per-series freshness requirement: expected interval per signal, staleness threshold, "no data" vs "zero" semantics, gap records, and how gaps surface in queries/dashboards; REL-06 says gaps must be reported but not how | Zero-looking charts hide broken pipelines; incorrect baselines and false negatives in alerting | FR-OBS-17 Telemetry freshness and gap detection with explicit no-data semantics (M) |
| TG-13 | Missing data | NFR-OBS-01 | No data-quality SLIs for the telemetry pipeline itself (ingest lag percentiles, % expected series present, rejected-event rate, drop counts) with targets | Cannot tell whether a quiet period is healthy or a pipeline fault | FR-OBS-18 Telemetry pipeline data-quality SLIs (S) |
| TG-14 | Duplicates | FR-STATE-03, REL-02 | Reconciliation and idempotency exist for workflow records, not for telemetry events: no duplicate-event suppression, dedupe key, out-of-order/late tolerance window, or duplicate counters | Retries and replay double-count metrics, skewing rates and AC-06/AC-23 figures | FR-OBS-19 Duplicate, late and out-of-order telemetry event handling (M) |
| TG-15 | Volume | NFR-SCALE-02, SEC-08 | No cardinality guardrails: label-length/value limits, per-tenant series limits, metric/log ingestion rate caps with behaviour when exceeded | Unbounded series growth can exhaust the metrics store and take down monitoring | FR-OBS-20 Cardinality and volume guardrails with defined overflow behaviour (S) |
| TG-16 | Security | SEC-01, SEC-02, SEC-04, SEC-06, FR-OBS-04/05, APR-06 | Telemetry-specific gaps: per-source authentication/scoping of ingest (which emitter may write which namespace), tenant isolation on telemetry queries, retention defaults per signal type (metrics/logs/traces) with legal hold, where redaction is enforced (ingest vs query) and how it is verified, PII field classification for telemetry payloads | One compromised emitter can forge or poison telemetry; cross-tenant visibility; retention breaches; prompts/PII leaking via logs or traces | FR-OBS-21 Telemetry ingest authentication and per-tenant scoping (M); FR-OBS-22 Retention matrix per signal type (M); FR-OBS-23 Redaction at ingest and query with recorded policy version (M); NFR-SEC-04 Telemetry tenant isolation (M) |
| TG-17 | Pipeline outage | FR-INT-06, REL-06, NFR-SCALE-02 | "Buffered locally / sampling" is not bounded: no buffer size, durability, TTL, spill-to-disk rule, drop priority, or drop counters; no backpressure signal to the emitter | Unbounded memory growth in the serving process during an outage; unknown data loss; serving degradation caused by monitoring | FR-OBS-24 Bounded local telemetry buffer with TTL, drop policy and drop counters (M); FR-OBS-25 Backpressure signalling to emitters (S) |
| TG-18 | Pipeline outage | NFR-OBS-01, REL-06, FR-HEALTH-02 | No blind-spot detection: no per-source heartbeat expectation, no alert when a source goes silent, no degraded-mode flag exposed to the query API/UI, no idempotent replay rule for buffered telemetry, no explicit health checks for the monitoring stack's own dependencies (metrics store, collector) | Silent telemetry loss with no alert; users read stale dashboards as current; replay creates duplicates | FR-OBS-26 Per-source heartbeat and blind-spot alerting (M); FR-OBS-27 Degraded-mode/telemetry-gap flag in query API and UI (M); FR-OBS-28 Idempotent replay of buffered telemetry on recovery (S); FR-OBS-29 Health checks for the monitoring pipeline's own dependencies (S) |

Gap count: 18 rows, TG-01..TG-18, covering the eight review areas (sources, metrics/logs/traces, collection, identifiers, timestamps and metadata, validation/missing/duplicate, security/retention/access, pipeline unavailability).

### Proposed acceptance criteria (not added)

- AC-34 Telemetry source coverage and schema conformance — every source in the FR-OBS-06 inventory emits its declared signals; 100% of sampled events validate against the schema; rejected-event count reported.
- AC-35 Identifier and context completeness — 100% of sampled logs, spans and metric series carry the FR-OBS-13 identifiers; trace context joins a request through every stage.
- AC-36 Timestamp and metadata conformance — 0 events missing UTC event/ingest timestamps or FR-OBS-15 metadata; measured skew within NFR-OBS-02 tolerance in a clock-skew injection test.
- AC-37 Validation, gap and duplicate handling — injected malformed, missing, duplicated and out-of-order events produce the defined counters and no silent corruption; gaps surface as no-data, not zero.
- AC-38 Telemetry access, retention and redaction — per-source auth and tenant isolation tests pass; retention expiry and legal hold verified per signal; 0 secrets/PII in sampled telemetry after redaction.
- AC-39 Telemetry pipeline outage — with the collector blocked, serving latency/error rate stay within tolerance, buffer stays within its bound, drop counters increment, and a blind-spot alert fires within the configured target; replay produces no duplicates.

### Status

Review only. No file in `docs/` other than this record was created or modified; `iteration_tracker.md` and `phase_execution_log.md` were not updated, per the prompt. Findings await project-owner approval before any requirement is added.
