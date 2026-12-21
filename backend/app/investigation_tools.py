"""Only typed, incident-scoped reads of the inference telemetry and knowledge base."""
import json
import re
from datetime import datetime
from uuid import uuid5

from sqlalchemy import case, func, select, text

from app import telemetry_models as telemetry
from app.investigation_types import Evidence, InvestigationState, ToolCall
from app.rag_retrieval import RetrievalQuery, Retriever
from app.telemetry_types import redact
from app.topology_store import load_topology
from app.prompt_guard import guarded_text, looks_like_injection

DEPENDENCIES = (("gateway", "order"), ("order", "payment"))
METRICS = ("db_connection_errors", "error_rate", "mean_latency_seconds", "errors",
           "requests", "healthy", "db_connections_in_use", "db_connections_idle")
CONTROL = re.compile(r"/local/fault|ground[\s_-]*truth|fault[\s_-]*(?:mode|service|activated|cleared|started|ended|ttl)|"
                     r"(?:scenario|seed|phase|fault)\s*[\"']?\s*[:=]", re.I)
MAX_TOOL_BYTES = 6000


def safe_text(value: object, limit: int = 1000) -> str:
    raw = str(value or "")
    if CONTROL.search(raw):
        return "[restricted metadata omitted]"
    return redact(raw)[:limit]


def scope_for(affected: list[str]) -> list[str]:
    scope = set(affected)
    for caller, callee in DEPENDENCIES:
        if caller in affected or callee in affected:
            scope.update((caller, callee))
    return sorted(scope)


def validate_call(call: ToolCall, state: InvestigationState) -> None:
    if call.limit > state.tool_rows:
        raise ValueError("row limit exceeds investigation policy")
    allowed = set(state.scope_services)
    if call.name in ("retrieve_runbooks", "search_historical_incidents"):
        allowed.add("shared")
    if call.service is not None and call.service not in allowed:
        raise ValueError("service outside incident scope")
    if call.trace_id and not any(item.source == "log" and item.facts.get("trace_id") == call.trace_id
                                 for item in state.collected_evidence):
        raise ValueError("trace ID was not observed in scoped logs")


def size(item: object) -> int:
    # A conservative upper bound on text token count: one token per UTF-8 byte.
    return len(json.dumps(item, default=str, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


class EvidenceTools:
    def __init__(self, engine, settings, retriever=None):
        self.engine = engine
        self.settings = settings
        self.retriever = retriever or Retriever(engine, settings)

    def read(self, statement, state):
        with self.engine.begin() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text("SELECT set_config('statement_timeout', :timeout, true)"),
                               {"timeout": str(state.tool_timeout * 1000)})
            return [dict(row) for row in connection.execute(statement).mappings()]

    @staticmethod
    def conditions(table, state, service=None):
        services = [service] if service is not None else state.scope_services
        return [table.c.service_name.in_(services), table.c.timestamp >= state.time_range.start,
                table.c.timestamp <= state.time_range.end]

    @staticmethod
    def evidence(state, source, source_id, service, timestamp, facts, description):
        return Evidence(id=uuid5(state.investigation_id, f"{source}:{source_id}"),
                        source=source, source_id=str(source_id), service=service,
                        timestamp=timestamp, facts=facts, text=f"{service} | {timestamp or 'no observation time'} | "
                        + safe_text(description, 1450))

    def query_logs(self, call, state):
        t = telemetry.logs
        attrs = t.c.attributes
        route = func.coalesce(attrs["route"].astext, "")
        statement = (select(t.c.id, t.c.timestamp, t.c.service_name, t.c.severity, t.c.message,
                            t.c.trace_id, attrs["status_code"].label("status_code"),
                            attrs["duration_ms"].label("duration_ms"), route.label("route"))
                     .where(*self.conditions(t, state, call.service),
                            ~route.startswith("/local/"), ~t.c.message.ilike("%/local/fault%"))
                     .order_by(case((t.c.severity.in_(["ERROR", "FATAL"]), 0), else_=1),
                               t.c.timestamp.desc(), t.c.id).limit(call.limit))
        result = []
        for row in self.read(statement, state):
            if CONTROL.search(row["message"]) or CONTROL.search(row["route"]):
                continue
            facts = {"severity": row["severity"], "status_code": numeric(row["status_code"]),
                     "duration_ms": numeric(row["duration_ms"]), "trace_id": row["trace_id"],
                     "route": safe_text(row["route"], 100)}
            result.append(self.evidence(state, "log", row["id"], row["service_name"], row["timestamp"],
                           facts, f'{row["severity"]} {guarded_text(safe_text(row["message"], 250))} {facts}'))
        return result

    def metric_rows(self, call, state, health_only=False):
        t = telemetry.metrics
        names = ("healthy",) if health_only else METRICS
        sort_value = case((t.c.metric_name == "healthy", -t.c.metric_value), else_=t.c.metric_value)
        numbered = (select(t.c.id, t.c.timestamp, t.c.service_name, t.c.metric_name, t.c.metric_value,
                          func.row_number().over(partition_by=t.c.metric_name,
                              order_by=(sort_value.desc(), t.c.timestamp.desc(), t.c.id)).label("rank"))
                    .where(*self.conditions(t, state, call.service), t.c.metric_name.in_(names)).subquery())
        statement = (select(numbered).where(numbered.c.rank <= 2)
                     .order_by(numbered.c.rank, case({name: i for i, name in enumerate(names)},
                                                    value=numbered.c.metric_name, else_=99)).limit(call.limit))
        return [self.evidence(state, "metric", row["id"], row["service_name"], row["timestamp"],
                              {"metric_name": row["metric_name"], "value": row["metric_value"]},
                              f'{row["metric_name"]} = {row["metric_value"]}')
                for row in self.read(statement, state)]

    def query_metrics(self, call, state):
        return self.metric_rows(call, state)

    def get_service_health(self, call, state):
        return self.metric_rows(call, state, health_only=True)

    def get_trace(self, call, state):
        t = telemetry.traces
        attrs = t.c.attributes
        route = func.coalesce(attrs["http.route"].astext, "")
        statement = (select(t.c.id, t.c.timestamp, t.c.end_timestamp, t.c.service_name, t.c.trace_id,
                            t.c.span_id, t.c.parent_span_id, t.c.name, t.c.span_kind, t.c.status,
                            attrs["server.address"].astext.label("target"),
                            attrs["db.system.name"].astext.label("db_system"),
                            attrs["error.type"].astext.label("error_type"),
                            attrs["http.response.status_code"].label("status_code"), route.label("route"))
                     .where(*self.conditions(t, state), t.c.trace_id == call.trace_id,
                            ~route.startswith("/local/"), ~t.c.name.ilike("%/local/fault%"))
                     .order_by(case((t.c.status == "ERROR", 0), else_=1), t.c.timestamp, t.c.id).limit(call.limit))
        result = []
        for row in self.read(statement, state):
            if CONTROL.search(row["name"]) or CONTROL.search(row["route"]):
                continue
            target = row["target"] if row["target"] in state.scope_services else None
            facts = {"trace_id": row["trace_id"], "span_id": row["span_id"], "parent_span_id": row["parent_span_id"],
                     "status": row["status"], "kind": row["span_kind"], "target": target,
                     "db_system": "postgresql" if row["db_system"] == "postgresql" else None,
                     "error_type": safe_text(row["error_type"], 60), "status_code": numeric(row["status_code"]),
                     "duration_ms": round((row["end_timestamp"] - row["timestamp"]).total_seconds() * 1000, 3)}
            result.append(self.evidence(state, "trace", row["id"], row["service_name"], row["timestamp"],
                                        facts, f'{safe_text(row["name"], 100)} {facts}'))
        return result

    def get_service_dependencies(self, call, state):
        return [self.evidence(state, "dependency", f"{caller}>{callee}", caller, None,
                              {"caller": caller, "callee": callee}, f"Configured dependency: {caller} calls {callee}")
                for caller, callee in DEPENDENCIES if caller in state.scope_services and callee in state.scope_services]

    def knowledge(self, call, state, historical=False):
        topic = "database connection timeout latency error dependency recovery incident"
        query = RetrievalQuery(query=f"{call.service} {topic}", strategy="v2", top_k=min(4, call.limit),
                               service_name=call.service, document_type="incident" if historical else "runbook",
                               observed_before=state.time_range.start if historical else None)
        response = self.retriever.retrieve(query, use_cache=False, statement_timeout_ms=state.tool_timeout * 1000)
        result = []
        for item in response["hits"]:
            if CONTROL.search(item["source_key"]) or CONTROL.search(item["text"]) or looks_like_injection(item["text"]):
                continue
            facts = {"chunk_id": str(item["chunk_id"]), "version_id": str(item["version_id"]),
                     "source_key": safe_text(item["source_key"], 160), "heading": safe_text(item["heading"], 160),
                     "page": item["page"], "source_url": safe_text(item["source_url"], 240),
                     "filename": safe_text(item["filename"], 100), "license": safe_text(item["license"], 80)}
            result.append(self.evidence(state, "historical_incident" if historical else "runbook",
                                        str(item["chunk_id"]), call.service, item["observed_at"], facts, item["text"][:900]))
        return result

    def retrieve_runbooks(self, call, state):
        return self.knowledge(call, state)

    def search_historical_incidents(self, call, state):
        return self.knowledge(call, state, historical=True)

    def analyze_topology(self, call, state):
        result = load_topology(self.engine, state.scope_services, state.time_range.start,
                               state.time_range.end, self.settings.topology_weights,
                               self.retriever, state.tool_timeout)
        return [self.evidence(state, "topology", f"{state.incident_id}:{candidate['service']}",
                              candidate["service"], None, candidate,
                              f"Topology candidate {candidate['cause']}: {candidate['score']}. "
                              + " ".join(result["limitations"]))
                for candidate in result["candidates"][:call.limit]]

    def execute(self, call: ToolCall, state: InvestigationState) -> list[Evidence]:
        validate_call(call, state)
        handlers = {"query_logs": self.query_logs, "query_metrics": self.query_metrics,
                    "get_trace": self.get_trace, "get_service_dependencies": self.get_service_dependencies,
                    "retrieve_runbooks": self.retrieve_runbooks, "search_historical_incidents": self.search_historical_incidents,
                    "get_service_health": self.get_service_health, "analyze_topology": self.analyze_topology}
        results = []
        for item in handlers[call.name](call, state)[:call.limit]:
            if size([row.model_dump(mode="json") for row in [*results, item]]) > MAX_TOOL_BYTES:
                break
            results.append(item)
        return results


def numeric(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        from math import isfinite
        return value if isfinite(value) else None
    return None
