"""Read-only dashboard aggregates derived from persisted telemetry."""
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import case, func, select, text

from app.investigation_models import investigations
from app.ml_models import incidents
from app.telemetry_api import authorize
from app.telemetry_models import metrics, traces
from app.topology_store import load_topology
from services.contracts import ROLES

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"], dependencies=[Depends(authorize)])


def observed_health(connection, start):
    rows = connection.execute(select(metrics.c.service_name, metrics.c.timestamp, metrics.c.metric_value)
        .where(metrics.c.metric_name.in_(["healthy", "resolveai_interval_healthy", "resolveai_service_healthy"]),
               metrics.c.timestamp >= start)
        .distinct(metrics.c.service_name)
        .order_by(metrics.c.service_name, metrics.c.timestamp.desc(), metrics.c.id.desc())).mappings()
    return {row["service_name"]: dict(row) for row in rows}


@router.get("/overview")
def overview(request: Request, minutes: Annotated[int, Query(ge=5, le=1440)] = 60):
    now = datetime.now(UTC)
    start = now - timedelta(minutes=minutes)
    bucket_seconds = 2 if minutes <= 15 else 5 if minutes <= 60 else 300 if minutes <= 360 else 900
    t = traces
    # Count distinct SERVER spans; the same span can arrive through more than one adapter.
    observations = (select(t.c.service_name, t.c.timestamp, t.c.end_timestamp, t.c.status,
                           t.c.trace_id, t.c.span_id, t.c.attributes["data_origin"].astext.label("origin"))
        .where(t.c.timestamp.between(start, now), t.c.span_kind == "SERVER",
               ~func.coalesce(t.c.attributes["http.route"].astext, "").startswith("/local/"),
               ~func.coalesce(t.c.attributes["http.route"].astext, "").in_(["/health", "/metrics"]))
        .distinct(t.c.trace_id, t.c.span_id)
        .order_by(t.c.trace_id, t.c.span_id, t.c.id)).subquery()
    duration = func.extract("epoch", observations.c.end_timestamp - observations.c.timestamp) * 1000
    bucket = func.to_timestamp(func.floor(func.extract("epoch", observations.c.timestamp) / bucket_seconds) * bucket_seconds)
    errors = func.sum(case((observations.c.status == "ERROR", 1), else_=0))
    with request.app.state.engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        connection.execute(text("SET LOCAL statement_timeout = '8s'"))
        series = [dict(row) for row in connection.execute(select(
            bucket.label("timestamp"), observations.c.service_name, func.count().label("requests"),
            errors.label("errors"), func.avg(duration).label("mean_latency_ms"),
            func.sum(case((observations.c.origin == "local_demo", 1), else_=0)).label("demo_requests"))
            .group_by(bucket, observations.c.service_name).order_by(bucket, observations.c.service_name)).mappings()]
        health = observed_health(connection, start)
        active = connection.execute(select(func.count()).select_from(incidents)
            .where(incidents.c.lifecycle_state.not_in(["RESOLVED", "CLOSED"]))).scalar_one()
        recent = [dict(row) for row in connection.execute(select(incidents, investigations.c.state["collected_evidence"].label("evidence"))
            .outerjoin(investigations, investigations.c.incident_id == incidents.c.id)
            .where(incidents.c.last_seen_at >= start).order_by(incidents.c.last_seen_at.desc()).limit(501)).mappings()]
    services = {}
    for name in sorted(set(ROLES) | set(health) | {row["service_name"] for row in series}):
        records = [row for row in series if row["service_name"] == name]
        count = sum(row["requests"] for row in records)
        failures = sum(row["errors"] for row in records)
        reading = health.get(name)
        services[name] = {"service_name": name, "requests": count, "errors": failures,
            "error_rate": failures / count if count else None,
            "mean_latency_ms": sum(float(row["mean_latency_ms"]) * row["requests"] for row in records) / count if count else None,
            "health": ("unknown" if not reading or (now - reading["timestamp"]).total_seconds() > 120 else
                       ("up" if reading["metric_value"] == 1 else "down")),
            "health_observed_at": reading["timestamp"] if reading else None}
    counts = {"low": 0, "medium": 0, "high": 0}
    for incident in recent[:500]:
        evidence = incident.pop("evidence") or []
        failed = any(item.get("source") == "log" and
                     isinstance(item.get("facts", {}).get("status_code"), (int, float)) and
                     item["facts"]["status_code"] >= 500 for item in evidence)
        multiple = len(incident["affected_services"]) > 1
        severity = "high" if failed and multiple else "medium" if failed or multiple else "low"
        incident["severity"] = severity
        counts[severity] += 1
    requests = sum(row["requests"] for row in series)
    failures = sum(row["errors"] for row in series)
    return {"start": start, "end": now, "bucket_seconds": bucket_seconds, "services": list(services.values()), "series": series,
            "total_requests": requests, "error_rate": failures / requests if requests else None,
            "mean_latency_ms": sum(float(row["mean_latency_ms"]) * row["requests"] for row in series) / requests if requests else None,
            "demo_requests": sum(row["demo_requests"] for row in series),
            "active_incidents": active, "severity_distribution": counts, "severity_truncated": len(recent) > 500,
            "recent_incidents": recent[:10]}


@router.get("/topology")
def recent_topology(request: Request, minutes: Annotated[int, Query(ge=5, le=1440)] = 60):
    now = datetime.now(UTC)
    return load_topology(request.app.state.engine, list(ROLES), now - timedelta(minutes=minutes), now,
                         request.app.state.settings.topology_weights)
