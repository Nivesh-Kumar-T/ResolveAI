"""Incident-scoped graph and candidate API."""
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from app.investigation_tools import scope_for
from app.ml_models import incidents
from app.telemetry_api import authorize
from app.topology_store import load_topology

router = APIRouter(prefix="/api/v1", tags=["topology"], dependencies=[Depends(authorize)])


@router.get("/incidents/{incident_id}/topology")
def topology(request: Request, incident_id: UUID):
    engine = request.app.state.engine
    with engine.connect() as connection:
        row = connection.execute(select(incidents).where(incidents.c.id == incident_id)).mappings().first()
    if row is None:
        raise HTTPException(404)
    end = min(datetime.now(UTC), row["last_seen_at"] + timedelta(seconds=5))
    start = max(row["first_seen_at"] - timedelta(seconds=5), end - timedelta(minutes=15))
    services = scope_for(row["affected_services"])
    if not 1 <= len(services) <= 8 or start >= end:
        raise HTTPException(422)
    return load_topology(engine, services, start, end, request.app.state.settings.topology_weights,
                         request.app.state.retriever)
