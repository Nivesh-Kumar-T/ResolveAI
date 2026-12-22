"""Causal, service-scoped feature extraction shared by training and inference."""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite

import numpy as np

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
US = 1_000_000
SCHEMA_VERSION = 1
FEATURES = (
    "request_count", "error_rate", "mean_latency_ms", "p95_latency_ms", "p99_latency_ms",
    "timeouts_per_second", "error_logs_per_second", "cpu_utilization", "memory_bytes",
    "db_connections_in_use", "db_connections_idle", "db_connection_errors",
)
METRIC_NAMES = {
    "process_cpu_usage": "cpu_utilization",
    "container_cpu_usage_ratio": "cpu_utilization",
    "process_resident_memory_bytes": "memory_bytes",
    "container_memory_working_set_bytes": "memory_bytes",
    "resolveai_db_connections_in_use": "db_connections_in_use",
    "resolveai_interval_db_connections_in_use": "db_connections_in_use",
    "resolveai_db_connections_idle": "db_connections_idle",
    "resolveai_interval_db_connections_idle": "db_connections_idle",
    "resolveai_interval_db_connection_errors": "db_connection_errors",
}


@dataclass(frozen=True)
class WindowSpec:
    width_seconds: float = 0.5
    stride_seconds: float = 0.25

    def __post_init__(self) -> None:
        if not 0.05 <= self.stride_seconds <= self.width_seconds <= 300:
            raise ValueError("Require 0.05 <= stride <= window <= 300 seconds")
        if self.width_us > 32 * self.stride_us:
            raise ValueError("Window may span at most 32 strides")

    @property
    def width_us(self) -> int:
        return round(self.width_seconds * US)

    @property
    def stride_us(self) -> int:
        return round(self.stride_seconds * US)


@dataclass(frozen=True)
class Event:
    timestamp_us: int
    service: str
    status: int
    latency_ms: float
    severity: str


@dataclass(frozen=True)
class Sample:
    timestamp_us: int
    service: str
    feature: str
    value: float


@dataclass(frozen=True)
class Window:
    service: str
    start_us: int
    end_us: int
    first_request_us: int
    last_request_us: int
    values: tuple[float | None, ...]


def time_us(value: str | datetime) -> int:
    instant = datetime.fromisoformat(value) if isinstance(value, str) else value
    if instant.utcoffset() is None:
        raise ValueError("Timestamp needs a timezone")
    delta = instant.astimezone(UTC) - EPOCH
    return (delta.days * 86_400 + delta.seconds) * US + delta.microseconds


def as_datetime(value: int) -> datetime:
    return EPOCH + timedelta(microseconds=value)


def group_for(service: str) -> str:
    if service in ("gateway", "order", "payment"):
        return "order-flow"
    return f"service:{service}"


def event_from_log(row: dict) -> Event | None:
    fields = {**row.get("attributes", {}), **row}
    if fields.get("event") != "http_request":
        return None
    status, duration = fields.get("status_code"), fields.get("duration_ms")
    if (type(status) is not int or not 100 <= status <= 599 or not isinstance(duration, (int, float)) or type(duration) not in (int, float)
            or not isfinite(duration) or duration < 0):
        return None
    return Event(time_us(row["timestamp"]), row.get("service_name") or row["service"],
                 status, duration, row.get("severity") or row.get("level", "UNKNOWN"))


def samples_from_rows(rows: list[dict]) -> list[Sample]:
    output = []
    for row in rows:
        if "metric_name" in row:
            values = [(METRIC_NAMES.get(row["metric_name"]), row["metric_value"])]
            stamp = time_us(row["timestamp"])
            service = row["service_name"]
        else:
            values = [(name, row.get(name)) for name in FEATURES[-5:]]
            stamp = row["end_ns"] // 1000
            service = row["service"]
        for name, value in values:
            if name and isinstance(value, (int, float)) and type(value) in (int, float) and isfinite(value) and value >= 0:
                output.append(Sample(stamp, service, name, float(value)))
    return output


def extract(
    events: list[Event], samples: list[Sample], spec: WindowSpec, *,
    after_us: int | None = None, until_us: int | None = None,
) -> list[Window]:
    by_service = defaultdict(list)
    gauges = defaultdict(list)
    for event in events:
        by_service[event.service].append(event)
    for sample in samples:
        gauges[(sample.service, sample.feature)].append(sample)
    metric_index = {}
    for key, readings in gauges.items():
        readings.sort(key=lambda reading: reading.timestamp_us)
        metric_index[key] = ([reading.timestamp_us for reading in readings], readings)

    result = []
    for service, requests in by_service.items():
        requests.sort(key=lambda event: event.timestamp_us)
        timestamps = [event.timestamp_us for event in requests]
        ends = {
            end
            for instant in timestamps
            for end in range((instant // spec.stride_us + 1) * spec.stride_us,
                             instant + spec.width_us + 1, spec.stride_us)
            if (after_us is None or end > after_us) and (until_us is None or end <= until_us)
        }
        for end in sorted(ends):
            start = end - spec.width_us
            current = requests[bisect_left(timestamps, start):bisect_left(timestamps, end)]
            duration = np.array([row.latency_ms for row in current])
            p95, p99 = np.percentile(duration, [95, 99]).tolist()
            metrics = []
            for name in FEATURES[-5:]:
                times, readings = metric_index.get((service, name), ([], []))
                position = bisect_left(times, end) - 1
                metrics.append(readings[position].value if position >= 0 and times[position] >= start else None)
            values = (
                float(len(current)), sum(row.status >= 400 for row in current) / len(current),
                float(duration.mean()), p95, p99,
                sum(row.status == 504 for row in current) / spec.width_seconds,
                sum(row.severity in ("ERROR", "FATAL") for row in current) / spec.width_seconds,
                *metrics,
            )
            result.append(Window(service, start, end, current[0].timestamp_us, current[-1].timestamp_us, values))
    return sorted(result, key=lambda row: (row.end_us, row.service))


def feature_schema(window: WindowSpec) -> dict:
    return {"version": SCHEMA_VERSION, "window": asdict(window), "features": list(FEATURES),
            "transformed": [*FEATURES, *(f"{name}_missing" for name in FEATURES)]}
