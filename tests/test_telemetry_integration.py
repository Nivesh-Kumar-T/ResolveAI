"""Live testbed requests forwarded through the public ingestion contracts."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep
from uuid import uuid4

import httpx2
import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from services.telemetry_upload import make_client, upload_prometheus

pytestmark = [
    pytest.mark.telemetry,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_TELEMETRY") != "1", reason="Run inside the Compose testbed"),
]


def recorded(signal: str, correlation_id: str) -> list[dict]:
    for _ in range(25):
        rows = []
        for service in ("gateway", "order", "payment"):
            path = Path(f"/telemetry/{service}.{signal}.jsonl")
            if path.is_file():
                with path.open("rb") as stream:
                    for line in stream:
                        if not line.endswith(b"\n"):
                            break
                        row = json.loads(line)
                        if correlation_id in (row.get("correlation_id"), row.get("attributes", {}).get("correlation_id")):
                            rows.append(row)
        servers = {r["service"] for r in rows if signal == "logs" or r["kind"] == "SERVER"}
        if servers == {"gateway", "order", "payment"}:
            return rows
        sleep(0.2)
    pytest.fail("All three services must record the generated request")


def collector_payload(spans: list[dict], correlation_id: str) -> bytes:
    export = ExportTraceServiceRequest()
    for source in spans:
        resource = export.resource_spans.add()
        resource.resource.attributes.add(key="service.name").value.string_value = source["service"]
        target = resource.scope_spans.add().spans.add(
            name=source["name"], trace_id=bytes.fromhex(source["trace_id"]),
            span_id=bytes.fromhex(source["span_id"]),
            start_time_unix_nano=source["start_ns"], end_time_unix_nano=source["end_ns"],
            kind={"INTERNAL": 1, "SERVER": 2, "CLIENT": 3}[source["kind"]],
        )
        if source["parent_span_id"]:
            target.parent_span_id = bytes.fromhex(source["parent_span_id"])
        target.attributes.add(key="correlation_id").value.string_value = correlation_id
    return export.SerializeToString()


def test_real_request_is_ingested_and_queryable() -> None:
    correlation_id = str(uuid4())
    with httpx2.Client(timeout=5, trust_env=False) as client:
        result = client.post("http://gateway:8010/orders", headers={"x-correlation-id": correlation_id},
                             json={"id": str(uuid4()), "item": "cable"})
        assert result.status_code == 201
        assert result.headers["x-correlation-id"] == correlation_id

    logs, spans = recorded("logs", correlation_id), recorded("traces", correlation_id)
    assert len({span["trace_id"] for span in spans}) == 1
    payload = collector_payload(spans, correlation_id)
    with httpx2.Client(timeout=5, trust_env=False) as client:
        for _ in range(15):
            try:
                result = client.post("http://telemetry-collector:4318/v1/traces", content=payload,
                                     headers={"Content-Type": "application/x-protobuf"})
                result.raise_for_status()
                break
            except httpx2.TransportError:
                sleep(0.5)
        else:
            pytest.fail("The Collector did not accept the live trace")

    ns = "/api/v1/telemetry"
    raw = b"\n".join(json.dumps(row).encode() for row in logs)
    with make_client() as api:
        # A separately labelled malformed fixture accompanies the genuine service logs.
        fixture = json.dumps({"synthetic_fixture": "bad-log", "password": "fixture-secret"}).encode()
        accepted = api.post(f"{ns}/ingest/logs-jsonl", content=raw + b"\n" + fixture).raise_for_status().json()
        assert (accepted["inserted"], accepted["rejected"]) == (len(logs), 1)
        retry = api.post(f"{ns}/ingest/logs-jsonl", content=raw + b"\n" + fixture).raise_for_status().json()
        assert retry["replayed"] and retry["batch_id"] == accepted["batch_id"]
        second = api.post(f"{ns}/ingest/logs-jsonl", content=raw).raise_for_status().json()
        assert (second["inserted"], second["duplicates"]) == (0, len(logs))

        now = datetime.now(UTC)
        matching = api.get(f"{ns}/logs", params={
            "service_name": "gateway", "correlation_id": correlation_id, "severity": "INFO",
            "start": (now - timedelta(minutes=5)).isoformat(), "end": now.isoformat(),
        }).raise_for_status().json()["items"]
        assert len(matching) == 1 and matching[0]["trace_id"] == spans[0]["trace_id"]
        first = api.get(f"{ns}/logs", params={"correlation_id": correlation_id, "limit": 1}).raise_for_status().json()
        following = api.get(f"{ns}/logs", params={
            "correlation_id": correlation_id, "cursor": first["next_cursor"],
        }).raise_for_status().json()
        assert len(following["items"]) == len(logs) - 1
        assert first["items"][0]["id"] not in {item["id"] for item in following["items"]}

        for _ in range(30):
            traces = api.get(f"{ns}/traces", params={"correlation_id": correlation_id}).raise_for_status().json()["items"]
            if len(traces) == len(spans):
                break
            sleep(0.5)
        assert len(traces) == len(spans)
        assert {item["source"] for item in traces} == {"otlp-traces"}
        again = api.post(f"{ns}/ingest/traces-jsonl", content=b"\n".join(
            json.dumps(row).encode() for row in spans
        )).raise_for_status().json()
        assert again["inserted"] == 0 and again["duplicates"] == len(spans)

        errors = api.get(f"{ns}/errors").raise_for_status().json()["items"]
        error = next(row for row in errors if row["batch_id"] == accepted["batch_id"])
        assert error["code"] == "invalid_record" and "fixture-secret" not in json.dumps(error)
        stats = api.get(f"{ns}/stats").raise_for_status().json()["sources"]
        assert any(row["source"] == "logs-jsonl" and row["rejected"] >= 1 for row in stats)

        for _ in range(10):
            upload_prometheus()
            metrics = api.get(f"{ns}/metrics", params={
                "service_name": "gateway", "metric_name": "resolveai_http_requests_total",
            }).raise_for_status().json()["items"]
            if metrics:
                break
            sleep(1)
        assert metrics and metrics[0]["metric_value"] > 0
