"""PostgreSQL integration using explicitly synthetic, isolated-schema evidence."""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.schema import CreateSchema, DropSchema

from app import knowledge_models as kb, ml_models, telemetry_models as telemetry
from app.database import Base, build_engine
from app.incident_models import audit_events
from app.investigation_models import checkpoints, investigations
from app.investigation_store import accept, cancel, events_after, get, pending_incidents, run_investigation, save
from app.investigation_types import InvestigationState, ToolCall, ToolRecord
from app.knowledge_embedding import REVISION
from app.settings import Settings

pytestmark = [
    pytest.mark.investigation_integration,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_INVESTIGATION_INTEGRATION") != "1", reason="Requires PostgreSQL"),
]


@pytest.fixture
def isolated():
    settings = Settings(_env_file=None, postgres_host=Settings().postgres_host,
                        postgres_port=Settings().postgres_port, postgres_db=Settings().postgres_db,
                        postgres_user=Settings().postgres_user, postgres_password=Settings().postgres_password,
                        rag_provider="offline")
    engine = build_engine(settings)
    schema = "investigation_fixture_" + uuid4().hex
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    scoped = engine.execution_options(schema_translate_map={None: schema})
    Base.metadata.create_all(scoped, tables=[ml_models.incidents, ml_models.anomalies, telemetry.logs, telemetry.metrics, telemetry.traces,
                                             kb.documents, kb.versions, kb.chunks, investigations, checkpoints, audit_events])
    try:
        yield scoped, settings
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def incident(engine):
    identifier = uuid4()
    instant = datetime.now(UTC) - timedelta(seconds=30)
    with engine.begin() as connection:
        connection.execute(ml_models.incidents.insert().values(id=identifier, group_key="order-flow",
            first_seen_at=instant - timedelta(seconds=1), last_seen_at=instant + timedelta(seconds=1),
            affected_services=["payment"], anomaly_count=2, peak_score=.9))
    return identifier, instant


def seed_evidence(engine, instant):
    trace = "a" * 32
    with engine.begin() as connection:
        for route in ("/payments", "/local/fault"):
            connection.execute(telemetry.logs.insert().values(id=uuid4().hex, timestamp=instant,
                service_name="payment", severity="ERROR", message="synthetic fixture", trace_id=trace,
                source="logs-jsonl", attributes={"event": "http_request", "route": route, "status_code": 503,
                                                "duration_ms": 40, "seed": 42, "fault": "database"}))
        connection.execute(telemetry.metrics.insert().values(id=uuid4().hex, timestamp=instant,
            service_name="payment", source="intervals-jsonl", attributes={}, metric_name="db_connection_errors", metric_value=3))
        connection.execute(telemetry.traces.insert().values(id=uuid4().hex, timestamp=instant,
            end_timestamp=instant + timedelta(milliseconds=40), service_name="payment", trace_id=trace,
            span_id="b" * 16, span_kind="CLIENT", name="db.simulate_payment", status="ERROR",
            source="traces-jsonl", attributes={"db.system.name": "postgresql", "error.type": "OperationalError"}))
        for kind, observed_at in (("runbook", instant - timedelta(days=1)), ("incident", instant - timedelta(days=1)),
                                  ("incident", instant + timedelta(days=1))):
            doc, version, chunk = uuid4(), uuid4(), uuid4()
            connection.execute(kb.documents.insert().values(id=doc, source_key=f"fixture:{doc}", created_at=observed_at))
            connection.execute(kb.versions.insert().values(id=version, document_id=doc, number=1, checksum="a"*64,
                filename="fixture.md", license="fixture", observed_at=observed_at, status="ready",
                embedding_revision=REVISION, chunk_size=384, overlap=64, service_name="shared", document_type=kind))
            connection.execute(kb.chunks.insert().values(id=chunk, version_id=version, ordinal=0,
                heading="Database", text="Database connection timeout recovery", content_hash="b"*64,
                embedding=[1.] + [0.] * 383))
            if kind == "incident" and observed_at < instant:
                future_version = uuid4()
                connection.execute(kb.versions.insert().values(id=future_version, document_id=doc, number=2,
                    checksum="c"*64, filename="fixture.md", license="fixture",
                    observed_at=instant + timedelta(days=1), status="ready", embedding_revision=REVISION,
                    chunk_size=384, overlap=64, service_name="shared", document_type=kind))
                connection.execute(kb.chunks.insert().values(id=uuid4(), version_id=future_version, ordinal=0,
                    heading="Database", text="Future incident note connection", content_hash="d"*64,
                    embedding=[1.] + [0.] * 383))


def test_persistent_workflow_scope_and_checkpoint_events(isolated):
    engine, settings = isolated
    incident_id, instant = incident(engine)
    seed_evidence(engine, instant)
    pending = pending_incidents(engine, settings)
    first = accept(engine, settings, incident_id)
    identifier = first["id"]
    assert identifier in pending and accept(engine, settings, incident_id)["id"] == identifier
    assert run_investigation(engine, settings, identifier) == "completed"
    result = get(engine, identifier)
    state = InvestigationState.model_validate(result["state"])
    assert state.diagnosis.cause == "database_connection" and state.verification_status == "supported"
    assert all(item.facts.get("route") != "/local/fault" for item in state.collected_evidence)
    assert all("seed" not in item.facts and "fault" not in item.facts for item in state.collected_evidence)
    assert any(item.source == "trace" for item in state.collected_evidence)
    assert any(item.source == "topology" for item in state.collected_evidence)
    assert state.report["topology_candidates"]
    assert any(item.source == "runbook" for item in state.collected_evidence)
    historic = [item for item in state.collected_evidence if item.source == "historical_incident"]
    assert historic and all(item.timestamp < state.time_range.start for item in historic)
    events = events_after(engine, identifier, -1)
    assert events[0]["event"] == "queued" and events[-1]["status"] == "completed"
    assert [entry["sequence"] for entry in events] == list(range(len(events)))
    assert run_investigation(engine, settings, identifier) == "completed"
    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(investigations)).scalar_one() == 1
        assert connection.execute(select(func.count()).select_from(checkpoints)).scalar_one() == len(events)


def test_resume_preserves_reserved_call_and_cancel_is_terminal(isolated):
    engine, settings = isolated
    incident_id, _ = incident(engine)
    first = accept(engine, settings, incident_id)
    identifier = first["id"]
    state = InvestigationState.model_validate(first["state"])
    state.scope_services = ["payment"]
    state.iteration_count = 1
    state.next_node = "collector"
    state.tool_history = [ToolRecord(call=ToolCall(name="query_logs", service="payment", limit=2),
                                    attempt=1, status="reserved", summary="Simulated interrupted read.")]
    state.plan = [ToolCall(name="query_metrics", service="payment", limit=2)]
    save(engine, state, "tool_reserved")
    assert run_investigation(engine, settings, identifier) == "completed"
    resumed = InvestigationState.model_validate(get(engine, identifier)["state"])
    assert resumed.tool_history[0].status == "interrupted"
    assert sum(item.call.name == "query_logs" for item in resumed.tool_history) == 1
    assert resumed.diagnosis.cause == "unknown"

    another, _ = incident(engine)
    queued = accept(engine, settings, another)
    cancel(engine, queued["id"])
    assert run_investigation(engine, settings, queued["id"]) == "cancelled"
    cancelled = InvestigationState.model_validate(get(engine, queued["id"])["state"])
    assert cancelled.verification_status == "cancelled" and cancelled.report and not cancelled.tool_history

    abandoned_id, _ = incident(engine)
    abandoned = accept(engine, settings, abandoned_id)
    save(engine, InvestigationState.model_validate(abandoned["state"]), "started")
    cancel(engine, abandoned["id"])
    assert get(engine, abandoned["id"])["status"] == "cancelled"


def test_topology_api_scoped_graph(isolated):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from pydantic import SecretStr
    from app.topology_api import router
    from app.rag_retrieval import Retriever

    engine, settings = isolated
    identifier, instant = incident(engine)
    seed_evidence(engine, instant)
    with engine.begin() as connection:
        trace = "a" * 32
        for service, span_id, parent in (("order", "c" * 16, None), ("payment", "d" * 16, "c" * 16)):
            connection.execute(telemetry.traces.insert().values(
                id=uuid4().hex, timestamp=instant, end_timestamp=instant + timedelta(milliseconds=42),
                service_name=service, trace_id=trace, span_id=span_id, parent_span_id=parent,
                span_kind="SERVER", name="POST /orders", status="ERROR", source="traces-jsonl", attributes={}))
        connection.execute(ml_models.anomalies.insert().values(
            id=uuid4(), service_name="payment", window_start=instant - timedelta(seconds=1),
            window_end=instant, score=.9, threshold=.7, model_version="fixture",
            features={}, incident_id=identifier))
    app = FastAPI()
    app.state.engine = engine
    app.state.settings = settings
    app.state.retriever = Retriever(engine, settings)
    app.include_router(router)
    client = TestClient(app)
    response = client.get(f"/api/v1/incidents/{identifier}/topology")
    assert response.status_code == 200
    result = response.json()
    assert result["edges"][0]["caller"] == "order"
    assert result["edges"][0]["callee"] == "payment"
    assert result["edges"][0]["propagated_errors"] == 1
    assert result["candidates"][0]["service"] == "payment"
    assert result["candidates"][0]["components"]["documentation"] == 1
    assert result["candidates"][0]["documentation"]
    app.state.settings = settings.model_copy(update={"telemetry_api_token": SecretStr("fixture-token-" + "x" * 24)})
    assert client.get(f"/api/v1/incidents/{identifier}/topology").status_code == 401
    app.state.settings = settings
    assert client.get(f"/api/v1/incidents/{uuid4()}/topology").status_code == 404
