"""Decode JSONL, Prometheus query results and OTLP/HTTP export requests."""

import base64
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from google.protobuf.json_format import MessageToDict
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from app.telemetry_types import EPOCH, Log, Metric, Signal, Source, Trace, from_ns, redact, scrub, utc

MAX_PAYLOAD = 1024 * 1024
MAX_LINE = 64 * 1024
MAX_RECORDS = 500
OTLP_REQUESTS = {
    "otlp-logs": ("Logs", "logRecords", ExportLogsServiceRequest),
    "otlp-metrics": ("Metrics", "metrics", ExportMetricsServiceRequest),
    "otlp-traces": ("Spans", "spans", ExportTraceServiceRequest),
}
INTERVAL_METRICS = {
    "requests", "errors", "latency_seconds_total", "latency_samples", "db_connection_errors",
    "error_rate", "mean_latency_seconds", "healthy", "db_connections_in_use", "db_connections_idle",
}


class BatchLimit(ValueError):
    pass


@dataclass
class Decoded:
    records: list[Signal] = field(default_factory=list)
    errors: list[tuple[int, str]] = field(default_factory=list)
    invalid_envelope: bool = False

    def reject(self, number: int, code: str) -> None:
        self.errors.append((number, code))


def object_value(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("An object is required")
    return value


def array_value(value) -> list:
    if not isinstance(value, list):
        raise ValueError("An array is required")
    return value


def text_value(value) -> str:
    if not isinstance(value, str):
        raise ValueError("Text is required")
    return value


def identifier(value, binary: bool = False) -> str | None:
    if value in (None, ""):
        return None
    text = text_value(value)
    decoded = base64.b64decode(text, validate=True).hex() if binary else text.lower()
    return decoded if decoded.strip("0") else None


def attributes_of(value: dict) -> dict:
    attributes = object_value(value.get("attributes", {})).copy()
    for key in ("run_id", "route", "method", "status_code", "duration_ms", "event"):
        if key in value:
            attributes[key] = value[key]
    return attributes


def base_fields(source: Source, service, timestamp, attributes: dict, correlation=None) -> dict:
    if isinstance(service, str) and redact(service) != service:
        raise ValueError("Invalid service name")
    correlation = correlation or attributes.get("correlation_id") or attributes.get("correlation.id")
    if isinstance(correlation, str) and redact(correlation) != correlation:
        correlation = None
    return {
        "source": source, "service_name": service, "timestamp": timestamp,
        "correlation_id": correlation, "attributes": scrub(attributes),
    }


def severity(value, number=0) -> str:
    number = int(number)
    if 1 <= number <= 24:
        return ("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")[(number - 1) // 4]
    label = str(value or "").upper()
    return {
        "WARNING": "WARN", "CRITICAL": "FATAL", "NOTICE": "INFO",
        **{level: level for level in ("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")},
    }.get(label, "UNKNOWN")


def jsonl_record(source: Source, row: dict) -> Iterator[Signal]:
    service = row.get("service_name") or row.get("service")
    attributes = attributes_of(row)
    if source == "logs-jsonl":
        message = text_value(row.get("message", row.get("event")))
        yield Log(
            **base_fields(source, service, utc(row["timestamp"]), attributes, row.get("correlation_id")),
            severity=severity(row.get("severity", row.get("level"))), message=redact(message),
            trace_id=identifier(row.get("trace_id")), span_id=identifier(row.get("span_id")),
        )
    elif source == "traces-jsonl":
        yield Trace(
            **base_fields(source, service, from_ns(row["start_ns"]), attributes, row.get("correlation_id")),
            trace_id=identifier(row["trace_id"]), span_id=identifier(row["span_id"]),
            parent_span_id=identifier(row.get("parent_span_id")),
            name=redact(text_value(row["name"])), span_kind=row.get("kind", "UNSPECIFIED"),
            end_timestamp=from_ns(row["end_ns"]), status=row.get("status", "UNSET"),
        )
    else:
        start, end = from_ns(row["start_ns"]), from_ns(row["end_ns"])
        if start >= end:
            raise ValueError("Metric interval must have a positive length")
        attributes["window_start"] = start.isoformat()
        fields = base_fields(source, service, end, attributes)
        metric_names = sorted(key for key in INTERVAL_METRICS if row.get(key) is not None)
        for key in metric_names:
            if type(row[key]) not in (int, float):
                raise ValueError("Expected a numeric interval metric")
            yield Metric(**fields, metric_name=f"resolveai_interval_{key}", metric_value=row[key])


def prometheus_items(payload: dict) -> Iterator[tuple[dict, object]]:
    data = object_value(payload["data"])
    if payload.get("status") != "success" or data["resultType"] not in ("vector", "matrix"):
        raise ValueError("Expected a Prometheus vector or matrix")
    for series in array_value(data["result"]):
        series = object_value(series)
        labels = object_value(series["metric"])
        samples = series.get("values") if data["resultType"] == "matrix" else [series.get("value")]
        for sample in array_value(samples):
            yield labels, sample


def prometheus_record(labels: dict, sample) -> Metric:
    timestamp, value = array_value(sample)
    instant = Decimal(str(timestamp))
    if not instant.is_finite() or not 0 <= instant <= 18_446_744_073:
        raise ValueError("Invalid sample time")
    return Metric(
        **base_fields("prometheus-json", labels.get("service") or labels.get("job"),
                      EPOCH + timedelta(microseconds=int(instant * 1_000_000)),
                      {key: entry for key, entry in labels.items() if key != "__name__"}),
        metric_name=labels.get("__name__"), metric_value=value,
    )


def otlp_value(value, depth: int = 0):
    if depth >= 6:
        return "[TRUNCATED]"
    value = object_value(value)
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in value:
            return value[key]
    if "bytesValue" in value:
        return "[BYTES OMITTED]"
    if "arrayValue" in value:
        return [otlp_value(entry, depth + 1) for entry in array_value(value["arrayValue"]["values"])[:32]]
    if "kvlistValue" in value:
        return otlp_attributes(value["kvlistValue"]["values"], depth + 1)
    return None


def otlp_attributes(entries, depth: int = 0) -> dict:
    return {
        text_value(entry["key"]): otlp_value(entry["value"], depth)
        for entry in array_value(entries)[:64]
    }


def otlp_items(source: Source, payload: dict) -> Iterator[tuple[dict, object]]:
    suffix, item_key, _ = OTLP_REQUESTS[source]
    for resource in array_value(payload.get("resource" + suffix, [])):
        resource = object_value(resource)
        common = otlp_attributes(resource.get("resource", {}).get("attributes", []))
        for scope in array_value(resource.get("scope" + suffix, [])):
            for row in array_value(object_value(scope).get(item_key, [])):
                yield common, row


def otlp_metric(service, resource: dict, row: dict) -> Iterator[Signal]:
    name = text_value(row["name"])
    for kind in ("gauge", "sum", "histogram", "exponentialHistogram", "summary"):
        if kind not in row:
            continue
        for point in array_value(row[kind]["dataPoints"]):
            if int(point.get("flags", 0)) & 1:
                continue
            timestamp = from_ns(point["timeUnixNano"])
            attributes = {**resource, **otlp_attributes(point.get("attributes", []))}
            common = base_fields("otlp-metrics", service, timestamp, attributes)
            if kind in ("gauge", "sum"):
                yield Metric(**common, metric_name=name, metric_value=point.get("asDouble", point.get("asInt")))
            else:
                for key in ("count", "sum"):
                    if key in point or key == "count":
                        yield Metric(**common, metric_name=f"{name}.{key}", metric_value=point.get(key, 0))
                if kind == "histogram":
                    bounds = array_value(point.get("explicitBounds", []))
                    counts = array_value(point.get("bucketCounts", []))
                    if len(counts) != len(bounds) + 1:
                        raise ValueError("Histogram bucket shape is invalid")
                    running = 0
                    for bound, count in zip([*bounds, "+Inf"], counts, strict=True):
                        running += int(count)
                        yield Metric(**{**common, "attributes": {**common["attributes"], "le": str(bound)}},
                                     metric_name=f"{name}.bucket", metric_value=running)
        return
    raise ValueError("Unsupported OTLP metric")


def otlp_record(source: Source, resource: dict, row: dict, binary: bool) -> Iterator[Signal]:
    service = resource.get("service.name")
    if source == "otlp-metrics":
        yield from otlp_metric(service, resource, row)
        return
    attrs = {**resource, **otlp_attributes(row.get("attributes", []))}
    if source == "otlp-logs":
        body = otlp_value(row.get("body", {}))
        message = body if isinstance(body, str) else json.dumps(scrub(body), ensure_ascii=True)
        timestamp = row.get("timeUnixNano")
        if not timestamp or int(timestamp) == 0:
            timestamp = row["observedTimeUnixNano"]
        yield Log(
            **base_fields(source, service, from_ns(timestamp), attrs),
            severity=severity(row.get("severityText"), row.get("severityNumber", 0)), message=redact(message),
            trace_id=identifier(row.get("traceId"), binary), span_id=identifier(row.get("spanId"), binary),
        )
    else:
        kinds = ("UNSPECIFIED", "INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER")
        statuses = ("UNSET", "OK", "ERROR")
        kind = int(row.get("kind", 0))
        status = int(row.get("status", {}).get("code", 0))
        if not 0 <= kind < len(kinds) or not 0 <= status < len(statuses):
            raise ValueError("Unknown span kind or status")
        yield Trace(
            **base_fields(source, service, from_ns(row["startTimeUnixNano"]), attrs),
            trace_id=identifier(row["traceId"], binary), span_id=identifier(row["spanId"], binary),
            parent_span_id=identifier(row.get("parentSpanId"), binary), name=redact(text_value(row["name"])),
            span_kind=kinds[kind], end_timestamp=from_ns(row["endTimeUnixNano"]), status=statuses[status],
        )


VALIDATION_ERRORS = (KeyError, TypeError, ValueError, AttributeError, ArithmeticError, RecursionError, DecodeError)


def decode(source: Source, body: bytes, *, binary: bool = False) -> Decoded:
    if len(body) > MAX_PAYLOAD:
        raise BatchLimit("Payload exceeds the byte limit")
    result = Decoded()
    try:
        if source.endswith("jsonl"):
            items = ((None, line) for line in body.split(b"\n") if line.strip())
        elif source == "prometheus-json":
            items = prometheus_items(object_value(json.loads(body)))
        else:
            if binary:
                request = OTLP_REQUESTS[source][2]()
                request.ParseFromString(body)
                payload = MessageToDict(request, use_integers_for_enums=True)
            else:
                payload = object_value(json.loads(body))
            items = otlp_items(source, payload)
        for index, (context, row) in enumerate(items, start=1):
            if index > MAX_RECORDS:
                raise BatchLimit("Batch exceeds the record limit")
            try:
                if source.endswith("jsonl"):
                    if len(row) > MAX_LINE:
                        result.reject(index, "record_too_large")
                        continue
                    candidates = jsonl_record(source, object_value(json.loads(row)))
                elif source == "prometheus-json":
                    candidates = iter((prometheus_record(context, row),))
                else:
                    candidates = otlp_record(source, context, object_value(row), binary)
                current = []
                for record in candidates:
                    current.append(record)
                    if len(result.records) + len(current) + len(result.errors) > MAX_RECORDS:
                        raise BatchLimit("Batch exceeds the normalized record limit")
                if current or source == "otlp-metrics":
                    result.records.extend(current)
                else:
                    result.reject(index, "invalid_record")
            except BatchLimit:
                raise
            except VALIDATION_ERRORS:
                result.reject(index, "invalid_record")
    except BatchLimit:
        raise
    except VALIDATION_ERRORS:
        return Decoded(errors=[(0, "invalid_envelope")], invalid_envelope=True)
    if not result.records and not result.errors and source.endswith("jsonl"):
        return Decoded(errors=[(0, "empty_payload")], invalid_envelope=True)
    if len(result.records) + len(result.errors) > MAX_RECORDS:
        raise BatchLimit("Batch exceeds the normalized record limit")
    return result
