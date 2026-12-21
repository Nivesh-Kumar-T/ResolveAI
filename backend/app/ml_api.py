from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select

from app import ml_models as tables
from app.telemetry_api import authorize
from app.telemetry_types import Service, utc
from app.incident_lifecycle import Lifecycle
from ml.artifacts import ArtifactError

router = APIRouter(prefix="/api/v1", tags=["anomaly detection"], dependencies=[Depends(authorize)])


class Anomaly(BaseModel):
    id: UUID
    service_name: str
    window_start: datetime
    window_end: datetime
    score: float
    threshold: float
    model_version: str
    features: dict[str, float | None]
    incident_id: UUID


class Incident(BaseModel):
    id: UUID
    group_key: str
    first_seen_at: datetime
    last_seen_at: datetime
    closed_at: datetime | None
    lifecycle_state: Lifecycle
    review_version: int
    history_job_id: UUID | None
    affected_services: list[str]
    anomaly_count: int
    peak_score: float


@router.get("/detector/status")
def status(request: Request) -> dict:
    try:
        bundle = request.app.state.detector.get()
    except ArtifactError as error:
        return {"status": error.status, "message": str(error)}
    return {"status": "ready", "model_version": bundle.version, "threshold": bundle.threshold}


@router.get("/anomalies", response_model=list[Anomaly])
def anomaly_list(request: Request, service_name: Service | None = None, incident_id: UUID | None = None,
                 limit: Annotated[int, Query(ge=1, le=250)] = 100,
                 start: datetime | None = None, end: datetime | None = None) -> list[dict]:
    table = tables.anomalies
    statement = select(table).order_by(table.c.window_end.desc(), table.c.id.desc()).limit(limit)
    if service_name is not None:
        statement = statement.where(table.c.service_name == service_name)
    if incident_id is not None:
        statement = statement.where(table.c.incident_id == incident_id)
    try:
        if start is not None:
            statement = statement.where(table.c.window_end >= utc(start))
        if end is not None:
            statement = statement.where(table.c.window_end < utc(end))
        if start is not None and end is not None and start >= end:
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(422)
    with request.app.state.engine.connect() as connection:
        return [dict(row) for row in connection.execute(statement).mappings()]


@router.get("/incidents", response_model=list[Incident])
def incident_list(request: Request, status: Literal["open", "closed"] | None = None,
                  limit: Annotated[int, Query(ge=1, le=250)] = 100,
                  lifecycle_state: Lifecycle | None = None) -> list[dict]:
    table = tables.incidents
    statement = select(table).order_by(table.c.last_seen_at.desc(), table.c.id.desc()).limit(limit)
    if lifecycle_state is not None:
        statement = statement.where(table.c.lifecycle_state == lifecycle_state)
    if status is not None:
        statement = statement.where(table.c.closed_at.is_(None) if status == "open" else table.c.closed_at.is_not(None))
    with request.app.state.engine.connect() as connection:
        return [dict(row) for row in connection.execute(statement).mappings()]


@router.get("/incidents/{incident_id}", response_model=Incident)
def incident_detail(request: Request, incident_id: UUID) -> dict:
    table = tables.incidents
    with request.app.state.engine.connect() as connection:
        row = connection.execute(select(table).where(table.c.id == incident_id)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)
