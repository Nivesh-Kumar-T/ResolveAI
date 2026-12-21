"""Synthetic fixtures for topology edge cases."""
from datetime import UTC, datetime

from app.topology import Span, Weights, analyze

NOW = datetime.now(UTC)


def span(service, identity, parent=None, *, kind="SERVER", failed=False, target=None, error="", db=False):
    return Span(service, "trace", identity, parent, kind, NOW, 30, failed, target, db, error)


def test_cascading_failure_and_disconnected_service():
    rows = [span("gateway", "a", failed=True), span("gateway", "b", "a", kind="CLIENT", failed=True),
            span("order", "c", "b", failed=True), span("order", "d", "c", kind="CLIENT", failed=True,
                 target="payment", error="ReadTimeout"), span("payment", "e", "d", failed=True)]
    result = analyze(rows + rows, ["gateway", "order", "payment", "isolated"], {})
    assert len(result["edges"]) == 2
    assert all(e["request_count"] == 1 and e["propagated_errors"] == 1 for e in result["edges"])
    assert result["candidates"][0]["service"] == "payment"
    assert result["candidates"][0]["cause"] == "downstream_timeout"
    assert next(n for n in result["nodes"] if n["service"] == "isolated")["error_rate"] is None
    assert analyze(rows, ["gateway", "order", "payment"], {}, weights=Weights(topology=0))["candidates"]


def test_cycles_and_missing_telemetry():
    rows = [span("a", "1"), span("b", "2", "1"), span("a", "3", "2"),
            span("a", "4", "absent"), span("a", "5", kind="CLIENT", target="b")]
    result = analyze(rows, ["a", "b"], {})
    assert result["missing"] == {"missing_parent": 1, "unmatched_client": 1}
    assert any("Cycles" in text for text in result["limitations"])
    assert not result["candidates"]
    assert not analyze([], ["a"], {})["edges"]


def test_document_relevance_and_contradictory_observations():
    rows = [span("a", "1", failed=True, db=True), span("a", "2")]
    result = analyze(rows, ["a"], {"a": NOW}, {"a": [("chunk-1", "database recovery")]})
    candidate = result["candidates"][0]
    assert candidate["documentation"] == ["chunk-1"]
    assert candidate["components"]["temporal"] == 1
    assert candidate["contradictory_evidence"]
