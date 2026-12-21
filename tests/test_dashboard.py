"""Explicit dashboard telemetry fixtures and local demo authorization checks."""
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import dashboard_api, knowledge_api, telemetry_api
from app.knowledge_store import accept, index_version
from app.telemetry_models import logs, metrics, traces
from services.demo_control import authorize_demo, enabled
from test_investigation_integration import isolated
from test_knowledge import FixtureEncoder


def test_demo_control_requires_explicit_local_access(monkeypatch):
    monkeypatch.setenv("DEMO_ENABLED", "true")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DASHBOARD_READ_ONLY", "false")
    monkeypatch.setenv("DEMO_TOKEN", "fixture-only-" + "x"*32)
    assert enabled()
    good = SimpleNamespace(headers={"authorization":"Bearer fixture-only-"+"x"*32})
    authorize_demo(good)
    with pytest.raises(HTTPException) as exc:
        authorize_demo(SimpleNamespace(headers={}))
    assert exc.value.status_code == 401
    monkeypatch.setenv("DASHBOARD_READ_ONLY", "true")
    with pytest.raises(HTTPException) as exc:
        authorize_demo(good)
    assert exc.value.status_code == 403
    monkeypatch.setenv("DASHBOARD_READ_ONLY", "false")
    monkeypatch.setenv("APP_ENV", "production")
    assert not enabled()


@pytest.mark.investigation_integration
@pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_INVESTIGATION_INTEGRATION") != "1", reason="Requires PostgreSQL")
def test_dashboard_aggregates_filter_and_preview(isolated):
    engine, settings = isolated
    now = datetime.now(UTC) - timedelta(seconds=2)
    record = uuid4().hex + uuid4().hex
    with engine.begin() as connection:
        connection.execute(traces.insert().values(id=record, timestamp=now,
            end_timestamp=now+timedelta(milliseconds=50), service_name="payment",
            trace_id="a"*32, span_id="b"*16, name="POST /payments", span_kind="SERVER",
            status="ERROR", attributes={"data_origin":"local_demo"}, source="traces-jsonl"))
        connection.execute(metrics.insert().values(id=uuid4().hex, timestamp=now, service_name="payment",
            metric_name="resolveai_interval_healthy", metric_value=1, attributes={}, source="intervals-jsonl"))
        connection.execute(logs.insert().values(id=uuid4().hex+uuid4().hex, timestamp=now, service_name="payment",
            severity="ERROR", message="literal 100% failure", attributes={}, source="logs-jsonl"))
    app = FastAPI()
    app.state.engine = engine
    app.state.settings = settings
    app.include_router(dashboard_api.router)
    app.include_router(telemetry_api.router)
    app.include_router(knowledge_api.router)
    client = TestClient(app)
    result = client.get("/api/v1/dashboard/overview")
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["total_requests"] == 1 and data["demo_requests"] == 1 and data["error_rate"] == 1
    assert data["mean_latency_ms"] == pytest.approx(50)
    assert next(row for row in data["services"] if row["service_name"] == "payment")["health"] == "up"
    assert client.get(f"/api/v1/telemetry/traces/{record}").json()["span_id"] == "b"*16
    assert len(client.get("/api/v1/telemetry/logs",params={"q":"100%"}).json()["items"]) == 1
    assert client.get("/api/v1/telemetry/logs",params={"q":"%missing"}).json()["items"] == []
    job=accept(engine, settings, "fixture:dashboard-preview", "fixture.md",
               b"# Preview\nExplicit fixture contents", "fixture", None)
    assert index_version(engine, settings, job["id"], FixtureEncoder)=="ready"
    preview=client.get(f"/api/v1/documents/{job['document_id']}/chunks").json()
    assert preview["items"][0]["text"]=="Explicit fixture contents"
