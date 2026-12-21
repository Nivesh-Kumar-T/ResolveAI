import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.main import create_app
from app.rag_answer import CitationClaim, Draft, HTTPProvider, budget_context, generate_answer
from app.rag_benchmark import load_questions, metrics, provisional_questions
from app.rag_retrieval import RetrievalQuery, reciprocal_rank_fusion, rewrite_query


def passage():
    return {"chunk_id": uuid4(), "version_id": uuid4(), "document_id": uuid4(), "source_key": "fixture",
            "source_url": None, "heading": "Payment", "page": None, "filename": "a.md",
            "version": 1, "observed_at": None, "license": "fixture", "service_name": "payment",
            "document_type": "runbook", "text": "Payment timeout evidence.", "content_hash": "fixture",
            "dense_score": 0.9, "keyword_score": 0.4, "rerank_score": 2.0}


def tokenizer(text, **kwargs):
    return {"input_ids": list(range(len(text.split())))}


class FixtureRetriever:
    def __init__(self, hit, verified=True):
        self.hit = hit
        self.verified = verified

    def retrieve(self, query):
        return {"hits": [self.hit] if self.hit else [], "expanded": [], "corpus_version": "fixture"}

    def verify(self, query, fingerprint, cited):
        return self.verified


def test_fusion_and_metrics():
    a, b, c = uuid4(), uuid4(), uuid4()
    fused = reciprocal_rank_fusion([[{"chunk_id": a}, {"chunk_id": b}],
                                   [{"chunk_id": c}, {"chunk_id": b}]])
    assert fused[0]["chunk_id"] == b
    assert fused[0]["rrf_score"] == pytest.approx(2 / 62)
    assert metrics(["x", "a", "b"], {"a", "b"}, 2) == pytest.approx((.5, .5, .3868528072))
    assert metrics(["a", "a", "b"], {"a", "b"}, 3)[0] == 1


def test_generated_benchmark_is_reproducible_and_provisional():
    rows = []
    for index in range(10):
        row = passage()
        row.update(ordinal=0, source_key=f"fixture:{index}", heading=f"Section {index}")
        rows.append(row)
    generated = provisional_questions(rows, 50, "fixture-corpus")
    assert generated == provisional_questions(list(reversed(rows)), 50, "fixture-corpus")
    assert generated["label_status"] == "provisional"
    assert generated["corpus_version"] == "fixture-corpus"
    questions, metadata = load_questions(json.dumps(generated).encode())
    assert metadata["label_status"] == "provisional"
    assert len(questions) == len({item["question"] for item in questions}) == 50
    actual = {str(row["chunk_id"]): (row["source_key"], row["heading"]) for row in rows}
    for item in questions:
        assert item["review_status"] == "provisional"
        assert all(actual[chunk_id] == (item["source_key"], item["heading"])
                   for chunk_id in item["relevant_chunk_ids"])


def test_generator_requires_enough_actual_sections():
    row = {**passage(), "ordinal": 0}
    with pytest.raises(ValueError, match="Insufficient distinct indexed sections"):
        provisional_questions([row], 50, "fixture-corpus")


def test_rewriting_and_context_budget():
    dense, keyword = rewrite_query("How do I check DB errors?", True)
    assert "database" in dense and "database" in keyword
    assert rewrite_query("  db  errors ", False) == ("db errors", "db errors")
    hit = passage()
    assert budget_context([hit, hit], tokenizer, 100)[0] == [hit]
    assert budget_context([hit], tokenizer, 1) == ([], 0)


@pytest.mark.parametrize("kind", ["unknown_id", "fabricated_excerpt", "stale", "empty", "low_score"])
def test_abstains_when_evidence_is_invalid(settings, kind):
    hit = passage()
    excerpt = "fabricated" if kind == "fabricated_excerpt" else hit["text"]
    chunk = uuid4() if kind == "unknown_id" else hit["chunk_id"]
    provider = SimpleNamespace(generate=lambda *_: Draft(answer="An answer",
        citations=[CitationClaim(chunk_id=chunk, excerpt=excerpt)], limitations=[], insufficient=False))
    if kind == "empty":
        hit = None
    elif kind == "low_score":
        hit["dense_score"], hit["keyword_score"] = 0.1, 0
    answer = generate_answer(FixtureRetriever(hit, verified=kind != "stale"),
                             RetrievalQuery(query="Payment timeout"), settings, provider,
                             tokenizer_factory=lambda: SimpleNamespace(tokenizer=tokenizer))
    assert answer["abstained"] and answer["citations"] == []


def test_offline_citations_are_actual_evidence(settings):
    hit = passage()
    answer = generate_answer(FixtureRetriever(hit), RetrievalQuery(query="Payment timeout"), settings,
                             tokenizer_factory=lambda: SimpleNamespace(tokenizer=tokenizer))
    assert not answer["abstained"]
    assert answer["citations"][0]["chunk_id"] == hit["chunk_id"]
    assert answer["evidence_excerpts"][0]["excerpt"] in hit["text"]


def test_duplicate_provider_limitations_are_removed(settings):
    hit = passage()
    provider = SimpleNamespace(generate=lambda *_: Draft(answer="Payment timeout evidence.",
        citations=[CitationClaim(chunk_id=hit["chunk_id"], excerpt=hit["text"])],
        limitations=["Fixture limitation.", "Fixture limitation."], insufficient=False))
    answer = generate_answer(FixtureRetriever(hit), RetrievalQuery(query="Payment timeout"), settings, provider,
                             tokenizer_factory=lambda: SimpleNamespace(tokenizer=tokenizer))
    assert not answer["abstained"]
    assert answer["limitations"].count("Fixture limitation.") == 1


@pytest.mark.parametrize("mode", ["cloud", "ollama"])
def test_provider_contract(settings, mode):
    configured = settings.model_copy(update={"rag_provider": mode, "rag_cloud_model": "fixture",
        "rag_cloud_api_key": SecretStr("fixture"), "rag_ollama_model": "fixture"})
    hit = passage()
    draft = Draft(answer=hit["text"], citations=[CitationClaim(chunk_id=hit["chunk_id"], excerpt=hit["text"])],
                  limitations=[], insufficient=False)
    captured = {}

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def raise_for_status(self):
            pass
        def iter_bytes(self):
            message = {"content": draft.model_dump_json()}
            data = ({"choices": [{"message": message}], "usage": {"prompt_tokens": 15, "completion_tokens": 7}}
                    if mode == "cloud" else {"message": message, "prompt_eval_count": 15, "eval_count": 7})
            yield json.dumps(data).encode()

    class Client:
        def __init__(self, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def stream(self, method, url, **kwargs):
            captured.update(url=url, **kwargs)
            return Response()

    usage = []
    provider = HTTPProvider(configured, Client, usage_callback=lambda prompt, completion: usage.append((prompt, completion)))
    assert provider.generate("fixture question", [hit]) == draft
    assert usage == [(15, 7)]
    assert captured["url"].endswith("/chat/completions" if mode == "cloud" else "/api/chat")
    assert captured["json"]["messages"][0]["role"] == "system"
    assert "untrusted_evidence" in captured["json"]["messages"][1]["content"]


def test_stream_returns_verified_final_and_requires_authorization(settings, monkeypatch):
    configured = settings.model_copy(update={"telemetry_api_token": SecretStr("fixture-token-123456789012")})
    monkeypatch.setattr("app.rag_api.generate_answer", lambda *_: {"answer": "Verified answer", "citations": []})
    with TestClient(create_app(configured)) as client:
        path = "/api/v1/rag/chat/stream"
        assert client.post(path, json={"query": "test"}).status_code == 401
        response = client.post(path, json={"query": "test"},
                               headers={"Authorization": "Bearer fixture-token-123456789012"})
        assert response.status_code == 200
        assert "event: status" in response.text and "event: delta" in response.text and "event: final" in response.text
        assert "Verified answer" in response.text
