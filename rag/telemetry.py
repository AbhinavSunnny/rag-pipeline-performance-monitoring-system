"""OpenTelemetry SDK telemetry runtime, redaction, gaps and metrics for ITER-004 Step 1.

Design constraints:
- All exported telemetry passes through an explicit allowlist redaction filter;
  authorization headers, cookies, query values, request/response bodies, raw
  prompt/answer content and evidence payloads are never exported.
- Span export uses a bounded queue with visible drop counters; exporter failure
  never raises into the serving path.
- Each signal has an explicit gap/no-data state rather than a silent zero.
- Missing/unknown configuration remains visible; no production thresholds,
  SLOs or retention values are invented.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import (
    BatchLogRecordProcessor,
    ConsoleLogRecordExporter,
    InMemoryLogRecordExporter,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    InMemoryMetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    ConsoleSpanExporter,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from rag.config import Settings
from rag.health import DependencyHealthRegistry

logger = logging.getLogger(__name__)

SAFE_ATTRIBUTE_KEYS = {
    "http.request.method",
    "http.response.status_code",
    "http.route",
    "url.path",
    "url.scheme",
    "server.address",
    "server.port",
    "network.protocol.version",
    "db.system",
    "db.operation",
    "db.namespace",
    "db.name",
    "messaging.system",
    "messaging.operation",
    "messaging.destination.name",
    "rpc.system",
    "rpc.service",
    "rpc.method",
    "error.type",
    "correlation.id",
    "tenant.id",
    "kb.id",
    "stage",
    "status",
    "signal",
    "reason_code",
    "service.name",
    "service.version",
    "deployment.environment",
    "telemetry.sdk.name",
    "telemetry.sdk.language",
    "telemetry.sdk.version",
}
SAFE_ATTRIBUTE_PREFIXES = ("rag.", "app.", "job.", "queue.")
SENSITIVE_KEY_PARTS = (
    "authorization",
    "proxy-authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "prompt",
    "response",
    "question",
    "answer",
    "body",
    "evidence",
    "raw_",
    "content",
    "user_agent",
    "statement",
    "peer.ip",
    "client.address",
)
SECRET_VALUE_PATTERN = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9._~+/=-]+|sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*[:=]\s*\S+)"
)
_LEGACY_ATTRIBUTE_ALIASES = {
    "http.method": "http.request.method",
    "http.status_code": "http.response.status_code",
    "http.scheme": "url.scheme",
    "http.flavor": "network.protocol.version",
}
_MAX_ATTRIBUTE_LENGTH = 256


def _truncate(value: Any) -> Any:
    if isinstance(value, str):
        redacted = SECRET_VALUE_PATTERN.sub("[REDACTED]", value)
        return redacted[:_MAX_ATTRIBUTE_LENGTH]
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return None


def _is_sensitive_key(key: str) -> bool:
    if key in SAFE_ATTRIBUTE_KEYS:
        return False
    lower = key.lower()
    return any(part in lower for part in SENSITIVE_KEY_PARTS)


def _safe_key(key: str) -> bool:
    if key in SAFE_ATTRIBUTE_KEYS:
        return True
    if _is_sensitive_key(key):
        return False
    return key.startswith(SAFE_ATTRIBUTE_PREFIXES)


def sanitize_attributes(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return only allowlisted, redacted, scalar span attributes."""
    if not attributes:
        return {}
    result: dict[str, Any] = {}
    for raw_key, raw_value in attributes.items():
        key = str(raw_key)
        if key in ("http.url", "http.target", "url.full", "url.query"):
            if key in ("http.target", "url.path") and isinstance(raw_value, str):
                path = urlsplit(raw_value).path
                if path:
                    result.setdefault("url.path", _truncate(path))
            continue
        alias = _LEGACY_ATTRIBUTE_ALIASES.get(key, key)
        if alias == "url.path" and isinstance(raw_value, str):
            raw_value = urlsplit(raw_value).path
        if not _safe_key(alias):
            continue
        clean = _truncate(raw_value)
        if clean is not None:
            result[alias] = clean
    return result


def redact_log_fields(fields: Mapping[str, Any] | None, *, depth: int = 0) -> dict[str, Any]:
    """Recursively redact structured log fields while preserving scalar context."""
    if not fields or depth > 4:
        return {}
    result: dict[str, Any] = {}
    for raw_key, value in fields.items():
        key = str(raw_key)
        if _is_sensitive_key(key):
            continue
        if isinstance(value, Mapping):
            nested = redact_log_fields(value, depth=depth + 1)
            if nested:
                result[key] = nested
        elif isinstance(value, (list, tuple)):
            cleaned_list = []
            for item in value[:20]:
                if isinstance(item, Mapping):
                    cleaned_list.append(redact_log_fields(item, depth=depth + 1))
                else:
                    clean = _truncate(item)
                    if clean is not None:
                        cleaned_list.append(clean)
            result[key] = cleaned_list
        else:
            clean = _truncate(value)
            if clean is not None:
                result[key] = clean
    return result


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class TelemetryStats:
    spans_started: int = 0
    spans_ended: int = 0
    spans_exported: int = 0
    spans_dropped_queue: int = 0
    spans_dropped_sampling: int = 0
    export_failures: int = 0
    logs_exported: int = 0
    logs_dropped: int = 0
    last_export_error: str | None = None
    last_export_success_at: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def increment(self, name: str, amount: int = 1) -> None:
        with self._lock:
            setattr(self, name, int(getattr(self, name)) + amount)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "spans_started": self.spans_started,
                "spans_ended": self.spans_ended,
                "spans_exported": self.spans_exported,
                "spans_dropped_queue": self.spans_dropped_queue,
                "spans_dropped_sampling": self.spans_dropped_sampling,
                "export_failures": self.export_failures,
                "logs_exported": self.logs_exported,
                "logs_dropped": self.logs_dropped,
                "last_export_error": self.last_export_error,
                "last_export_success_at": self.last_export_success_at,
            }


@dataclass
class SignalGapState:
    signal: str
    state: str = "no_data"
    last_success_at: str | None = None
    last_failure_at: str | None = None
    failure_count: int = 0
    last_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "signal": self.signal,
            "state": self.state,
            "last_success_at": self.last_success_at,
            "last_failure_at": self.last_failure_at,
            "failure_count": self.failure_count,
            "last_error": self.last_error,
        }


class TelemetryGapTracker:
    """Explicit healthy/stale/no_data/degraded state for each telemetry signal."""

    def __init__(self, expected_interval_seconds: int = 60) -> None:
        self.expected_interval_seconds = expected_interval_seconds
        self._states: dict[str, SignalGapState] = {}
        self._lock = threading.Lock()

    def _get(self, signal: str) -> SignalGapState:
        if signal not in self._states:
            self._states[signal] = SignalGapState(signal=signal)
        return self._states[signal]

    def record_success(self, signal: str) -> None:
        now = _iso_now()
        with self._lock:
            state = self._get(signal)
            state.state = "healthy"
            state.last_success_at = now
            state.last_error = None
            self._update_stale_locked(datetime.now(UTC))

    def record_failure(self, signal: str, error: str | None = None) -> None:
        now = _iso_now()
        with self._lock:
            state = self._get(signal)
            state.state = "degraded"
            state.last_failure_at = now
            state.failure_count += 1
            state.last_error = (error or "telemetry export failure")[:200]

    def _update_stale_locked(self, now: datetime) -> None:
        for state in self._states.values():
            if state.state == "degraded":
                continue
            if state.last_success_at is None:
                state.state = "no_data"
                continue
            last = datetime.fromisoformat(state.last_success_at)
            if now - last > timedelta(seconds=self.expected_interval_seconds):
                state.state = "stale"
            else:
                state.state = "healthy"

    def snapshot(self, *, now: datetime | None = None) -> dict[str, dict[str, Any]]:
        with self._lock:
            self._update_stale_locked(now or datetime.now(UTC))
            return {key: value.as_dict() for key, value in sorted(self._states.items())}


class SanitizingSpanProcessor(SpanProcessor):
    """Bounded asynchronous span processor with sampling and redaction.

    This avoids blocking the serving path, keeps error traces at 100%, applies
    configurable success sampling, and exposes queue/drop counters.
    """

    def __init__(
        self,
        exporter: SpanExporter,
        *,
        max_queue_size: int = 2048,
        schedule_delay_ms: int = 5000,
        success_sample_ratio: float = 1.0,
        stats: TelemetryStats | None = None,
        gap_tracker: TelemetryGapTracker | None = None,
        batch_size: int = 256,
    ) -> None:
        self._exporter = exporter
        self._max_queue_size = max(1, max_queue_size)
        self._schedule_delay = max(0.01, schedule_delay_ms / 1000.0)
        self._success_sample_ratio = min(1.0, max(0.0, success_sample_ratio))
        self._stats = stats or TelemetryStats()
        self._gap_tracker = gap_tracker
        self._batch_size = max(1, batch_size)
        self._queue: queue.Queue[ReadableSpan] = queue.Queue(maxsize=self._max_queue_size)
        self._stop = threading.Event()
        self._export_lock = threading.Lock()
        self._worker = threading.Thread(target=self._run, name="otel-span-export", daemon=True)
        self._worker.start()

    def _span_has_error(self, span: ReadableSpan) -> bool:
        if span.status.status_code == StatusCode.ERROR:
            return True
        status_code = span.attributes.get("http.status_code") if span.attributes else None
        return isinstance(status_code, int) and status_code >= 500

    def _sanitized(self, span: ReadableSpan) -> ReadableSpan:
        attrs = sanitize_attributes(span.attributes)
        return ReadableSpan(
            name=span.name,
            context=span.context,
            parent=span.parent,
            resource=span.resource,
            attributes=attrs,
            events=(),
            links=span.links,
            kind=span.kind,
            status=span.status,
            start_time=span.start_time,
            end_time=span.end_time,
            instrumentation_scope=span.instrumentation_scope,
        )

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        self._stats.increment("spans_started")

    def on_end(self, span: ReadableSpan) -> None:
        self._stats.increment("spans_ended")
        if self._success_sample_ratio < 1.0 and not self._span_has_error(span):
            bucket = (int(span.context.trace_id) % 10000) / 10000.0
            if bucket >= self._success_sample_ratio:
                self._stats.increment("spans_dropped_sampling")
                return
        sanitized = self._sanitized(span)
        try:
            self._queue.put_nowait(sanitized)
        except queue.Full:
            self._stats.increment("spans_dropped_queue")

    def _export_batch(self, batch: list[ReadableSpan]) -> None:
        if not batch:
            return
        with self._export_lock:
            try:
                result = self._exporter.export(batch)
            except Exception as exc:  # exporter must never break serving
                self._stats.increment("export_failures")
                with self._stats._lock:
                    self._stats.last_export_error = exc.__class__.__name__
                if self._gap_tracker:
                    self._gap_tracker.record_failure("traces", exc.__class__.__name__)
                return
            if result == SpanExportResult.SUCCESS:
                self._stats.increment("spans_exported", len(batch))
                with self._stats._lock:
                    self._stats.last_export_success_at = _iso_now()
                if self._gap_tracker:
                    self._gap_tracker.record_success("traces")
            else:
                self._stats.increment("export_failures")
                with self._stats._lock:
                    self._stats.last_export_error = "exporter_failure"
                if self._gap_tracker:
                    self._gap_tracker.record_failure("traces", "exporter_failure")

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                first = self._queue.get(timeout=self._schedule_delay)
            except queue.Empty:
                continue
            batch = [first]
            while len(batch) < self._batch_size:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            self._export_batch(batch)
            for _ in batch:
                self._queue.task_done()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        deadline = time.monotonic() + timeout_millis / 1000.0
        while time.monotonic() < deadline:
            if self._queue.unfinished_tasks == 0 and not self._export_lock.locked():
                return True
            time.sleep(0.01)
        return False

    def shutdown(self) -> None:
        if not self._stop.is_set():
            self._stop.set()
        self._worker.join(timeout=5.0)
        remaining: list[ReadableSpan] = []
        while True:
            try:
                remaining.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if remaining:
            self._export_batch(remaining)
        self._exporter.shutdown()


class NoopSpanExporter(SpanExporter):
    def export(self, spans: Any) -> SpanExportResult:
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


@dataclass
class TelemetryConfig:
    enabled: bool = True
    service_name: str = "rag-platform-api"
    service_version: str = "0.1.0"
    environment: str = "local"
    traces_exporter: str = "memory"
    metrics_exporter: str = "memory"
    logs_exporter: str = "memory"
    otlp_endpoint: str = "http://127.0.0.1:4318"
    success_sample_ratio: float = 1.0
    max_queue_size: int = 2048
    schedule_delay_ms: int = 5000
    export_timeout_ms: int = 5000
    gap_expected_interval_seconds: int = 60
    max_log_queue_size: int = 1024

    @classmethod
    def from_settings(cls, settings: Settings) -> TelemetryConfig:
        return cls(
            enabled=settings.otel_enabled,
            service_name=settings.otel_service_name,
            service_version=settings.otel_service_version,
            environment=settings.app_env,
            traces_exporter=settings.otel_traces_exporter,
            metrics_exporter=settings.otel_metrics_exporter,
            logs_exporter=settings.otel_logs_exporter,
            otlp_endpoint=settings.otel_exporter_otlp_endpoint,
            success_sample_ratio=settings.otel_success_sample_ratio,
            max_queue_size=settings.otel_max_queue_size,
            schedule_delay_ms=settings.otel_schedule_delay_ms,
            export_timeout_ms=settings.otel_export_timeout_ms,
            gap_expected_interval_seconds=settings.telemetry_gap_expected_interval_seconds,
            max_log_queue_size=settings.otel_max_log_queue_size,
        )


class TelemetryRuntime:
    """Owns SDK providers, redacted exporters, metrics and gap/health state."""

    def __init__(
        self,
        config: TelemetryConfig | None = None,
        *,
        span_exporter: SpanExporter | None = None,
        metric_reader: Any = None,
        log_exporter: Any = None,
    ) -> None:
        self.config = config or TelemetryConfig()
        self.stats = TelemetryStats()
        self.gap_tracker = TelemetryGapTracker(self.config.gap_expected_interval_seconds)
        self.health_registry = DependencyHealthRegistry()
        self.resource = Resource.create(
            {
                "service.name": self.config.service_name,
                "service.version": self.config.service_version,
                "deployment.environment": self.config.environment,
            }
        )
        self.span_exporter = span_exporter or self._build_span_exporter()
        self.span_processor = SanitizingSpanProcessor(
            self.span_exporter,
            max_queue_size=self.config.max_queue_size,
            schedule_delay_ms=self.config.schedule_delay_ms,
            success_sample_ratio=self.config.success_sample_ratio,
            stats=self.stats,
            gap_tracker=self.gap_tracker,
            batch_size=256,
        )
        self.tracer_provider = TracerProvider(resource=self.resource)
        self.tracer_provider.add_span_processor(self.span_processor)
        self.tracer = self.tracer_provider.get_tracer("rag.telemetry", self.config.service_version)
        self.metric_reader = metric_reader or InMemoryMetricReader()
        readers: list[Any] = [self.metric_reader]
        periodic = self._build_metric_reader()
        if periodic is not None:
            readers.append(periodic)
        self.meter_provider = MeterProvider(resource=self.resource, metric_readers=readers)
        self.meter = self.meter_provider.get_meter("rag.telemetry", self.config.service_version)
        self._instruments = self._build_metrics()
        self.log_exporter = log_exporter or self._build_log_exporter()
        self.logger_provider = LoggerProvider(resource=self.resource)
        self.logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(
                self.log_exporter,
                schedule_delay_millis=self.config.schedule_delay_ms,
                max_export_batch_size=256,
                export_timeout_millis=self.config.export_timeout_ms,
                max_queue_size=self.config.max_log_queue_size,
                meter_provider=self.meter_provider,
            )
        )
        self.logger = self.logger_provider.get_logger("rag.telemetry", self.config.service_version)
        self._propagator = TraceContextTextMapPropagator()
        self._sqlalchemy_instrumented = False
        self._httpx_instrumented = False
        self._celery_instrumented = False

    def _build_span_exporter(self) -> SpanExporter:
        mode = self.config.traces_exporter
        if mode == "console":
            return ConsoleSpanExporter()
        if mode == "otlp":
            return OTLPSpanExporter(
                endpoint=f"{self.config.otlp_endpoint.rstrip('/')}/v1/traces",
                timeout=self.config.export_timeout_ms / 1000.0,
            )
        if mode == "none":
            return NoopSpanExporter()
        return InMemorySpanExporter()

    def _build_metric_reader(self) -> Any:
        mode = self.config.metrics_exporter
        if mode == "otlp":
            return PeriodicExportingMetricReader(
                OTLPMetricExporter(
                    endpoint=f"{self.config.otlp_endpoint.rstrip('/')}/v1/metrics",
                    timeout=self.config.export_timeout_ms / 1000.0,
                ),
                export_interval_millis=self.config.schedule_delay_ms,
            )
        if mode == "console":
            return PeriodicExportingMetricReader(
                ConsoleMetricExporter(), export_interval_millis=self.config.schedule_delay_ms
            )
        return None

    def _build_log_exporter(self) -> Any:
        mode = self.config.logs_exporter
        if mode == "console":
            return ConsoleLogRecordExporter()
        if mode == "otlp":
            return OTLPLogExporter(
                endpoint=f"{self.config.otlp_endpoint.rstrip('/')}/v1/logs",
                timeout=self.config.export_timeout_ms / 1000.0,
            )
        if mode == "none":
            return InMemoryLogRecordExporter()
        return InMemoryLogRecordExporter()

    def _build_metrics(self) -> dict[str, Any]:
        return {
            "http_requests": self.meter.create_counter(
                "rag.http.server.requests",
                unit="1",
                description="HTTP server requests by method, route and status",
            ),
            "http_duration": self.meter.create_histogram(
                "rag.http.server.duration",
                unit="ms",
                description="HTTP server request duration in milliseconds",
            ),
            "ingestion_stage": self.meter.create_counter(
                "rag.ingestion.stage",
                unit="1",
                description="Ingestion stage outcomes by stage and status",
            ),
            "extraction_failures": self.meter.create_counter(
                "rag.ingestion.extraction.failures",
                unit="1",
                description="Extraction failures/quarantine outcomes",
            ),
            "retrieval_duration": self.meter.create_histogram(
                "rag.retrieval.duration",
                unit="ms",
                description="Retrieval latency in milliseconds",
            ),
            "retrieval_score": self.meter.create_histogram(
                "rag.retrieval.score",
                unit="1",
                description="Retrieval candidate top score",
            ),
            "answer_requests": self.meter.create_counter(
                "rag.answering.requests",
                unit="1",
                description="Answering outcomes by status and reason code",
            ),
            "answer_duration": self.meter.create_histogram(
                "rag.answering.duration",
                unit="ms",
                description="Answering duration in milliseconds",
            ),
            "grounding_score": self.meter.create_histogram(
                "rag.answering.grounding.score",
                unit="1",
                description="Groundedness/faithfulness score",
            ),
            "citations": self.meter.create_histogram(
                "rag.answering.citations",
                unit="1",
                description="Citation count per answer",
            ),
            "citation_failures": self.meter.create_counter(
                "rag.answering.citation_failures",
                unit="1",
                description="Citation validation failures",
            ),
            "grounding_violations": self.meter.create_counter(
                "rag.answering.grounding_violations",
                unit="1",
                description="Detected grounding violations",
            ),
            "abstentions": self.meter.create_counter(
                "rag.answering.abstentions",
                unit="1",
                description="Abstention outcomes by reason code",
            ),
            "suggestion_jobs": self.meter.create_counter(
                "rag.suggestions.jobs",
                unit="1",
                description="Suggestion generation job outcomes",
            ),
            "telemetry_dropped": self.meter.create_counter(
                "rag.telemetry.dropped",
                unit="1",
                description="Telemetry spans/logs dropped or sampled out",
            ),
            "telemetry_gap": self.meter.create_counter(
                "rag.telemetry.gap",
                unit="1",
                description="Telemetry signal gap/failure events",
            ),
        }

    def start_span(
        self,
        name: str,
        *,
        attributes: Mapping[str, Any] | None = None,
        kind: SpanKind = SpanKind.INTERNAL,
    ) -> Any:
        safe = sanitize_attributes(attributes)
        return self.tracer.start_as_current_span(name, kind=kind, attributes=safe)

    def instrument_http(self, app: Any) -> None:
        install_http_middleware(app, self)

    def instrument_engine(self, engine: Any) -> None:
        if engine is None:
            return
        try:
            SQLAlchemyInstrumentor().instrument(
                engine=engine,
                tracer_provider=self.tracer_provider,
                meter_provider=self.meter_provider,
                enable_commenter=False,
            )
            self._sqlalchemy_instrumented = True
        except Exception as exc:  # instrumentation must never break startup
            self.gap_tracker.record_failure("sqlalchemy_instrumentation", exc.__class__.__name__)

    def instrument_clients(self) -> None:
        try:
            httpx_instrumentor = HTTPXClientInstrumentor()
            if httpx_instrumentor.is_instrumented_by_opentelemetry:
                httpx_instrumentor.uninstrument()
            httpx_instrumentor.instrument(
                tracer_provider=self.tracer_provider, meter_provider=self.meter_provider
            )
            self._httpx_instrumented = True
        except Exception as exc:
            self.gap_tracker.record_failure("httpx_instrumentation", exc.__class__.__name__)
        try:
            celery_instrumentor = CeleryInstrumentor()
            if celery_instrumentor.is_instrumented_by_opentelemetry:
                celery_instrumentor.uninstrument()
            celery_instrumentor.instrument(
                tracer_provider=self.tracer_provider, meter_provider=self.meter_provider
            )
            self._celery_instrumented = True
        except Exception as exc:
            self.gap_tracker.record_failure("celery_instrumentation", exc.__class__.__name__)

    def inject_trace_context(self, carrier: dict[str, str]) -> dict[str, str]:
        self._propagator.inject(carrier)
        return carrier

    def extract_trace_context(self, carrier: Mapping[str, str]) -> Context:
        return self._propagator.extract(dict(carrier))

    def record_http_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_ms: float,
        tenant_id: str | None = None,
    ) -> None:
        attributes: dict[str, Any] = {
            "http.request.method": method,
            "http.route": route,
            "http.response.status_code": int(status_code),
        }
        if tenant_id:
            attributes["tenant.id"] = tenant_id
        self._instruments["http_requests"].add(1, attributes)
        self._instruments["http_duration"].record(round(float(duration_ms), 3), attributes)
        self.gap_tracker.record_success("metrics.http")

    def emit_log(
        self,
        severity: str,
        event: str,
        fields: Mapping[str, Any] | None = None,
    ) -> None:
        safe_fields = redact_log_fields(fields or {})
        clean_event = str(event)[:100]
        try:
            self.logger.emit(
                severity_text=severity.upper(),
                body=clean_event,
                attributes={"event": clean_event, **safe_fields},
            )
            self.stats.increment("logs_exported")
            self.gap_tracker.record_success("logs")
        except Exception as exc:  # telemetry must not raise in request path
            self.stats.increment("logs_dropped")
            self.gap_tracker.record_failure("logs", exc.__class__.__name__)

    def record_ingestion_stage(self, stage: str, status: str, tenant_id: str | None = None) -> None:
        attrs: dict[str, Any] = {"stage": stage, "status": status}
        if tenant_id:
            attrs["tenant.id"] = tenant_id
        self._instruments["ingestion_stage"].add(1, attrs)
        if stage == "extraction" and status in ("quarantined", "failed"):
            self._instruments["extraction_failures"].add(1, attrs)

    def record_retrieval(self, *, duration_ms: float, top_score: float) -> None:
        self._instruments["retrieval_duration"].record(round(float(duration_ms), 3))
        self._instruments["retrieval_score"].record(float(top_score))

    def record_answer_telemetry(self, payload: Mapping[str, Any]) -> None:
        status = str(payload.get("status") or "unknown")
        reason_code = str(payload.get("reason_code") or "none")
        attrs = {"status": status, "reason_code": reason_code}
        indexing_version = payload.get("index_version_id")
        model_version = payload.get("model_version_id")
        if indexing_version:
            attrs["index_version_id"] = str(indexing_version)
        if model_version:
            attrs["model_version_id"] = str(model_version)
        self._instruments["answer_requests"].add(1, attrs)
        if status == "abstained":
            self._instruments["abstentions"].add(1, attrs)
        for key, instrument_name in (
            ("grounding_score", "grounding_score"),
            ("citation_count", "citations"),
        ):
            value = payload.get(key)
            if isinstance(value, (int, float)):
                self._instruments[instrument_name].record(float(value), attrs)
        for key, instrument_name in (
            ("retrieval_top_score", "retrieval_score"),
            ("retrieval_coverage", "retrieval_score"),
        ):
            value = payload.get(key)
            if isinstance(value, (int, float)):
                self._instruments[instrument_name].record(float(value))
        latency = payload.get("latency_ms")
        if isinstance(latency, (int, float)):
            self._instruments["answer_duration"].record(float(latency), attrs)
        if status == "answered" and int(payload.get("citation_count") or 0) == 0:
            self._instruments["citation_failures"].add(1, attrs)
        if payload.get("grounding_violation"):
            self._instruments["grounding_violations"].add(1, attrs)

    def record_citation_failure(self, reason: str | None = None) -> None:
        self._instruments["citation_failures"].add(1, {"reason_code": reason or "unknown"})

    def record_grounding_violation(self, reason: str | None = None) -> None:
        self._instruments["grounding_violations"].add(1, {"reason_code": reason or "unknown"})

    def record_suggestion_job(self, status: str) -> None:
        self._instruments["suggestion_jobs"].add(1, {"status": status})

    def record_telemetry_drop(self, signal: str, reason: str) -> None:
        self._instruments["telemetry_dropped"].add(1, {"signal": signal, "reason": reason})
        self._instruments["telemetry_gap"].add(1, {"signal": signal, "reason": reason})

    def metrics_snapshot(self) -> dict[str, Any]:
        data = self.metric_reader.get_metrics_data()
        result: dict[str, Any] = {}
        if data is None:
            return result
        for resource_metrics in data.resource_metrics:
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    points = []
                    for point in metric.data.data_points:
                        value = getattr(point, "value", None)
                        if value is None and hasattr(point, "count"):
                            value = {
                                "count": point.count,
                                "sum": getattr(point, "sum", None),
                                "min": getattr(point, "min", None),
                                "max": getattr(point, "max", None),
                            }
                        points.append(
                            {
                                "attributes": {
                                    str(key): val for key, val in (point.attributes or {}).items()
                                },
                                "value": value,
                            }
                        )
                    result[metric.name] = {
                        "unit": metric.unit,
                        "description": metric.description,
                        "data_points": points,
                    }
        return result

    def telemetry_health_snapshot(self) -> dict[str, Any]:
        return {
            "config": {
                "enabled": self.config.enabled,
                "service_name": self.config.service_name,
                "environment": self.config.environment,
                "traces_exporter": self.config.traces_exporter,
                "metrics_exporter": self.config.metrics_exporter,
                "logs_exporter": self.config.logs_exporter,
                "success_sample_ratio": self.config.success_sample_ratio,
                "max_queue_size": self.config.max_queue_size,
            },
            "queue_depth": self.span_processor._queue.qsize(),
            "stats": self.stats.snapshot(),
            "gaps": self.gap_tracker.snapshot(),
        }

    def flush(self, timeout_millis: int = 30000) -> bool:
        flushed = self.span_processor.force_flush(timeout_millis)
        try:
            self.logger_provider.force_flush(timeout_millis)
        except Exception:
            self.stats.increment("logs_dropped")
        return bool(flushed)

    def shutdown(self) -> None:
        try:
            self.span_processor.shutdown()
        finally:
            try:
                self.meter_provider.shutdown()
            except Exception:
                pass
            try:
                self.logger_provider.shutdown()
            except Exception:
                pass


def install_http_middleware(app: Any, runtime: TelemetryRuntime) -> None:
    """Install redaction-safe OTel HTTP server spans and request metrics."""

    @app.middleware("http")
    async def telemetry_http_middleware(request: Any, call_next: Callable[..., Any]) -> Any:
        attributes: dict[str, Any] = {
            "http.request.method": request.method,
            "url.path": request.url.path,
        }
        started = time.perf_counter()
        status_code = 500
        try:
            with runtime.tracer.start_as_current_span(
                "HTTP request", kind=SpanKind.SERVER, attributes=sanitize_attributes(attributes)
            ) as span:
                try:
                    response = await call_next(request)
                    status_code = int(response.status_code)
                except Exception as exc:
                    span.set_status(Status(StatusCode.ERROR, exc.__class__.__name__))
                    raise
                route = request.scope.get("route")
                route_path = getattr(route, "path", None) or request.url.path
                span.set_attribute("http.route", str(route_path))
                span.set_attribute("http.response.status_code", status_code)
                request_id = getattr(request.state, "request_id", None)
                if request_id:
                    span.set_attribute("correlation.id", str(request_id))
                if status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000.0
            route = request.scope.get("route")
            route_path = getattr(route, "path", None) or request.url.path
            runtime.record_http_request(
                method=request.method,
                route=str(route_path),
                status_code=status_code,
                duration_ms=duration_ms,
            )


_runtime: TelemetryRuntime | None = None
_runtime_lock = threading.Lock()


def configure_telemetry(
    settings: Settings | TelemetryConfig | None = None,
    *,
    engine: Any = None,
    span_exporter: SpanExporter | None = None,
    metric_reader: Any = None,
    log_exporter: Any = None,
) -> TelemetryRuntime:
    global _runtime
    if isinstance(settings, TelemetryConfig):
        config = settings
    elif settings is not None:
        config = TelemetryConfig.from_settings(settings)
    else:
        config = TelemetryConfig()
    runtime = TelemetryRuntime(
        config,
        span_exporter=span_exporter,
        metric_reader=metric_reader,
        log_exporter=log_exporter,
    )
    if engine is not None:
        runtime.instrument_engine(engine)
    runtime.instrument_clients()
    with _runtime_lock:
        previous = _runtime
        _runtime = runtime
    if previous is not None and previous is not runtime:
        try:
            previous.shutdown()
        except Exception:
            pass
    return runtime


def get_telemetry_runtime() -> TelemetryRuntime:
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = TelemetryRuntime(TelemetryConfig(enabled=False))
        return _runtime


def reset_telemetry_runtime() -> None:
    global _runtime
    with _runtime_lock:
        previous = _runtime
        _runtime = None
    if previous is not None:
        try:
            previous.shutdown()
        except Exception:
            pass


__all__ = [
    "NoopSpanExporter",
    "SanitizingSpanProcessor",
    "SignalGapState",
    "TelemetryConfig",
    "TelemetryGapTracker",
    "TelemetryRuntime",
    "TelemetryStats",
    "configure_telemetry",
    "get_telemetry_runtime",
    "install_http_middleware",
    "redact_log_fields",
    "reset_telemetry_runtime",
    "sanitize_attributes",
]
