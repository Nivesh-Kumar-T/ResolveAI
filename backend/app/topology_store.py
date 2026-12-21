"""Bounded read-only database adapter for topology analysis."""
from time import monotonic

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.ml_models import anomalies
from app.telemetry_models import traces
from app.topology import Span, analyze
from app.rag_retrieval import RetrievalQuery
from app.prompt_guard import looks_like_injection


def load_topology(engine, services, start, end, weights, retriever=None, timeout=30):
    deadline = monotonic() + timeout
    limit = 10000
    t = traces
    attrs = t.c.attributes
    route = func.coalesce(attrs["http.route"].astext, "")
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        connection.execute(text("SELECT set_config('statement_timeout', :timeout, true)"),
                           {"timeout": str(timeout * 1000)})
        rows = connection.execute(select(t.c.id, t.c.service_name, t.c.trace_id, t.c.span_id,
            t.c.parent_span_id, t.c.span_kind, t.c.timestamp, t.c.end_timestamp, t.c.status,
            attrs["server.address"].astext.label("target"), attrs["db.system.name"].astext.label("db"),
            attrs["error.type"].astext.label("error"), attrs["http.response.status_code"].label("code"))
            .where(t.c.service_name.in_(services), t.c.timestamp.between(start, end),
                   ~route.startswith("/local/"), ~t.c.name.ilike("%/local/%"))
            .order_by(t.c.timestamp, t.c.id).limit(limit + 1)).mappings().all()
        first = dict(connection.execute(select(anomalies.c.service_name, func.min(anomalies.c.window_end))
            .where(anomalies.c.service_name.in_(services), anomalies.c.window_end.between(start, end))
            .group_by(anomalies.c.service_name)).all())
    spans = [Span(r["service_name"], r["trace_id"], r["span_id"], r["parent_span_id"], r["span_kind"],
                  r["timestamp"], (r["end_timestamp"] - r["timestamp"]).total_seconds() * 1000,
                  r["status"] == "ERROR", r["target"], r["db"] == "postgresql", r["error"] or "", r["id"], r["code"])
             for r in rows[:limit]]
    docs = {}
    docs_incomplete = False
    if retriever:
        for service in sorted(set(services) | {"shared"}):
            remaining = int((deadline - monotonic()) * 1000)
            if remaining <= 0:
                docs_incomplete = True
                break
            try:
                result = retriever.retrieve(RetrievalQuery(
                    query="database OR connection OR timeout OR latency OR validation OR readiness",
                    strategy="v2", top_k=3, service_name=service, document_type="runbook", rewrite=False),
                    use_cache=False, statement_timeout_ms=remaining)
                docs[service] = [(str(hit["chunk_id"]), hit["text"]) for hit in result["hits"] if not looks_like_injection(hit["text"])]
            except (SQLAlchemyError, ValueError, RuntimeError):
                docs_incomplete = True
    for service in services:
        docs.setdefault(service, []).extend(docs.get("shared", []))
    result = analyze(spans, services, first, docs, weights, len(rows) > limit)
    if docs_incomplete:
        result["limitations"].append("Some documentation retrievals were unavailable.")
    return result
