"""OpenTelemetry traces and metrics with bounded-cardinality request labels."""

import json
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import perf_counter
from uuid import UUID, uuid4

from fastapi import Request, Response
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import SpanKind, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import CollectorRegistry, generate_latest
from starlette.middleware.base import RequestResponseEndpoint

TRACE_CONTEXT = TraceContextTextMapPropagator()
HTTP_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 2, 3)


class JsonLines:
    def __init__(self, path: Path | None):
        self.path = path
        self.lock = Lock()

    def write(self, record: dict) -> str:
        line = json.dumps(record, separators=(",", ":"))
        if self.path is not None:
            with self.lock, self.path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        return line


class JsonSpanExporter(SpanExporter):
    def __init__(self, sink: JsonLines):
        self.sink = sink

    def export(self, spans) -> SpanExportResult:
        for span in spans:
            self._write(span)
        return SpanExportResult.SUCCESS

    def _write(self, span: ReadableSpan) -> None:
        context = span.get_span_context()
        self.sink.write({
            "service": span.resource.attributes["service.name"],
            "trace_id": f"{context.trace_id:032x}",
            "span_id": f"{context.span_id:016x}",
            "parent_span_id": f"{span.parent.span_id:016x}" if span.parent else None,
            "kind": span.kind.name,
            "name": span.name,
            "start_ns": span.start_time,
            "end_ns": span.end_time,
            "status": span.status.status_code.name,
            "attributes": dict(span.attributes or {}),
        })


class Telemetry:
    def __init__(self, service: str, directory: Path | None):
        self.service = service
        resource = Resource.create({"service.name": service, "deployment.environment.name": "local-testbed"})
        self.registry = CollectorRegistry()
        self.meter_provider = MeterProvider(
            resource=resource,
            metric_readers=[PrometheusMetricReader(registry=self.registry, scope_info_enabled=False)],
            views=[View(
                instrument_name="resolveai_http_duration",
                aggregation=ExplicitBucketHistogramAggregation(HTTP_BUCKETS),
            )],
            shutdown_on_exit=False,
        )
        meter = self.meter_provider.get_meter("resolveai.testbed")
        self.requests = meter.create_counter("resolveai_http_requests")
        self.errors = meter.create_counter("resolveai_http_errors")
        self.latency = meter.create_histogram("resolveai_http_duration", unit="s")
        self.health = meter.create_gauge("resolveai_service_healthy")
        self.pool_used = meter.create_gauge("resolveai_db_connections_in_use")
        self.pool_idle = meter.create_gauge("resolveai_db_connections_idle")
        self.db_errors = meter.create_counter("resolveai_db_connection_errors")
        self.tracer_provider = TracerProvider(resource=resource, shutdown_on_exit=False)
        self.logs = JsonLines(directory / f"{service}.logs.jsonl" if directory else None)
        if directory is not None:
            exporter = JsonSpanExporter(JsonLines(directory / f"{service}.traces.jsonl"))
            self.tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
        self.tracer = self.tracer_provider.get_tracer("resolveai.testbed")

    async def observe(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path in ("/health", "/metrics") or request.url.path.startswith("/local/"):
            return await call_next(request)
        try:
            correlation_id = str(UUID(request.headers.get("x-correlation-id", "")))
        except ValueError:
            correlation_id = str(uuid4())
        request.state.correlation_id = correlation_id
        started = perf_counter()
        code = 500
        with self.tracer.start_as_current_span(
            request.method, kind=SpanKind.SERVER, context=TRACE_CONTEXT.extract(request.headers),
            attributes={"correlation_id": correlation_id}, record_exception=False, set_status_on_exception=False,
        ) as span:
            try:
                response = await call_next(request)
                code = response.status_code
                response.headers["x-correlation-id"] = correlation_id
                return response
            finally:
                route = getattr(request.scope.get("route"), "path", "unmatched")
                elapsed = perf_counter() - started
                span.update_name(f"{request.method} {route}")
                span.set_attributes({"http.route": route, "http.response.status_code": code})
                if code >= 500:
                    span.set_status(StatusCode.ERROR)
                labels = {"method": request.method, "route": route}
                self.requests.add(1, labels)
                if code >= 400:
                    self.errors.add(1, labels)
                self.latency.record(elapsed, labels)
                context = span.get_span_context()
                print(self.logs.write({
                    "timestamp": datetime.now(UTC).isoformat(),
                    "service": self.service,
                    "event": "http_request",
                    "level": "ERROR" if code >= 500 else "INFO",
                    "correlation_id": correlation_id,
                    "trace_id": f"{context.trace_id:032x}",
                    "span_id": f"{context.span_id:016x}",
                    "method": request.method,
                    "route": route,
                    "status_code": code,
                    "duration_ms": round(elapsed * 1000, 3),
                }), flush=True)

    def render_metrics(self) -> bytes:
        return generate_latest(self.registry)

    def close(self) -> None:
        self.tracer_provider.shutdown()
        self.meter_provider.shutdown()
