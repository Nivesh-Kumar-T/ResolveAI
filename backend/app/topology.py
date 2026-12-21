"""Deterministic incident localization from observed parent-child spans."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import mean

import networkx as nx
from pydantic import BaseModel, Field, model_validator


class Weights(BaseModel):
    temporal: float = Field(default=.15, ge=0, le=1)
    topology: float = Field(default=.25, ge=0, le=1)
    errors: float = Field(default=.15, ge=0, le=1)
    trace: float = Field(default=.40, ge=0, le=1)
    documentation: float = Field(default=.05, ge=0, le=1)

    @model_validator(mode="after")
    def nonzero(self):
        if not sum(self.model_dump().values()):
            raise ValueError("At least one weight is required")
        return self


@dataclass(frozen=True)
class Span:
    service: str
    trace: str
    span: str
    parent: str | None
    kind: str
    timestamp: datetime
    duration_ms: float
    failed: bool
    target: str | None = None
    db: bool = False
    error: str = ""
    reference: str = ""
    status_code: int | None = None


def analyze(spans: list[Span], services: list[str], anomalies: dict[str, datetime],
            documents: dict[str, list[tuple[str, str]]] | None = None,
            weights: Weights | None = None, truncated: bool = False) -> dict:
    """Aggregate only observed links. Missing child spans remain explicit gaps."""
    weights = weights or Weights()
    graph = nx.DiGraph()
    graph.add_nodes_from(sorted(set(services)))
    records = {(s.trace, s.span): s for s in spans if s.service in graph}
    spans = list(records.values())
    servers = defaultdict(list)
    failures = defaultdict(set)
    causes = defaultdict(Counter)
    evidence = defaultdict(lambda: defaultdict(list))
    gaps = Counter()
    linked = set()
    children = defaultdict(list)
    for span in spans:
        if span.parent:
            children[(span.trace, span.parent)].append(span)
    for span in spans:
        if span.kind == "SERVER":
            servers[span.service].append(span)
        if span.failed:
            failures[span.service].add(span.trace)
        parent = records.get((span.trace, span.parent))
        if span.parent and parent is None:
            gaps["missing_parent"] += 1
        if parent and parent.service != span.service:
            linked.add((parent.trace, parent.span))
            if not graph.has_edge(parent.service, span.service):
                graph.add_edge(parent.service, span.service, durations=[], failures=0,
                               propagated=0, traces=set(), references=[])
            edge = graph[parent.service][span.service]
            edge["durations"].append(span.duration_ms)
            if len(edge["references"]) < 8:
                edge["references"].append(span.reference or f"{span.trace}/{span.span}")
            edge["failures"] += int(span.failed)
            edge["propagated"] += int(span.failed and parent.failed)
            if span.failed and parent.failed:
                edge["traces"].add(span.trace)
        target, cause = span.service, None
        if span.failed and span.db:
            cause = "database_connection"
        elif span.failed and span.target in graph:
            target = span.target
            error = span.error.lower()
            if "timeout" in error:
                cause = "downstream_timeout"
            elif "connect" in error:
                cause = "service_unavailable"
            elif error == "valueerror":
                cause = "invalid_downstream_response"
        elif span.kind == "SERVER" and span.status_code == 503 and not any(
                child.failed for child in children[(span.trace, span.span)]):
            cause = "service_unavailable"
        elif span.kind == "SERVER" and span.duration_ms - max(
                (child.duration_ms for child in children[(span.trace, span.span)] if child.target in graph),
                default=0) >= 200:
            cause = "high_latency"
        if cause:
            causes[target][cause] += 1
            evidence[target][cause].append(span.reference or f"{span.trace}/{span.span}")
    for span in spans:
        if span.kind == "CLIENT" and span.target in graph and (span.trace, span.span) not in linked:
            gaps["unmatched_client"] += 1

    affected = {s for s in graph if failures[s] or s in anomalies or causes[s]}
    ordered = sorted(set(anomalies.values()))
    nodes, candidates = [], []
    for service in sorted(graph):
        requests = servers[service]
        error_rate = sum(s.failed for s in requests) / len(requests) if requests else None
        first = anomalies.get(service)
        correlated = set().union(*(failures[other] & failures[service] for other in graph if other != service))
        nodes.append({"service": service, "request_count": len(requests), "error_rate": error_rate,
                      "first_anomaly": first.isoformat() if first else None,
                      "correlated_failed_traces": len(correlated), "failed_trace_ids": sorted(correlated)[:8]})
        if service not in affected:
            continue
        cause = max(causes[service], key=lambda c: (c != "high_latency", causes[service][c], c),
                    default="unknown")
        refs = evidence[service][cause][:8]
        callers = nx.ancestors(graph, service)
        # Cyclic peers cannot establish a directional ordering.
        callers -= nx.descendants(graph, service)
        terms = {"database_connection": ("database", "connection"),
                 "downstream_timeout": ("timeout",), "high_latency": ("latency",),
                 "service_unavailable": ("readiness", "availability"),
                 "invalid_downstream_response": ("validation", "invalid")}.get(cause, ())
        relevant = [ref for ref, content in (documents or {}).get(service, [])
                    if any(term in content.lower() for term in terms)][:4]
        components = {
            "temporal": 1 - ordered.index(first) / len(ordered) if first else 0,
            "topology": len(callers & affected) / max(1, len(affected) - 1),
            "errors": error_rate or 0,
            "trace": (min(1, causes[service][cause] / 2) * (.5 if cause == "high_latency" else 1)),
            "documentation": float(bool(relevant)),
        }
        supportive = [{"signal": cause, "references": refs}] if refs else []
        failed_requests = [s.reference or f"{s.trace}/{s.span}" for s in requests if s.failed][:3]
        if failed_requests:
            supportive.append({"signal": "observed server errors", "references": failed_requests})
        contradictory = []
        if requests and any(not s.failed and s.duration_ms < 200 for s in requests):
            contradictory.append({"signal": "successful low-latency requests",
                                  "references": [s.reference or f"{s.trace}/{s.span}" for s in requests
                                                 if not s.failed and s.duration_ms < 200][:3]})
        if first and any(anomalies.get(caller, first) < first for caller in callers):
            contradictory.append({"signal": "caller anomaly preceded candidate", "references": []})
        score = sum(components[k] * v for k, v in weights.model_dump().items()) / sum(weights.model_dump().values())
        candidates.append({"service": service, "cause": cause, "score": round(score, 6),
                           "components": components, "observed_affected_callers": sorted(callers & affected),
                           "supporting_evidence": supportive,
                           "contradictory_evidence": contradictory, "documentation": relevant})
    edges = [{"caller": a, "callee": b, "request_count": len(d["durations"]),
              "mean_latency_ms": mean(d["durations"]), "errors": d["failures"],
              "propagated_errors": d["propagated"], "correlated_failed_traces": len(d["traces"]),
              "failed_trace_ids": sorted(d["traces"])[:8], "span_references": d["references"]}
             for a, b, d in sorted(graph.edges(data=True))]
    candidates.sort(key=lambda c: (-c["score"], c["service"]))
    limitations = ["Scores are relative evidence weights, not causal probabilities."]
    if gaps or truncated or not edges or any(not servers[s] for s in graph):
        limitations.append("Dependency or request telemetry is incomplete.")
    if any(len(group) > 1 for group in nx.strongly_connected_components(graph)):
        limitations.append("Cycles prevent directional attribution within cyclic peers.")
    if not anomalies:
        limitations.append("No detected anomaly timestamps available.")
    if not candidates or candidates[0]["cause"] == "unknown":
        limitations.append("Insufficient direct evidence to classify a fault.")
    if any(c["cause"] == "service_unavailable" for c in candidates):
        limitations.append("Service-unavailable symptoms can also reflect capacity rejection or dependency failure.")
    if len(candidates) > 1 and candidates[0]["score"] - candidates[1]["score"] < .1:
        limitations.append("Leading services have similar scores.")
    return {"nodes": nodes, "edges": edges, "candidates": candidates, "weights": weights.model_dump(),
            "missing": dict(gaps), "truncated": truncated, "limitations": limitations}
