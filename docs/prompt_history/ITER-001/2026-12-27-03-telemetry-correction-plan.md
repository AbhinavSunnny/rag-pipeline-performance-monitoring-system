# Prompt History — ITER-001 — Telemetry Gaps Correction Plan (proposed)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-001 |
| Record | 2026-12-27-03 |
| Date | 2026-12-27 |
| Status | PROPOSED — awaiting project-owner approval; no requirement or acceptance criterion modified |
| Input | 18 telemetry gaps TG-01..TG-18 from record 2026-12-27-02 |

## Prompt (verbatim)

````text
Refine the 18 telemetry gaps (TG-01 to TG-18) into a proposed ITER-001 correction plan.

Organize them into three groups:

1. Observability foundation.
2. Telemetry data quality and security.
3. Monitoring resilience.

For each proposed requirement:

- Check for duplication or overlap with existing requirements.
- Verify requirement IDs and avoid ID collisions.
- Preserve existing requirement IDs and wording unless a correction is necessary.
- Separate mandatory business/operational requirements from implementation decisions belonging in ITER-002.
- Define measurable acceptance criteria where necessary.
- Identify dependencies between requirements.
- Flag anything unnecessary or excessive for this project's scope.

Do not modify existing requirements or acceptance criteria.

Save the exact prompt and findings in:
docs/prompt_history/ITER-001/

Do not update trackers or execution logs.

Return a prioritized correction plan and wait for approval.
````

## Plan

### 0. ID allocation and collision check

| ID family | In the documents today | Pending proposals not yet applied | Reserved for this plan |
|---|---|---|---|
| FR-OBS | FR-OBS-01..05 | — | FR-OBS-06..FR-OBS-28 (FR-OBS-29 dropped, see §4) |
| NFR-OBS | NFR-OBS-01 | — | NFR-OBS-02 |
| NFR-SEC | NFR-SEC-01..03 | — | NFR-SEC-04 |
| AC | AC-01..26 | AC-27..AC-33 (frontend review, record 2026-12-27-02's predecessor review; not applied) | AC-40..AC-45 |

Verified by grepping all seven documents: FR-OBS-06+ and NFR-OBS-02 / NFR-SEC-04 do not exist; AC stops at AC-26. Telemetry ACs start at AC-40 so they cannot collide with the frontend review's AC-27..AC-33 if both are later approved. No existing requirement ID or wording is changed by this plan; existing overlapping requirements are listed per item and left intact.

### 1. Group 1 — Observability foundation

| Proposed ID | From | Requirement (proposed wording, summary) | Pri | Duplication / overlap with existing | Business requirement vs ITER-002 design | Depends on | AC |
|---|---|---|---|---|---|---|---|
| FR-OBS-06 | TG-01 | Maintain a versioned inventory of telemetry sources: each monitored component (RAG serving API, ingestion workers, evaluation runners, vector stores, LLM/embedding/reranker providers, infrastructure), the signal types it emits, the owning team, and how instrumentation is added | M | New. FR-HEALTH-01 lists probes, FR-PERF-01 lists stages — neither defines emitters. Does not restate FR-INFRA-01/02 metric families | Business/operational: coverage must be declared and reviewable. ITER-002: SDK vs sidecar vs agent, language, directory layout | — | AC-40 |
| FR-OBS-07 | TG-01, TG-02 | Maintain a versioned metric definitions catalogue: every emitted metric has name, description, type (counter/gauge/histogram), unit, required labels and bucket definition; signals required by AC-05/AC-06/AC-26 must be listed | M | Formalises the "metric definitions document" already named as AC-06 evidence; does not alter FR-OBS-01 (emission rules) | Business: catalogue exists and is versioned with the release. ITER-002: exact metric names, bucket values, exposition format | FR-OBS-06 | AC-40, AC-41 |
| FR-OBS-08 | TG-03 | Log schema: every log record carries timestamp, level, service metadata, correlation ID, trace/span ID (where a trace exists), stage, message, error class; log levels and a per-service volume budget are defined and enforced | M | Extends FR-OBS-02 (which already requires correlation ID, stage, severity, redaction) with trace/span ID and level/volume policy; FR-OBS-02 wording left unchanged | Business: required fields and level policy. ITER-002: logging library, JSON vs other encoding, budget numbers | FR-OBS-13, FR-OBS-15 | AC-41 |
| FR-OBS-09 | TG-04 | Trace contract: a span per pipeline stage for query and ingestion paths, with status/error recording, required attributes (IDs, versions, token counts, document/chunk IDs) and a bounded span count per request; cross-stage links recorded for asynchronous work | M | Extends FR-OBS-03 and FR-INT-04 (span per stage) with the ingestion path, error status and attribute list; existing wording unchanged | Business: traces must cover both paths and failures. ITER-002: instrumentation library, propagator format, sampling algorithm, span naming | FR-OBS-13, FR-OBS-15, FR-OBS-07 | AC-41 |
| FR-OBS-10 | TG-05 | Sampling policy defined per signal type; failed and slow requests are always retained; sampling rate is recorded with the data it produced; sampled and unsampled views must not be mixed in one figure without a label | S | Refines NFR-SCALE-02 (already requires sampling rate recorded for serving telemetry volume); limited to trace/log policy and error-bias. Alternative to adding: a one-line clarification of NFR-SCALE-02 — owner's choice | Business: failures always kept, rates visible. ITER-002: head vs tail sampling, collector configuration | FR-OBS-08, FR-OBS-09 | AC-41 |
| FR-OBS-11 | TG-06 | Telemetry transport contract: for each signal type, state whether collection is push or pull, the endpoint(s), protocol, TLS requirement, batching/flush interval, retry/acknowledgement semantics and maximum payload | M | New. FR-INT-01 covers model provider endpoints only; FR-HEALTH-01 covers health endpoints only. No overlap with SEC-01 (auth) | Business: documented, authenticated, bounded transport. ITER-002: OTLP/Prometheus remote write/scrape choice, ports, paths, batch sizes | FR-OBS-06 | AC-40 |
| FR-OBS-12 | TG-07 | Collector/agent requirements: pinned version, CPU/memory limits, isolation from the serving process, and horizontal scaling of the telemetry pipeline | S | New. INF-01 covers container packaging generally; INF-02 covers stateless service scaling | Mostly ITER-002 design with a business constraint (must not consume serving headroom). Keep as operational requirement; numbers belong in ITER-002 | FR-OBS-11, FR-OBS-24 | AC-45 |
| FR-OBS-13 | TG-08 | Identifier contract: one documented format and generation rule for request ID, trace ID/span ID, ingestion run ID, evaluation run ID, document and chunk IDs, version/digest IDs, tenant and actor IDs; all of them are emitted on logs, metric labels, span attributes and audit events; trace context is propagated across synchronous and asynchronous boundaries via named headers | M | Consolidates FR-INT-04, FR-OBS-02, FR-STATE-01, FR-VER-03, AC-03 into one field-level contract; existing wording unchanged | Business: identifiers exist, propagate and are documented. ITER-002: W3C traceparent vs other format, UUID version, header names | — | AC-42 |
| FR-OBS-14 | TG-09 | Timestamp standard: UTC ISO-8601 with declared precision, both event time and ingest time recorded, monotonic clock used for durations, and declared behaviour for late-arriving events | M | Extends FR-OBS-01 ("timestamps") with the event/ingest distinction and precision; FR-INV-03 timeline benefits | Business: comparable timestamps and a stated late-data rule. ITER-002: storage precision, clock source | FR-OBS-13 | AC-42 |
| NFR-OBS-02 | TG-09 | Clock synchronisation: hosts use a synchronised time source; maximum tolerated skew is declared; skew is monitored and exceeding it raises a data-quality alert | M | New. NFR-OBS-01 is self-observability of the monitoring system, not clock skew | Business: skew bound and alert. ITER-002: NTP/chrony setup | FR-OBS-14, FR-OBS-26 | AC-42 |
| FR-OBS-15 | TG-10 | Required metadata on every signal: service/component, environment, version or digest, instance, region and stage; absent metadata is a validation failure (see FR-OBS-16) | M | Makes FR-VER-03 and FR-PERF-05 attribution concrete; existing wording unchanged | Business: which fields must be present. ITER-002: attribute names, encoding | FR-OBS-13 | AC-41, AC-42 |

### 2. Group 2 — Telemetry data quality and security

| Proposed ID | From | Requirement (proposed wording, summary) | Pri | Duplication / overlap with existing | Business requirement vs ITER-002 design | Depends on | AC |
|---|---|---|---|---|---|---|---|
| FR-OBS-16 | TG-11 | Telemetry validation: every event is validated against a versioned schema at ingest; malformed or schema-invalid events are rejected or quarantined with a reason, counted, and never silently merged into series | M | New for telemetry. FR-ING-02 covers document input, not telemetry; SEC-08 rate-limits APIs, not validation | Business: reject, count, do not corrupt. ITER-002: schema registry, validator, quarantine store | FR-OBS-07, FR-OBS-08, FR-OBS-09 | AC-43 |
| FR-OBS-17 | TG-12 | Freshness and gaps: each signal declares an expected interval; missing series are reported as "no data" with the gap duration and never as zero; gap intervals are recorded and queryable | M | Refines REL-06 ("report monitoring gaps explicitly") and FR-HEALTH-02 ("time since last successful check") from dependency level to series level | Business: no-data is distinct from zero, gaps recorded. ITER-002: staleness thresholds per signal, storage of gap records | FR-OBS-06, FR-OBS-11, FR-OBS-26 | AC-43 |
| FR-OBS-18 | TG-13 | Telemetry pipeline data-quality indicators: ingest lag, expected-vs-present series ratio, rejected-event rate and drop counts are published with targets | S | Overlaps NFR-OBS-01 (health, ingestion lag, queue backlog, storage). Adds measurable indicators rather than new capability; acceptable as a requirement, or fold as targets into NFR-OBS-01 (owner's choice) | Business: indicators and targets. ITER-002: collection method | FR-OBS-16, FR-OBS-17 | AC-43 |
| FR-OBS-19 | TG-14 | Duplicate, late and out-of-order telemetry: events carry an idempotency key; duplicates are suppressed inside a declared window; late/out-of-order events are accepted up to a declared limit or counted as dropped; all three cases are counted | M | Distinct from FR-STATE-03/REL-02 (workflow records). No existing overlap | Business: bounded dedupe/late rules. ITER-002: window size, store used for dedupe | FR-OBS-13 | AC-43 |
| FR-OBS-20 | TG-15 | Cardinality and volume guardrails: declared limits on label length/value sets and series per tenant; behaviour when a limit is exceeded is defined (reject/drop with counter) and alerted | S | Partially covered by SEC-08 (API rate limits) and NFR-SCALE-02 (sampling); those do not constrain metric cardinality | Business: defined limits and overflow behaviour. ITER-002: numeric limits, enforcement point | FR-OBS-07 | AC-43 |
| FR-OBS-21 | TG-16 | Telemetry ingest authentication and scoping: each source authenticates to the ingest endpoint with its own credential; a source may write only its declared namespace; unauthenticated or out-of-scope writes are rejected and counted | M | Extends SEC-01 (service-to-service authentication) from "components" to per-source telemetry ingest; SEC-01 wording unchanged | Business: per-source identity and namespace limit. ITER-002: mTLS vs token, credential issuance/rotation | FR-OBS-06, FR-OBS-11 | AC-44 |
| FR-OBS-22 | TG-16 | Retention matrix per signal type: default retention for metrics, logs, traces, evidence bundles and audit records is defined, versioned and configurable with legal-hold support | M | Refines FR-OBS-05 and SEC-06 with the missing per-signal defaults; both existing requirements retained unchanged | Business: defaults exist per signal. ITER-002: storage TTL mechanism | FR-OBS-06 | AC-44 |
| FR-OBS-23 | TG-16 | Redaction in telemetry: sensitive fields are redacted before storage and again on query; the redaction policy version is recorded with the data; unredacted access follows APR-06; redaction is verified by test | M | Builds on SEC-04 (redaction of secrets/sensitive fields) and NFR-SEC-02; adds the enforcement point, policy versioning and verification. APR-06 already covers privileged access | Business: redact before storage, policy version visible, verified. ITER-002: field list, redaction library, tokenisation | FR-OBS-08, FR-OBS-09 | AC-44 |
| NFR-SEC-04 | TG-16 | Tenant isolation for telemetry: queries, dashboards and exports return only the requesting tenant's data; isolation is verified by negative test | M | New. SEC-02 covers roles, not tenant boundaries | Business: isolation guarantee. ITER-002: namespace design, query enforcement | FR-OBS-13, FR-OBS-21 | AC-44 |

### 3. Group 3 — Monitoring resilience

| Proposed ID | From | Requirement (proposed wording, summary) | Pri | Duplication / overlap with existing | Business requirement vs ITER-002 design | Depends on | AC |
|---|---|---|---|---|---|---|---|
| FR-OBS-24 | TG-17 | Bounded local buffering: when the telemetry pipeline is unreachable, emitters buffer up to a declared size and TTL, spill or drop per a defined priority, keep buffer contents redacted, and expose drop counters | M | Makes FR-INT-06 and REL-06 ("buffer/sample telemetry") bounded and testable; both existing requirements kept | Business: bound, TTL, drop priority, counters. ITER-002: in-memory vs disk spool, eviction algorithm | FR-OBS-23 | AC-45 |
| FR-OBS-25 | TG-17 | Backpressure: the ingest endpoint signals saturation to emitters, and emitters honour it by reducing rate or sampling before dropping | S | New; relates to FR-INT-02 (timeouts/retries) but that is for dependency calls | Business: emitters must be told to reduce load. ITER-002: response codes, header or queue-depth signal | FR-OBS-11 | AC-45 |
| FR-OBS-26 | TG-18 | Blind-spot detection: each source sends a heartbeat or a declared expected cadence; absence beyond a declared window raises a data-quality alert naming the source and the missing signals | M | Uses FR-ALERT-01 detection and FR-HEALTH-02 unknown state; does not restate them | Business: silence must alert within a stated window. ITER-002: heartbeat mechanism, window per source | FR-OBS-06, FR-OBS-11 | AC-45 |
| FR-OBS-27 | TG-18 | Degraded-mode flag: when telemetry is missing or stale, the query API and operational UI mark affected views as degraded with the gap window, rather than showing data as current | M | Connects REL-06 ("report monitoring gaps explicitly") to the API/UI; FR-OBS-04 query and FR-API-03 views unchanged | Business: degraded flag and gap window shown. ITER-002: response field, UI treatment | FR-OBS-17 | AC-43 |
| FR-OBS-28 | TG-18 | Idempotent replay: buffered telemetry delivered after recovery passes through the same dedupe rule as live data, produces no duplicate counts, and replay completion is recorded | S | Depends on FR-OBS-19; no existing overlap | Business: replay must not change figures. ITER-002: replay mechanism, ordering | FR-OBS-19, FR-OBS-24 | AC-45 |

### 4. Dropped, merged or flagged as excessive

| Item | Disposition | Reason |
|---|---|---|
| FR-OBS-29 (health checks for the monitoring pipeline's own dependencies, from TG-18) | Dropped as a separate requirement | FR-HEALTH-01 already requires liveness/readiness for the monitoring system and probes for queue and database; NFR-OBS-01 requires self-monitoring. If the owner wants metrics-store and collector named explicitly, a one-line amendment to FR-HEALTH-01 is cleaner than a new ID |
| FR-OBS-10 (sampling policy) | Kept but marked optional-merge | NFR-SCALE-02 already mandates a recorded sampling rate; the only new content is error-biased retention and per-signal scope |
| FR-OBS-18 (pipeline data-quality indicators) | Kept as S, optional-merge into NFR-OBS-01 targets | NFR-OBS-01 covers the capability; only the measurable indicators are new |
| FR-OBS-12 (collector deployment) | Kept as S | Closest to an implementation decision; retained only for the resource-isolation constraint |
| FR-OBS-20 (cardinality guardrails) | Kept as S | Prevents metric-store exhaustion; numbers are ITER-002 |
| User-facing browser telemetry (RUM), eBPF/auto-instrumentation, cost optimisation, separate telemetry data lake | Not proposed | Out of scope for this monitoring control plane; no business problem in BP-01..BP-10 requires them |
| Per-tool-call token attribution | Not proposed | FR-INT-05 already covers per-call tokens; no business need for per-tool attribution |

### 5. Acceptance criteria (proposed, not added)

| Proposed AC | Target | Measurement method | Req refs |
|---|---|---|---|
| AC-40 Telemetry source and schema conformance | 100% of sources in the FR-OBS-06 inventory emit the declared signal types; 100% of sampled events validate against the versioned schema; rejected-event count reported | Inventory checklist compared against observed signals; schema validator over a sample window; evidence report | FR-OBS-06, FR-OBS-07, FR-OBS-11, FR-OBS-16 |
| AC-41 Signal contract conformance | 100% of sampled metrics match the catalogue (name, type, unit, labels, buckets); 100% of sampled logs carry the FR-OBS-08 fields; 100% of sampled query and ingestion traces have one span per stage with status and required attributes; sampling rate recorded | Automated checks against the contracts on a defined sample; per-signal pass/fail report | FR-OBS-07, FR-OBS-08, FR-OBS-09, FR-OBS-10, FR-OBS-15 |
| AC-42 Identifier, metadata and timestamp conformance | 100% of sampled events carry the FR-OBS-13 identifiers, FR-OBS-15 metadata and UTC event+ingest timestamps; one synthetic request's ID joins logs, traces, metrics and audit record; measured clock skew within the NFR-OBS-02 limit in a skew-injection test | End-to-end synthetic transaction check; skew injection; report with missing-field count = 0 | FR-OBS-13, FR-OBS-14, FR-OBS-15, NFR-OBS-02 |
| AC-43 Data-quality behaviour | Injected malformed, duplicated, late, out-of-order and missing events produce the defined counters and alerts; gaps appear as "no data" with gap window, never zero; 0 silent corruption | Fault-injection suite against the ingest path; assertions on counters, gap records and query output | FR-OBS-16, FR-OBS-17, FR-OBS-18, FR-OBS-19, FR-OBS-20, FR-OBS-27 |
| AC-44 Telemetry security | 100% of ingest attempts without valid source credentials rejected (0 accepted); out-of-scope namespace writes rejected; cross-tenant queries return 0 foreign records; retention expiry and legal hold verified per signal type; 0 secrets or PII in sampled stored telemetry after redaction | Negative auth tests, namespace tests, tenant isolation tests, retention job test, PII/secret scan of stored samples | FR-OBS-21, FR-OBS-22, FR-OBS-23, NFR-SEC-04 |
| AC-45 Monitoring pipeline outage | With the collector blocked: serving p95 and error rate remain within baseline tolerance, buffer stays within its declared bound (0 unbounded growth), drop counters increment and reconcile, a blind-spot alert fires within the declared window (proposed ≤ 5 min, matching AC-23), and replay yields 0 duplicate counts | Failure-injection run with collector blocked and restored; metric assertions; alert timeline | FR-OBS-24, FR-OBS-25, FR-OBS-26, FR-OBS-28, FR-OBS-12 |

### 6. Dependency order

```
FR-OBS-06 (source inventory)
  ├─ FR-OBS-07 (metric catalogue) ─ FR-OBS-20
  ├─ FR-OBS-11 (transport contract) ─ FR-OBS-12, FR-OBS-21, FR-OBS-25, FR-OBS-26
  └─ FR-OBS-22 (retention matrix)

FR-OBS-13 (identifier contract) ─ FR-OBS-14 (timestamps) ─ NFR-OBS-02
        ├─ FR-OBS-08 (logs) and FR-OBS-09 (traces)
        ├─ FR-OBS-15 (metadata)
        ├─ FR-OBS-19 (dedupe) ─ FR-OBS-28 (replay)
        └─ NFR-SEC-04 (tenant isolation)

FR-OBS-07/08/09 ─ FR-OBS-16 (validation)
FR-OBS-23 (redaction) ─ FR-OBS-24 (bounded buffer) ─ FR-OBS-28
FR-OBS-06 + FR-OBS-11 + FR-OBS-17 ─ FR-OBS-26 (blind-spot) ─ FR-OBS-27 (degraded flag)
```

### 7. Prioritisation

| Tier | Requirements | Rationale |
|---|---|---|
| P1 — before ITER-002 architecture can be settled | FR-OBS-06, FR-OBS-07, FR-OBS-11, FR-OBS-13, FR-OBS-14, NFR-OBS-02, FR-OBS-15, FR-OBS-16, FR-OBS-21, FR-OBS-24, FR-OBS-26 | These fix contracts (what is emitted, from where, with which identifiers and times, under which trust boundary, and what happens when the pipeline is down). Changing them after components are designed is expensive; they also gate AC-05/AC-06 baseline work |
| P2 — required before release verification | FR-OBS-08, FR-OBS-09, FR-OBS-17, FR-OBS-19, FR-OBS-22, FR-OBS-23, NFR-SEC-04, FR-OBS-27 | Complete the signal contracts and the data-quality/security behaviour that AC-40..44 measure |
| P3 — low priority, optional-merge | FR-OBS-10, FR-OBS-12, FR-OBS-18, FR-OBS-20, FR-OBS-25, FR-OBS-28 | Refinements of existing requirements or operational guardrails; each can wait or be folded into its parent requirement |

### 8. ITER-002 implementation decisions deliberately excluded

OpenTelemetry vs vendor agents; Prometheus scrape vs push gateway; OTLP vs proprietary transport; port numbers, paths and TLS setup; histogram bucket values; concrete metric names; sampling algorithm; storage products for metrics/logs/traces; schema registry product; log encoding; redaction library and field list; credential mechanism and rotation period; dedupe storage; buffer spill implementation; numeric cardinality limits; heartbeat cadence values. These belong to ITER-002 architecture and must not appear as ITER-001 requirements.

### 9. Status

Plan only. No requirement, acceptance criterion, tracker or execution-log entry was created or modified. The proposed IDs are reserved in this record only; they become official only on approval.
