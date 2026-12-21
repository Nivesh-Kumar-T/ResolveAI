"""Real PostgreSQL lifecycle, audit, review and knowledge index integration."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.database import build_engine
from app.incident_api import router
from app.incident_lifecycle import record_detection
from app.incident_models import audit_events
from app.investigation_store import accept, get, run_investigation
from app.knowledge_models import versions
from app.knowledge_store import accept as accept_document, index_version
from app.ml_models import incidents
from app.rag_retrieval import RetrievalQuery, Retriever
from app.settings import Settings
from test_investigation_integration import isolated, incident, seed_evidence
from test_knowledge import FixtureEncoder

pytestmark = [
    pytest.mark.incident_integration,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_INCIDENT_INTEGRATION") != "1", reason="Requires migrated PostgreSQL"),
]

ALICE = "fixture-alice-" + "a" * 32
BOB = "fixture-bob-" + "b" * 32


def configure(engine, settings):
    app = FastAPI()
    app.state.engine = engine
    app.state.settings = settings.model_copy(update={"reviewer_tokens": {
        "alice": SecretStr(ALICE), "bob": SecretStr(BOB)}})
    from app.knowledge_api import router as knowledge_router
    from app.rag_api import router as rag_router
    app.include_router(router)
    app.include_router(knowledge_router)
    app.include_router(rag_router)
    return app


def complete(engine, settings):
    identifier, instant = incident(engine)
    with engine.begin() as connection:
        record_detection(connection, identifier, instant)
    seed_evidence(engine, instant)
    row = accept(engine, settings, identifier)
    assert run_investigation(engine, settings, row["id"]) == "completed"
    return identifier, row["id"]


def test_review_lifecycle_history_and_evaluation_isolation(isolated, monkeypatch):
    engine, settings = isolated
    identifier, investigation_id = complete(engine, settings)
    app = configure(engine, settings)
    client = TestClient(app)
    path = f"/api/v1/incidents/{identifier}"
    headers = {"Authorization": f"Bearer {ALICE}"}
    dispatched = []
    monkeypatch.setattr("app.incident_api.dispatch", lambda settings, job: dispatched.append(job))

    class Broker:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def send_task(self, task, args, retry):
            dispatched.extend(args)

    monkeypatch.setattr("app.incident_api.create_celery", lambda settings: Broker())
    assert client.get(path + "/report").status_code == 401
    assert client.get(path + "/report", headers={"Authorization": "Bearer telemetry-credential"}).status_code == 401

    def report():
        response = client.get(path + "/report", headers=headers)
        assert response.status_code == 200
        return response.json()

    def review(action, **fields):
        return client.post(path + "/reviews", headers=headers,
            json={"action": action, "expected_version": report()["review_version"], "rationale": "Human review fixture", **fields})

    initial = report()
    assert initial["lifecycle_state"] == "REVIEW_REQUIRED"
    assert initial["diagnosis"]["cause"] == "database_connection"
    assert initial["evidence_citations"] and initial["supporting_evidence"] and initial["timeline"]
    assert review("resolve").status_code == 409
    old_id = initial["suggested_remediation"][0]["id"]
    assert review("reject", recommendation_id=old_id).status_code == 200
    assert review("approve", recommendation_id=old_id).status_code == 409
    assert review("correct_diagnosis", correction={"service": "payment", "cause": "high_latency",
                  "evidence_ids": [str(uuid4())]}).status_code == 422
    assert review("correct_diagnosis", correction={"service": "outside", "cause": "high_latency"}).status_code == 422
    assert review("correct_diagnosis", correction={"service": "payment", "cause": "high_latency"}).status_code == 200
    corrected = report()
    assert corrected["diagnosis_origin"] == "human_correction"
    assert corrected["verification_status"] == "human_corrected"
    assert corrected["suggested_remediation"][0]["id"] != old_id
    assert get(engine, investigation_id)["state"]["diagnosis"]["cause"] == "database_connection"
    assert review("request_more_evidence").status_code == 200
    assert dispatched == [investigation_id]
    assert report()["lifecycle_state"] == "INVESTIGATING"
    assert run_investigation(engine, settings, investigation_id) == "completed"
    assert report()["diagnosis_origin"] == "investigation"
    assert review("approve", recommendation_id=report()["suggested_remediation"][0]["id"]).status_code == 200
    assert report()["suggested_remediation"][0]["status"] == "approved"
    assert review("acknowledge").status_code == 200
    assert review("resolve").status_code == 200
    assert review("close").status_code == 200
    assert review("acknowledge").status_code == 409
    closed = report()
    assert closed["lifecycle_state"] == "CLOSED"
    for format in ("json", "markdown"):
        export = client.get(path + f"/report/export?format={format}", headers=headers)
        assert export.status_code == 200
        assert "attachment" in export.headers["content-disposition"]
        assert str(identifier) in export.text
    request = {"expected_version": closed["review_version"], "rationale": "Publish reviewed record"}
    app.state.settings = app.state.settings.model_copy(update={"kb_evaluation_mode": True})
    assert client.post(path + "/history-index", headers=headers, json=request).status_code == 409
    app.state.settings = app.state.settings.model_copy(update={"kb_evaluation_mode": False})
    job = client.post(path + "/history-index", headers=headers, json=request)
    assert job.status_code == 202, job.text
    job_id = report()["history_job_id"]
    repeated = client.post(path + "/history-index", headers=headers, json=request)
    assert repeated.status_code == 202 and repeated.json()["id"] == job_id
    from uuid import UUID
    assert index_version(engine, settings, UUID(job_id), FixtureEncoder) == "ready"
    # Operational retrieval can find the reviewed history.
    retriever = Retriever(engine, settings, FixtureEncoder)
    normal = retriever.retrieve(RetrievalQuery(query="database connection", strategy="v2",
                                               document_type="incident", top_k=20))
    assert any(hit["source_key"] == f"resolveai:reviewed-incident:{identifier}" for hit in normal["hits"])
    # The canonical runbook is the only eligible source, even with other incident documents present.
    root = Path(__file__).resolve().parents[1]
    canonical = accept_document(engine, settings, "resolveai:runbook:checkout", "testbed-runbook.md",
                               (root / "knowledge/testbed-runbook.md").read_bytes(), "fixture", None,
                               document_type="runbook")
    assert index_version(engine, settings, canonical["id"], FixtureEncoder) == "ready"
    dirty = accept_document(engine, settings, "resolveai:runbook:checkout", "testbed-runbook.md",
                           b"# Benchmark leak\nDatabase connection expected diagnosis", "fixture", None,
                           document_type="runbook")
    frozen_settings = settings.model_copy(update={"kb_evaluation_mode": True})
    assert index_version(engine, frozen_settings, dirty["id"], FixtureEncoder) == "blocked_evaluation"
    assert index_version(engine, settings, dirty["id"], FixtureEncoder) == "ready"
    frozen = Retriever(engine, settings.model_copy(update={"kb_evaluation_mode": True}), FixtureEncoder)
    result = frozen.retrieve(RetrievalQuery(query="database connection", strategy="v2", top_k=20))
    assert result["hits"] and all(hit["version_id"] == canonical["id"] for hit in result["hits"])
    assert frozen.verify(RetrievalQuery(query="database connection", strategy="v2", top_k=20),
                         result["corpus_version"], result["hits"])
    app.state.settings = app.state.settings.model_copy(update={"kb_evaluation_mode": True})
    reviewed_hit = next(hit for hit in normal["hits"] if hit["source_key"] == f"resolveai:reviewed-incident:{identifier}")
    assert client.get(f'/api/v1/rag/chunks/{reviewed_hit["chunk_id"]}').status_code == 404
    assert client.get(f"/api/v1/document-jobs/{job_id}").status_code == 404
    assert client.get(f'/api/v1/documents/{reviewed_hit["document_id"]}/versions').status_code == 404
    visible = client.get("/api/v1/documents").json()["items"]
    assert {item["source_key"] for item in visible} == {"resolveai:runbook:checkout"}
    assert client.get(f'/api/v1/rag/chunks/{result["hits"][0]["chunk_id"]}').status_code == 200
    app.state.settings = app.state.settings.model_copy(update={"kb_evaluation_mode": False})
    audit = client.get(path + "/audit", headers=headers).json()["items"]
    assert [row["version"] for row in audit] == list(range(len(audit)))
    assert {row["actor"] for row in audit if row["action"] in ("approve", "reject")} == {"reviewer:alice"}
    assert len([row for row in audit if row["action"] == "history_published"]) == 1


def test_concurrent_review_creates_one_decision(isolated):
    engine, settings = isolated
    identifier, _ = complete(engine, settings)
    app = configure(engine, settings)
    path = f"/api/v1/incidents/{identifier}"
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {ALICE}"}
    report = client.get(path + "/report", headers=headers).json()
    payload = {"expected_version": report["review_version"], "rationale": "Review fixture",
               "recommendation_id": report["suggested_remediation"][0]["id"]}

    def send(action, token):
        return TestClient(app).post(path + "/reviews", json={**payload, "action": action},
                                    headers={"Authorization": f"Bearer {token}"}).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(send, "approve", ALICE)
        second = executor.submit(send, "reject", BOB)
        assert sorted([first.result(), second.result()]) == [200, 409]
    audit = client.get(path + "/audit", headers=headers).json()["items"]
    assert len([row for row in audit if row["action"] in ("approve", "reject")]) == 1


def test_migrated_audit_table_rejects_mutation():
    """Exercise actual database triggers; rollback the fixture row afterwards."""
    engine = build_engine(Settings())
    try:
        with engine.connect() as connection, connection.begin() as transaction:
            identifier, instant = uuid4(), datetime.now(UTC)
            connection.execute(incidents.insert().values(id=identifier, group_key="fixture",
                first_seen_at=instant, last_seen_at=instant, affected_services=["payment"],
                anomaly_count=1, peak_score=.8))
            record_detection(connection, identifier, instant)
            for statement in (
                audit_events.update().where(audit_events.c.incident_id == identifier).values(actor="forged"),
                audit_events.delete().where(audit_events.c.incident_id == identifier),
                text("TRUNCATE incident_audit_events"),
            ):
                with pytest.raises(DBAPIError), connection.begin_nested():
                    connection.execute(statement)
            assert connection.execute(select(audit_events.c.actor).where(
                audit_events.c.incident_id == identifier)).scalar_one() == "system:detector"
            transaction.rollback()
    finally:
        engine.dispose()
