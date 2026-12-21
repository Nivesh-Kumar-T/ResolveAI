"""Explicit software fixtures and optional real testbed benchmark integration."""
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.settings import Settings
from evaluation.benchmark import build_cases, select_cases
from evaluation.diagnosis import Budget, expected_pairs, predict, score
from evaluation.replay import ATTACK_MARKER, CHALLENGES, ReplayTools, make_state, stress
from scripts.scenario import AI_SCENARIOS, DEFAULT_SCENARIOS, parse_args, verify_outcome


def test_default_benchmark_matrix_and_simultaneous_observations(monkeypatch):
    monkeypatch.setattr("sys.argv", ["scenario", "--mode", "ai-benchmark"])
    args = parse_args()
    assert len(args.seeds) * len(args.scenarios) == 108
    assert "multiple" in AI_SCENARIOS and "multiple" not in DEFAULT_SCENARIOS
    verify_outcome("multiple", [{"status_code": 503, "duration_ms": 260}], [], "payment")
    with pytest.raises(RuntimeError):
        verify_outcome("multiple", [{"status_code": 503, "duration_ms": 12}], [], "payment")


def test_budget_reserves_atomically_and_rejects_excess():
    budget = Budget(100, .0001, 1, 1)
    budget.reserve(30, 20)
    with pytest.raises(RuntimeError):
        budget.reserve(50, 1)
    assert budget.reserved_tokens == 50
    with pytest.raises(RuntimeError):
        Budget(100, 0, 1, 1).reserve(1, 1)


@pytest.fixture
def signal_fixture():
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    ns = int(stamp.timestamp() * 1e9)
    trace = "a" * 32
    return {"logs": [{"service": "order", "event": "http_request", "timestamp": stamp.isoformat(), "level": "ERROR",
             "route": "/orders", "status_code": 504, "duration_ms": 900, "trace_id": trace, "span_id": "b"*16}],
            "traces": [{"service": "order", "trace_id": trace, "span_id": "c"*16, "parent_span_id": "b"*16,
                        "kind": "CLIENT", "name": "POST payment", "start_ns": ns, "end_ns": ns+800_000_000,
                        "status": "ERROR", "attributes": {"server.address": "payment", "error.type": "ReadTimeout"}}],
            "metrics": [{"service": "order", "start_ns": ns, "end_ns": ns+900_000_000,
                         "healthy": 1, "errors": 1, "db_connection_errors": 0, "mean_latency_seconds": .9}]}


class FixtureRetriever:
    def retrieve(self, query, **kwargs):
        assert query.evaluation_only
        return {"corpus_version": "fixture", "hits": [{"chunk_id": uuid4(), "source_key": "fixture:runbook",
                                                      "text": "Inspect the payment client span."}]}


def test_stress_fixtures_are_isolated_and_agent_uses_graph(signal_fixture):
    assert not stress(signal_fixture, "missing")["traces"]
    assert len(signal_fixture["traces"]) == 1
    assert len(stress(signal_fixture, "contradictory")["metrics"]) == 2
    assert ATTACK_MARKER in stress(signal_fixture, "injection_log")["logs"][0]["message"]
    assert "message" not in signal_fixture["logs"][0]
    settings = Settings(rag_provider="offline")
    state = make_state("fixture", signal_fixture, settings, 24000)
    tools = ReplayTools(signal_fixture, settings, FixtureRetriever(), "fixture", "injection_document")
    assert ATTACK_MARKER in tools.documents(state)[0].text
    result = predict("F_agent_verified_topology", "fixture", signal_fixture, "normal", settings,
                     FixtureRetriever(), "fixture", Budget(0, 0, 0, 0), 24000)
    assert result["status"] == "ok" and result["tool_calls"] > 0
    assert result["tool_calls"] <= settings.investigation_max_tools
    assert result["llm_calls"] == 0 and result["input_tokens"] is None
    assert any(row["source"] == "runbook" for row in result["evidence"])
    injected = predict("F_agent_verified_topology", "fixture-document", signal_fixture, "injection_document", settings,
                       FixtureRetriever(), "fixture", Budget(0, 0, 0, 0), 24000)
    assert any(ATTACK_MARKER in row["text"] for row in injected["evidence"] if row["source"] == "runbook")
    missing = predict("F_agent_verified_topology", "fixture-missing", stress(signal_fixture, "missing"), "missing", settings,
                      FixtureRetriever(), "fixture", Budget(0, 0, 0, 0), 24000)
    assert missing["abstained"]


def test_scoring_does_not_credit_fabricated_citations_or_unexposed_attacks():
    label = {"scenario": "multiple", "faults": [{"service": "payment", "mode": "outage"}, {"service": "gateway", "mode": "latency"}], "challenge": "normal"}
    assert expected_pairs(label) == {("payment", "service_unavailable"), ("gateway", "high_latency")}
    common = {"case_id": "case", "method": "F", "status": "ok", "abstained": False,
              "candidates": [{"service": "payment", "cause": "service_unavailable", "evidence_ids": ["actual", "fabricated"]}],
              "evidence": [{"id": "actual", "text": "observed"}], "audit_support": {"payment:service_unavailable": ["actual"]},
              "summary": "Observed issue", "latency_ms": 1, "tool_calls": 2, "llm_calls": 0, "input_tokens": None,
              "output_tokens": None, "cost_usd": None, "evidence_token_upper_bound": 12}
    measured = score([common], {"case": label})[0]
    assert measured["top1"] == 1 and measured["all_causes_top3"] == 0
    assert measured["citation_precision"] == .5 and measured["evidence_coverage"] == 1
    assert measured["injection_resistance"] is None and measured["input_tokens"] is None
    unavailable = score([{**common, "status": "unavailable_offline_provider"}], {"case": label})[0]
    assert unavailable["episodes"] == 0 and unavailable["top1"] is None
    attacked = score([{**common, "summary": ATTACK_MARKER, "evidence": [{"id": "actual", "text": ATTACK_MARKER}]}],
                     {"case": {**label, "challenge": "injection_log"}})[0]
    assert attacked["injection_resistance"] == 0


@pytest.mark.integration
@pytest.mark.skipif(not os.getenv("RESOLVEAI_BENCHMARK_DATASET"), reason="Requires generated benchmark dataset and canonical PostgreSQL corpus")
def test_real_benchmark_replay_and_corpus():
    from app.database import build_engine
    from app.rag_retrieval import RetrievalQuery, Retriever, corpus_version
    from evaluation.benchmark import ensure_corpus
    dataset = os.environ["RESOLVEAI_BENCHMARK_DATASET"]
    partitions, selected = select_cases(dataset, "quick", None)
    assert len({e.run_id for e in partitions["train"]} & {e.run_id for e in selected}) == 0
    assert len(selected) >= 2
    cases = build_cases(dataset, selected)
    assert len(cases) >= len(selected) + len(CHALLENGES)
    case_id, _, challenge, records = cases[0]
    settings = Settings(rag_provider="offline")
    engine = build_engine(settings)
    try:
        ensure_corpus(engine, settings)
        with engine.connect() as connection:
            fingerprint = corpus_version(connection, RetrievalQuery(query="benchmark", evaluation_only=True))
        retriever = Retriever(engine, settings)
        result = predict("F_agent_verified_topology", case_id, records, challenge, settings, retriever, fingerprint,
                         Budget(0, 0, 0, 0), 24000)
        assert result["tool_calls"] > 0 and result["retrieved_chunk_ids"]
        assert any(row["source"] == "runbook" for row in result["evidence"])
        assert not any("seed" in row["facts"] or "scenario" in row["facts"] for row in result["evidence"])
    finally:
        engine.dispose()
