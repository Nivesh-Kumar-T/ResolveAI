"""Collect telemetry by request correlation and store it independently from labels."""

import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from prometheus_client.parser import text_string_to_metric_families

from services.contracts import ROLES

INFERENCE_FILES = ("requests", "logs", "traces", "metrics")
COUNTERS = {
    "resolveai_http_requests_total": "requests",
    "resolveai_http_errors_total": "errors",
    "resolveai_http_duration_seconds_sum": "latency_seconds_total",
    "resolveai_http_duration_seconds_count": "latency_samples",
    "resolveai_db_connection_errors_total": "db_connection_errors",
}
GAUGES = {
    "resolveai_service_healthy": "healthy",
    "resolveai_db_connections_in_use": "db_connections_in_use",
    "resolveai_db_connections_idle": "db_connections_idle",
}


def parse_metrics(exposition: str) -> dict[str, float]:
    values: Counter[str] = Counter()
    for family in text_string_to_metric_families(exposition):
        for sample in family.samples:
            name = COUNTERS.get(sample.name) or GAUGES.get(sample.name)
            if name:
                values[name] += sample.value
    if "healthy" not in values:
        raise ValueError("Metrics response is missing the service health gauge")
    return dict(values)


def metric_interval(before: dict[str, float], after: dict[str, float]) -> dict[str, float | None]:
    interval = {key: after.get(key, 0) - before.get(key, 0) for key in COUNTERS.values()}
    if any(value < -1e-9 for value in interval.values()):
        raise ValueError("A service metric counter reset during the scenario")
    requests = interval["requests"]
    samples = interval["latency_samples"]
    return {
        **interval,
        "error_rate": interval["errors"] / requests if requests else None,
        "mean_latency_seconds": interval["latency_seconds_total"] / samples if samples else None,
        **{key: after.get(key) for key in GAUGES.values()},
    }


def telemetry_offsets(directory: Path) -> dict[Path, int]:
    return {
        path: path.stat().st_size if path.exists() else 0
        for service in ROLES
        for signal in ("logs", "traces")
        for path in (directory / f"{service}.{signal}.jsonl",)
    }


def collect_telemetry(offsets: dict[Path, int], correlation_ids: set[str]) -> dict[str, list[dict]]:
    signals: dict[str, list[dict]] = {"logs": [], "traces": []}
    for path, offset in offsets.items():
        if not path.exists():
            continue
        _, signal, _ = path.name.split(".")
        with path.open("rb") as stream:
            stream.seek(offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break  # A separate request can still be writing its final record.
                row = json.loads(line)
                correlation = row.get("correlation_id") or row.get("attributes", {}).get("correlation_id")
                if correlation in correlation_ids:
                    signals[signal].append(row)
    return signals


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")


def write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.write_text(json.dumps(manifest, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def publish(
    inference_root: Path, label_root: Path, dataset_id: str, signals: dict[str, list[dict]],
    episodes: list[dict], config: dict, created_at_ns: int,
) -> None:
    """Publish the inference manifest only after the paired training labels exist."""
    with TemporaryDirectory(prefix=".partial-", dir=inference_root) as inference_temp, TemporaryDirectory(
        prefix=".partial-", dir=label_root,
    ) as label_temp:
        inference = Path(inference_temp) / dataset_id
        labels = Path(label_temp) / dataset_id
        inference.mkdir()
        labels.mkdir()
        manifest = {"schema_version": 1, "dataset_id": dataset_id, "created_at_ns": created_at_ns}
        for name in INFERENCE_FILES:
            write_jsonl(inference / f"{name}.jsonl", signals[name])
        write_manifest(inference / "manifest.json", {
            **manifest,
            "files": {f"{name}.jsonl": len(signals[name]) for name in INFERENCE_FILES},
            "timestamp_unit": "nanoseconds since Unix epoch unless field specifies otherwise",
        })
        write_jsonl(labels / "episodes.jsonl", episodes)
        write_manifest(labels / "manifest.json", {
            **manifest, "episode_count": len(episodes), "episodes_file": "episodes.jsonl", **config,
        })
        labels.rename(label_root / dataset_id)
        inference.rename(inference_root / dataset_id)
