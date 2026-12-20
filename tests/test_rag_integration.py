"""Retrieval integration against real PostgreSQL, with explicit deterministic fixtures."""
import os
from uuid import uuid4

import numpy as np
import pytest

from app.database import build_engine
from app.knowledge_store import accept, index_version, remove
from app.rag_retrieval import RetrievalQuery, Retriever
from app.settings import Settings
from test_knowledge import FixtureEncoder

pytestmark = [
    pytest.mark.rag_integration,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_RAG_INTEGRATION") != "1", reason="Requires PostgreSQL"),
]


class FixtureReranker:
    def predict(self, pairs, **kwargs):
        return np.array([float("payment timeout" in text.lower()) for _, text in pairs])


def test_scopes_ranking_cache_and_version_invalidation():
    settings = Settings()
    engine = build_engine(settings)
    key = "rag-fixture:" + uuid4().hex
    jobs = []
    try:
        for service, kind, text in [("payment", "runbook", b"# Payment\nPayment timeout recovery"),
                                    ("order", "incident", b"# Order\nPayment timeout cascading")]:
            job = accept(engine, settings, key + service, "fixture.md", text, "fixture", None,
                         service_name=service, document_type=kind)
            jobs.append(job)
            assert index_version(engine, settings, job["id"], FixtureEncoder) == "ready"
        retriever = Retriever(engine, settings, FixtureEncoder, FixtureReranker)
        for strategy in ("v1", "v2", "v3", "v4"):
            query = RetrievalQuery(query="payment timeout", strategy=strategy, service_name="payment",
                                   document_type="runbook")
            result = retriever.retrieve(query)
            assert result["hits"] and all(hit["service_name"] == "payment" and hit["document_type"] == "runbook"
                                          for hit in result["hits"])
            assert retriever.retrieve(query)["cache_hit"]
        query = RetrievalQuery(query="payment timeout", strategy="v2", service_name="payment", document_type="runbook")
        old = retriever.retrieve(query)
        changed = accept(engine, settings, key + "payment", "fixture.md", b"# New\nPayment timeout restored",
                         "fixture", None, jobs[0]["document_id"])
        assert index_version(engine, settings, changed["id"], FixtureEncoder) == "ready"
        new = retriever.retrieve(query)
        assert not new["cache_hit"] and new["corpus_version"] != old["corpus_version"]
        assert not retriever.verify(query, old["corpus_version"], old["hits"])
        assert retriever.verify(query, new["corpus_version"], new["hits"])
        tampered = [{**new["hits"][0], "source_url": "https://invalid.example"}]
        assert not retriever.verify(query, new["corpus_version"], tampered)
        assert remove(engine, jobs[0]["document_id"])
        deleted = retriever.retrieve(query)
        assert not deleted["cache_hit"] and deleted["corpus_version"] != new["corpus_version"]
        assert all(hit["document_id"] != jobs[0]["document_id"] for hit in deleted["hits"])
    finally:
        for job in jobs:
            remove(engine, job["document_id"])
        engine.dispose()


def test_parent_section_expansion_and_budget_scope():
    settings = Settings().model_copy(update={"kb_chunk_size": 32, "kb_overlap": 4})
    engine = build_engine(settings)
    service = "fixture-" + uuid4().hex
    text = ("# Parent\n" + " ".join(f"payment timeout recovery evidence{i}" for i in range(30))).encode()
    job = accept(engine, settings, service, "parent.md", text, "fixture", None,
                 service_name=service, document_type="runbook")
    try:
        assert index_version(engine, settings, job["id"], FixtureEncoder) == "ready"
        retriever = Retriever(engine, settings, FixtureEncoder, FixtureReranker)
        result = retriever.retrieve(RetrievalQuery(query="payment timeout", strategy="v2", top_k=1,
                                                  service_name=service, parent_child=True))
        assert len(result["hits"]) == 1 and result["expanded"]
        assert all(hit["version_id"] == result["hits"][0]["version_id"] and hit["heading"] == "Parent"
                   and hit["parent_of"] == result["hits"][0]["chunk_id"] for hit in result["expanded"])
    finally:
        remove(engine, job["document_id"])
        engine.dispose()
