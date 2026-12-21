"""PostgreSQL integration with explicitly synthetic logs in a temporary schema."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.schema import CreateSchema, DropSchema

from app import ml_models as store, telemetry_models as telemetry
from app.database import Base, build_engine
from app.incident_models import audit_events
from app.ml_inference import run_inference
from app.settings import Settings
from ml.artifacts import load_bundle
from test_ml import fixture_bundle

pytestmark = [
    pytest.mark.ml_integration,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_ML_INTEGRATION") != "1", reason="Requires PostgreSQL"),
]


def test_atomic_watermark_grouping_and_incident_deduplication(tmp_path) -> None:
    settings = Settings()
    engine = build_engine(settings)
    schema = "ml_fixture_" + uuid4().hex
    bundle = load_bundle(tmp_path, fixture_bundle(tmp_path).name)
    instant = datetime.now(UTC).replace(microsecond=100_000)
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        isolated = engine.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(isolated, tables=[
            telemetry.logs, telemetry.metrics, store.incidents, store.anomalies, store.inference_state, audit_events,
        ])
        with isolated.begin() as connection:
            for service in ("gateway", "order", "payment"):
                connection.execute(telemetry.logs.insert().values(
                    id=uuid4().hex, timestamp=instant - timedelta(seconds=40), service_name=service,
                    source="logs-jsonl", severity="ERROR", message="synthetic scoring fixture",
                    attributes={"event": "http_request", "status_code": 504, "duration_ms": 500},
                ))
        first = run_inference(isolated, settings, bundle, now=instant)
        assert first["anomalies"] == 6 and first["incidents"] == 1
        assert run_inference(isolated, settings, bundle, now=instant)["status"] == "up_to_date"
        next_pass = run_inference(isolated, settings, bundle, now=instant + timedelta(seconds=25))
        assert next_pass["anomalies"] == next_pass["incidents"] == 0
        with isolated.connect() as connection:
            incident = connection.execute(select(store.incidents)).mappings().one()
            assert incident["affected_services"] == ["gateway", "order", "payment"]
            assert incident["anomaly_count"] == 6 and incident["closed_at"] is not None
            assert connection.execute(select(func.count()).select_from(store.anomalies)).scalar_one() == 6
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()
