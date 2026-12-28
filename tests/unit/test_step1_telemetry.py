"""Unit tests for ITER-004 Step 1 telemetry, health and collector configuration."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from backend.api.app import create_app
from rag.config import Settings
from rag.health import DependencyHealthRegistry
from rag.telemetry import (
    TelemetryConfig,
    TelemetryGapTracker,
    TelemetryRuntime,
    configure_telemetry,
    get_telemetry_runtime,
    redact_log_fields,
    sanitize_attributes,
)

ROOT = Path(__file__).resolve().parents[2]


def test_redaction_allowlist_never_exports_secrets_queries_or_raw_content() -> None:
    attributes = sanitize_attributes(
        {
            "http.request.method": "POST",
            "http.route": "/api/v1/questions",
            "http.response.status_code": 200,
            "http.target": "/api/v1/questions?token=secret-query-token",
            "http.url": "http://example.test/api/v1/questions?api_key=secret",
            "url.query": "token=secret",
            "http.request.header.authorization": "Bearer super-secret",
            "http.request.header.cookie": "session=secret",
            "db.statement": "SELECT * FROM secret_table",
            "raw_prompt": "sensitive prompt content",
            "raw_response": "sensitive response content",
            "question": "what is the password?",
            "answer": "the password is hunter2",
            "tenant.id": "tenant_1",
            "correlation.id": "corr-1",
            "reason_code": "ok Bearer abc.def.ghi",
        }
    )
    assert attributes["http.request.method"] == "POST"
    assert attributes["http.route"] == "/api/v1/questions"
    assert attributes["http.response.status_code"] == 200
    assert attributes["url.path"] == "/api/v1/questions"
    assert attributes["tenant.id"] == "tenant_1"
    assert "Bearer abc.def.ghi" not in str(attributes["reason_code"])
    for forbidden in (
        "http.request.header.authorization",
        "http.request.header.cookie",
        "db.statement",
        "raw_prompt",
        "raw_response",
        "question",
        "answer",
        "url.query",
        "http.url",
    ):
        assert forbidden not in attributes
    assert "super-secret" not in str(attributes)
    assert "secret-query-token" not in str(attributes)


def test_structured_log_redaction_recurses_and_drops_sensitive_fields() -> None:
    redacted = redact_log_fields(
        {
            "stage": "retrieval",
            "request_id": "req_1",
            "authorization": "Bearer secret",
            "raw_prompt": "secret prompt",
            "nested": {"status": "ok", "password": "p", "token": "t"},
            "items": [{"answer": "hidden", "stage": "chunking"}],
            "reason_code": "Bearer zzz",
        }
    )
    assert redacted["stage"] == "retrieval"
    assert redacted["request_id"] == "req_1"
    assert redacted["nested"] == {"status": "ok"}
    assert redacted["items"] == [{"stage": "chunking"}]
    assert "secret" not in str(redacted)
    assert "Bearer" not in str(redacted["reason_code"])


def test_runtime_emits_redacted_otlp_compatible_spans_and_propagates_context() -> None:
    exporter = InMemorySpanExporter()
    runtime = TelemetryRuntime(
        TelemetryConfig(
            service_name="test-service",
            traces_exporter="memory",
            metrics_exporter="memory",
            logs_exporter="memory",
            success_sample_ratio=1.0,
        ),
        span_exporter=exporter,
    )
    try:
        with runtime.start_span(
            "parent",
            attributes={
                "tenant.id": "t1",
                "http.request.header.authorization": "Bearer secret",
                "http.target": "/path?token=hidden",
            },
        ):
            carrier = runtime.inject_trace_context({})
            context = runtime.extract_trace_context(carrier)
            with runtime.tracer.start_as_current_span("child", context=context):
                pass
        assert runtime.flush(5000)
        spans = exporter.get_finished_spans()
        assert [span.name for span in spans] == ["child", "parent"]
        parent, child = spans[1], spans[0]
        assert parent.attributes["tenant.id"] == "t1"
        assert parent.attributes.get("url.path") == "/path"
        assert "http.request.header.authorization" not in parent.attributes
        assert "hidden" not in str(parent.attributes)
        assert child.parent is not None
        assert child.parent.span_id == parent.context.span_id
        assert child.context.trace_id == parent.context.trace_id
        assert "traceparent" in carrier
        health = runtime.telemetry_health_snapshot()
        assert health["queue_depth"] == 0
        assert health["stats"]["spans_exported"] == 2
    finally:
        runtime.shutdown()


def test_bounded_queue_drops_without_blocking_and_exporter_failure_is_safe() -> None:
    release = __import__("threading").Event()

    class BlockingExporter(SpanExporter):
        def export(self, spans: object) -> SpanExportResult:
            release.wait(timeout=2.0)
            return SpanExportResult.SUCCESS

        def shutdown(self) -> None:
            release.set()

    runtime = TelemetryRuntime(
        TelemetryConfig(max_queue_size=1, schedule_delay_ms=10, traces_exporter="memory"),
        span_exporter=BlockingExporter(),
    )
    try:
        started = time.monotonic()
        for _ in range(20):
            with runtime.start_span("rapid"):
                pass
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        assert runtime.stats.spans_dropped_queue >= 1
        assert runtime.telemetry_health_snapshot()["queue_depth"] <= 1
    finally:
        release.set()
        runtime.shutdown()

    class FailingExporter(SpanExporter):
        def export(self, spans: object) -> SpanExportResult:
            raise RuntimeError("collector unavailable")

        def shutdown(self) -> None:
            return None

    failing = TelemetryRuntime(
        TelemetryConfig(schedule_delay_ms=10, traces_exporter="memory"),
        span_exporter=FailingExporter(),
    )
    try:
        with failing.start_span("still-serving"):
            pass
        assert failing.flush(2000)
        assert failing.stats.export_failures >= 1
        assert failing.stats.last_export_error == "RuntimeError"
        assert failing.gap_tracker.snapshot()["traces"]["state"] == "degraded"
    finally:
        failing.shutdown()


def test_error_biased_sampling_keeps_errors_and_drops_successes() -> None:
    exporter = InMemorySpanExporter()
    runtime = TelemetryRuntime(
        TelemetryConfig(success_sample_ratio=0.0, traces_exporter="memory"),
        span_exporter=exporter,
    )
    try:
        with runtime.start_span("successful"):
            pass
        with runtime.tracer.start_as_current_span("failed") as span:
            span.set_status(Status(StatusCode.ERROR))
        assert runtime.flush(2000)
        names = [item.name for item in exporter.get_finished_spans()]
        assert names == ["failed"]
        assert runtime.stats.spans_dropped_sampling == 1
    finally:
        runtime.shutdown()


def test_gap_tracker_reports_no_data_stale_degraded_and_healthy_states() -> None:
    tracker = TelemetryGapTracker(expected_interval_seconds=60)
    initial = tracker.snapshot()
    assert initial == {}
    assert tracker.snapshot().get("traces") is None
    tracker.record_success("traces")
    assert tracker.snapshot()["traces"]["state"] == "healthy"
    future = datetime.now(UTC) + timedelta(seconds=61)
    assert tracker.snapshot(now=future)["traces"]["state"] == "stale"
    tracker.record_failure("traces", "collector_unavailable")
    degraded = tracker.snapshot()["traces"]
    assert degraded["state"] == "degraded"
    assert degraded["failure_count"] == 1
    assert degraded["last_error"] == "collector_unavailable"
    fresh = TelemetryGapTracker()
    fresh.record_success("metrics.http")
    fresh._states["metrics.http"].last_success_at = None
    assert fresh.snapshot()["metrics.http"]["state"] == "no_data"


def test_metrics_emit_fr_obs_30_signal_families_without_raw_content() -> None:
    runtime = TelemetryRuntime(
        TelemetryConfig(traces_exporter="memory", metrics_exporter="memory", logs_exporter="memory")
    )
    try:
        runtime.record_http_request(
            method="POST",
            route="/api/v1/questions",
            status_code=200,
            duration_ms=12.5,
            tenant_id="tenant_1",
        )
        runtime.record_ingestion_stage("extraction", "quarantined", "tenant_1")
        runtime.record_retrieval(duration_ms=7.5, top_score=0.82)
        runtime.record_answer_telemetry(
            {
                "status": "answered",
                "reason_code": None,
                "grounding_score": 0.9,
                "citation_count": 1,
                "retrieval_top_score": 0.82,
                "retrieval_coverage": 0.75,
                "latency_ms": 50,
                "index_version_id": "idx_1",
                "model_version_id": "model_1",
                "question": "must-not-be-recorded",
                "answer": "must-not-be-recorded",
            }
        )
        runtime.record_answer_telemetry(
            {"status": "abstained", "reason_code": "insufficient_evidence", "citation_count": 0}
        )
        runtime.record_citation_failure("unresolved")
        runtime.record_grounding_violation("unsupported_claim")
        runtime.record_suggestion_job("completed")
        runtime.record_telemetry_drop("traces", "queue_full")
        runtime.emit_log(
            "INFO",
            "answer.completed",
            {"request_id": "req_1", "raw_prompt": "secret", "stage": "answering"},
        )
        metrics = runtime.metrics_snapshot()
        expected = {
            "rag.http.server.requests",
            "rag.http.server.duration",
            "rag.ingestion.stage",
            "rag.ingestion.extraction.failures",
            "rag.retrieval.duration",
            "rag.retrieval.score",
            "rag.answering.requests",
            "rag.answering.duration",
            "rag.answering.grounding.score",
            "rag.answering.citations",
            "rag.answering.citation_failures",
            "rag.answering.grounding_violations",
            "rag.answering.abstentions",
            "rag.suggestions.jobs",
            "rag.telemetry.dropped",
            "rag.telemetry.gap",
        }
        assert expected <= set(metrics)
        assert "must-not-be-recorded" not in str(metrics)
        assert "secret" not in str(metrics)
    finally:
        runtime.shutdown()


def test_health_registry_reports_unknown_healthy_degraded_unhealthy_and_exception() -> None:
    registry = DependencyHealthRegistry()
    registry.register("database", lambda: True)
    registry.register("queue", lambda: "degraded")
    registry.register("provider", lambda: False)
    registry.register("explodes", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    initial = registry.snapshot()
    assert initial["database"]["state"] == "unknown"
    checked = registry.check_all()
    assert checked["database"]["state"] == "healthy"
    assert checked["queue"]["state"] == "degraded"
    assert checked["provider"]["state"] == "unhealthy"
    assert checked["explodes"]["state"] == "unhealthy"
    assert checked["explodes"]["last_error"] == "RuntimeError"
    assert checked["database"]["last_success_at"] is not None
    unknown = DependencyHealthRegistry()
    unknown.register("missing_probe", lambda: True)
    assert unknown.snapshot()["missing_probe"]["state"] == "unknown"


def test_sqlalchemy_httpx_celery_instrumentation_wires_without_breaking_serving() -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    exporter = InMemorySpanExporter()
    runtime = TelemetryRuntime(
        TelemetryConfig(
            traces_exporter="memory", metrics_exporter="memory", logs_exporter="memory"
        ),
        span_exporter=exporter,
    )
    try:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        runtime.instrument_engine(engine)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
        runtime.instrument_clients()
        assert runtime.flush(3000)
        spans = exporter.get_finished_spans()
        assert any(
            "SELECT" in span.name.upper() or "sqlite" in str(span.attributes).lower()
            for span in spans
        )
        assert runtime._httpx_instrumented is True
        assert runtime._celery_instrumented is True
    finally:
        runtime.shutdown()


def test_collector_config_and_compose_pins_validate_redaction_and_arm64_targets() -> None:
    collector = yaml.safe_load(
        (ROOT / "deployment" / "observability" / "otel-collector-config.yaml").read_text()
    )
    processors = collector["processors"]
    assert "memory_limiter" in processors
    assert "batch" in processors
    redaction_actions = {
        action["key"]: action["action"] for action in processors["attributes/redact"]["actions"]
    }
    for key in (
        "http.request.header.authorization",
        "http.request.header.cookie",
        "http.url",
        "url.query",
        "raw_prompt",
        "raw_response",
        "db.statement",
    ):
        assert redaction_actions.get(key) == "delete"
    pipelines = collector["service"]["pipelines"]
    assert pipelines["traces"]["exporters"] == ["otlphttp/tempo"]
    assert pipelines["metrics"]["exporters"] == ["prometheusremotewrite/victoriametrics"]
    assert pipelines["logs"]["exporters"] == ["otlphttp/loki"]
    for pipeline in pipelines.values():
        assert "memory_limiter" in pipeline["processors"]
        assert "attributes/redact" in pipeline["processors"]
        assert "batch" in pipeline["processors"]
    compose = yaml.safe_load((ROOT / "deployment" / "compose.observability.yaml").read_text())
    services = compose["services"]
    assert {"otel-collector", "victoriametrics", "loki", "tempo"} <= set(services)
    for service in services.values():
        assert "@sha256:" in service["image"]
        assert service["profiles"] == ["observability"]
        assert service["mem_limit"]


def test_app_create_wires_telemetry_runtime_and_keeps_existing_health_surface() -> None:
    from fastapi.testclient import TestClient

    from rag.instrumentation import get_recent_spans

    app = create_app(Settings())
    runtime = get_telemetry_runtime()
    assert app.state.telemetry_runtime is runtime
    assert runtime.telemetry_health_snapshot()["config"]["service_name"] == "rag-platform-api"
    schema = app.openapi()
    assert "/health" in schema["paths"]
    assert "/ready" in schema["paths"]
    with TestClient(app) as client:
        response = client.get("/health", headers={"Authorization": "Bearer should-not-leak"})
    assert response.status_code == 200
    assert runtime.flush(3000)
    metrics = runtime.metrics_snapshot()
    assert "rag.http.server.requests" in metrics
    assert "rag.http.server.duration" in metrics
    spans = get_recent_spans()
    assert any(span.name == "HTTP request" for span in spans)
    assert "should-not-leak" not in str([span.as_dict() for span in spans])
    configure_telemetry(Settings())
