"""Compatibility facade over the ITER-004 OpenTelemetry SDK runtime.

Step 7 exposed local hook names (`Span`, in-memory/console exporters and
`instrument_app`). They remain available for existing callers/tests while the
underlying implementation is the OpenTelemetry SDK with redaction and bounded
export from `rag.telemetry`.
"""

from __future__ import annotations

import json
import sys
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter as SdkMemory

from rag.telemetry import (
    TelemetryConfig,
    TelemetryRuntime,
    configure_telemetry,
    get_telemetry_runtime,
    sanitize_attributes,
)


@dataclass(frozen=True)
class Span:
    name: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    started_at: str
    ended_at: str
    duration_ms: float
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "attributes": dict(self.attributes),
            "status": self.status,
        }


class InMemorySpanExporter:
    def __init__(self, max_spans: int = 500) -> None:
        self._spans: deque[Span] = deque(maxlen=max_spans)

    def export(self, span: Span) -> None:
        self._spans.append(span)

    def get_finished_spans(self) -> list[Span]:
        return list(self._spans)

    def clear(self) -> None:
        self._spans.clear()


class ConsoleSpanExporter:
    def __init__(self, stream: Any | None = None) -> None:
        self._stream = stream or sys.stdout

    def export(self, span: Span) -> None:
        self._stream.write(json.dumps({"type": "span", **span.as_dict()}, sort_keys=True) + "\n")


def readable_to_legacy(span: ReadableSpan) -> Span:
    context = span.context
    parent = span.parent
    started_ms = (span.start_time or 0) / 1_000_000
    ended_ms = (span.end_time or 0) / 1_000_000
    return Span(
        name=span.name,
        trace_id=f"{context.trace_id:032x}" if context else "",
        span_id=f"{context.span_id:016x}" if context else "",
        parent_span_id=f"{parent.span_id:016x}" if parent else None,
        started_at=datetime.fromtimestamp(started_ms / 1000, tz=UTC).isoformat(),
        ended_at=datetime.fromtimestamp(ended_ms / 1000, tz=UTC).isoformat(),
        duration_ms=round(max(0.0, ended_ms - started_ms), 3),
        attributes=sanitize_attributes(span.attributes),
        status="error" if span.status.status_code.name == "ERROR" else "ok",
    )


class _LegacyExporterAdapter(SpanExporter):
    def __init__(self, legacy: InMemorySpanExporter | ConsoleSpanExporter) -> None:
        self._legacy = legacy

    def export(self, spans: Any) -> SpanExportResult:
        try:
            for span in spans:
                self._legacy.export(readable_to_legacy(span))
            return SpanExportResult.SUCCESS
        except Exception:
            return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        return None


_active_legacy: InMemorySpanExporter | ConsoleSpanExporter | None = None


def configure_instrumentation(
    exporter: InMemorySpanExporter | ConsoleSpanExporter | None = None,
    *,
    service_name: str = "rag-platform-api",
) -> TelemetryRuntime:
    global _active_legacy
    legacy = exporter or InMemorySpanExporter()
    _active_legacy = legacy
    return configure_telemetry(
        TelemetryConfig(service_name=service_name),
        span_exporter=_LegacyExporterAdapter(legacy),
    )


def get_recent_spans() -> list[Span]:
    if isinstance(_active_legacy, InMemorySpanExporter):
        return _active_legacy.get_finished_spans()
    if isinstance(_active_legacy, ConsoleSpanExporter):
        return []
    runtime = get_telemetry_runtime()
    exporter = runtime.span_exporter
    if isinstance(exporter, SdkMemory):
        return [readable_to_legacy(span) for span in exporter.get_finished_spans()]
    return []


def instrument_app(app: Any, *, tracer: Any | None = None) -> None:
    runtime = tracer if isinstance(tracer, TelemetryRuntime) else get_telemetry_runtime()
    runtime.instrument_http(app)


def child_span(name: str, *, attributes: dict[str, Any] | None = None) -> Any:
    return get_telemetry_runtime().start_span(name, attributes=attributes)


__all__ = [
    "ConsoleSpanExporter",
    "InMemorySpanExporter",
    "Span",
    "child_span",
    "configure_instrumentation",
    "get_recent_spans",
    "instrument_app",
    "readable_to_legacy",
]
