import json
from uuid import uuid4

import httpx2
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.dataset import metric_interval, parse_metrics, publish
from services.faults import Capacity, FaultRequest, FaultState
from services.testbed import create_service


def test_fault_is_exclusive_and_expires() -> None:
    clock = [0.0]
    faults = FaultState(lambda: clock[0])
    metadata = faults.set(FaultRequest(mode="outage", seconds=2))
    assert metadata["expires_ns"] - metadata["started_ns"] == 2_000_000_000
    assert faults.active() == "outage"
    with pytest.raises(HTTPException) as rejected:
        faults.set(FaultRequest(mode="latency", seconds=2))
    assert rejected.value.status_code == 409
    clock[0] = 2
    assert faults.active() is None
    faults.set(FaultRequest(mode="latency", seconds=2))
    faults.clear()
    assert faults.active() is None


def test_capacity_is_bounded_and_reusable() -> None:
    capacity = Capacity(1)
    capacity.enter()
    with pytest.raises(HTTPException) as rejected:
        capacity.enter()
    assert rejected.value.status_code == 503
    capacity.leave()
    capacity.enter()
    assert capacity.active == 1


def test_fault_controls_require_local_mode() -> None:
    with TestClient(create_service("gateway")) as client:
        assert client.post("/local/fault", json={"mode": "outage", "seconds": 2}).status_code == 404
    with TestClient(create_service("gateway", local_mode=True)) as client:
        assert client.post("/local/fault", json={"mode": "outage", "seconds": 16}).status_code == 422
        assert client.post("/local/fault", json={"mode": "database", "seconds": 2}).status_code == 422
        assert client.post("/local/fault", json={"mode": "outage", "seconds": 2}).status_code == 200
        assert client.get("/health").status_code == 503
        assert client.delete("/local/fault").status_code == 200
        assert client.get("/health").status_code == 200


def test_gateway_propagates_context_and_measures_invalid_responses(tmp_path) -> None:
    correlation_id = str(uuid4())
    trace_id = "a" * 32

    def invalid_order(request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "order"
        assert request.headers["x-correlation-id"] == correlation_id
        assert request.headers["traceparent"].split("-")[1] == trace_id
        return httpx2.Response(201, json={"accepted": True})

    app = create_service("gateway", directory=tmp_path, transport=httpx2.MockTransport(invalid_order))
    with TestClient(app) as client:
        response = client.post("/orders", json={"id": str(uuid4()), "item": "book"}, headers={
            "x-correlation-id": correlation_id, "traceparent": f"00-{trace_id}-{'b' * 16}-01",
        })
        assert response.status_code == 502
        assert response.headers["x-correlation-id"] == correlation_id
        current = parse_metrics(client.get("/metrics").text)
    assert current["requests"] == current["errors"] == current["latency_samples"] == 1
    assert current["latency_seconds_total"] > 0
    log = json.loads((tmp_path / "gateway.logs.jsonl").read_text())
    assert log["trace_id"] == trace_id and log["status_code"] == 502
    spans = [json.loads(row) for row in (tmp_path / "gateway.traces.jsonl").read_text().splitlines()]
    client_span, server_span = spans
    assert client_span["parent_span_id"] == server_span["span_id"]
    assert server_span["parent_span_id"] == "b" * 16
    assert server_span["status"] == "ERROR"


def test_metric_intervals_distinguish_zero_requests_and_resets() -> None:
    assert metric_interval({"requests": 4}, {"requests": 4})["error_rate"] is None
    result = metric_interval({"requests": 1}, {"requests": 3, "errors": 1, "latency_samples": 2,
                                               "latency_seconds_total": 0.5, "healthy": 1})
    assert result["error_rate"] == 0.5
    assert result["mean_latency_seconds"] == 0.25
    with pytest.raises(ValueError, match="counter reset"):
        metric_interval({"requests": 2}, {"requests": 1})


def test_publish_separates_labels_from_inference(tmp_path) -> None:
    inference, labels = tmp_path / "inference", tmp_path / "ground-truth"
    inference.mkdir()
    labels.mkdir()
    signals = {"logs": [], "traces": [], "metrics": [], "requests": [{"run_id": "run-1"}]}
    publish(inference, labels, "dataset-1", signals, [{"run_id": "run-1", "scenario": "timeout", "seed": 42}],
            {"seeds": [42]}, 1)
    manifest = json.loads((inference / "dataset-1/manifest.json").read_text())
    assert manifest["files"]["requests.jsonl"] == 1
    assert "seeds" not in manifest and "scenario" not in manifest
    assert "timeout" not in (inference / "dataset-1/requests.jsonl").read_text()
    episode = json.loads((labels / "dataset-1/episodes.jsonl").read_text())
    assert episode["run_id"] == "run-1" and episode["scenario"] == "timeout"
