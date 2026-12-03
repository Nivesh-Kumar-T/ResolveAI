"""Synthetic fixtures for input normalization, validation and transport edge cases."""

import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

from app.main import create_app
from app.telemetry_adapters import MAX_PAYLOAD, BatchLimit, decode
from app.telemetry_store import DatabaseUnavailable, retry_database, row_for
from app.telemetry_types import Receipt
from services.telemetry_upload import chunks


@pytest.fixture
def synthetic_log() -> dict:
    return {
        "timestamp": "2026-01-02T04:00:00+04:00", "service": "gateway", "level": "warning",
        "message": 'login {"password":"fixture-secret"} admin@example.test Bearer fixture-credential',
        "trace_id": "A" * 32, "span_id": "B" * 16, "correlation_id": "fixture-request",
        "attributes": {"nested": {"api_key": "fixture-key", "phase": "fault", "user": "admin@example.test"}},
    }


def test_jsonl_validation_canonicalization_and_redaction(synthetic_log) -> None:
    raw = json.dumps(synthetic_log).encode()
    decoded = decode("logs-jsonl", raw + b"\ninvalid\n")
    assert decoded.errors == [(2, "invalid_record")]
    log = decoded.records[0]
    assert log.timestamp == datetime(2026, 1, 2, tzinfo=UTC)
    assert log.severity == "WARN" and log.trace_id == "a" * 32
    assert "fixture-secret" not in log.message and "fixture-credential" not in log.message
    assert log.attributes["nested"] == {"api_key": "[REDACTED]", "user": "[REDACTED]"}
    same = decode("logs-jsonl", json.dumps({**synthetic_log, "timestamp": "2026-01-02T00:00:00Z"}).encode())
    assert row_for(log)["id"] == row_for(same.records[0])["id"]


def test_rejects_naive_time_and_oversized_batch(synthetic_log) -> None:
    naive = {**synthetic_log, "timestamp": "2026-01-02T04:00:00"}
    assert decode("logs-jsonl", json.dumps(naive).encode()).errors == [(1, "invalid_record")]
    with pytest.raises(BatchLimit):
        decode("logs-jsonl", (json.dumps(synthetic_log).encode() + b"\n") * 501)


def test_prometheus_matrix_rejects_nonfinite_and_uses_sample_identity() -> None:
    payload = {"status": "success", "data": {"resultType": "matrix", "result": [{
        "metric": {"__name__": "fixture_counter", "service": "order", "token": "fixture-secret"},
        "values": [[1767312000, "2"], [1767312000, "9"], [1767312001, "+Inf"], ["1e99999", "4"]],
    }]}}
    decoded = decode("prometheus-json", json.dumps(payload).encode())
    assert decoded.errors == [(3, "invalid_record"), (4, "invalid_record")]
    assert decoded.records[0].attributes["token"] == "[REDACTED]"
    assert row_for(decoded.records[0])["id"] == row_for(decoded.records[1])["id"]


def test_binary_otlp_log_has_hex_identifiers() -> None:
    fixture = ExportLogsServiceRequest()
    resource = fixture.resource_logs.add()
    field = resource.resource.attributes.add(key="service.name")
    field.value.string_value = "order"
    log = resource.scope_logs.add().log_records.add(
        time_unix_nano=1767312000000000000, trace_id=bytes.fromhex("a" * 32), span_id=bytes.fromhex("b" * 16),
        severity_number=17,
    )
    log.body.string_value = "fixture failure"
    result = decode("otlp-logs", fixture.SerializeToString(), binary=True)
    assert not result.errors
    assert result.records[0].trace_id == "a" * 32
    assert result.records[0].severity == "ERROR"


def test_otlp_histogram_preserves_cumulative_buckets() -> None:
    payload = {"resourceMetrics": [{"resource": {"attributes": [
        {"key": "service.name", "value": {"stringValue": "payment"}},
    ]}, "scopeMetrics": [{"metrics": [{
        "name": "fixture_latency", "histogram": {"dataPoints": [{
            "timeUnixNano": "1767312000000000000", "count": "5", "sum": 4.5,
            "bucketCounts": ["2", "3"], "explicitBounds": [1.0],
            "attributes": [{"key": "correlation.id", "value": {"stringValue": "fixture-metric"}}],
        }]},
    }]}]}]}
    result = decode("otlp-metrics", json.dumps(payload).encode())
    assert not result.errors
    assert {row.correlation_id for row in result.records} == {"fixture-metric"}
    assert [(row.metric_name, row.metric_value) for row in result.records] == [
        ("fixture_latency.count", 5), ("fixture_latency.sum", 4.5),
        ("fixture_latency.bucket", 2), ("fixture_latency.bucket", 5),
    ]


def test_api_rejects_bad_auth_and_bounded_gzip(settings, synthetic_log, monkeypatch) -> None:
    token = "synthetic-test-bearer-credential"
    settings = settings.model_copy(update={"telemetry_api_token": SecretStr(token)})
    calls = []

    def store(engine, source, body, decoded, *, binary=False):
        calls.append(decoded)
        return Receipt(batch_id="fixture", inserted=len(decoded.records), duplicates=0, rejected=len(decoded.errors))

    monkeypatch.setattr("app.telemetry_api.ingest", store)
    path = "/api/v1/telemetry/ingest/logs-jsonl"
    headers = {"Authorization": f"Bearer {token}", "Content-Encoding": "gzip"}
    with TestClient(create_app(settings)) as client:
        assert client.post(path, content=b"fixture").status_code == 401
        assert client.post(path, headers=headers, content=gzip.compress(b"x" * (MAX_PAYLOAD + 1))).status_code == 413
        assert client.post(path, headers=headers, content=b"bad gzip").status_code == 400
        result = client.post(path, headers=headers, content=gzip.compress(json.dumps(synthetic_log).encode()))
    assert result.json()["inserted"] == 1 and len(calls) == 1


def test_retry_transient_database_error(monkeypatch) -> None:
    attempts = []
    monkeypatch.setattr("app.telemetry_store.sleep", lambda delay: None)

    def operation():
        attempts.append(1)
        raise OperationalError(None, None, ConnectionError("synthetic disconnect"))

    with pytest.raises(DatabaseUnavailable):
        retry_database(operation)
    assert len(attempts) == 3


def test_import_binary_chunks_keep_exact_file_bytes(tmp_path: Path) -> None:
    path = tmp_path / "fixture.jsonl"
    data = (b'{"fixture":true}\n' * 72) + b'{"fixture":false}'
    path.write_bytes(data)
    actual = list(chunks(path))
    assert len(actual) == 3 and b"".join(actual) == data
