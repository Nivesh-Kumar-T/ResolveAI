"""Rank and verify explicit operational signals; never execute evidence text."""
from collections import defaultdict

from app.investigation_tools import DEPENDENCIES
from app.investigation_types import Diagnosis, Hypothesis, InvestigationState


def rank_hypotheses(state: InvestigationState) -> list[Hypothesis]:
    points = defaultdict(dict)
    direct = set()
    errors = defaultdict(list)
    for evidence in state.collected_evidence:
        facts, service = evidence.facts, evidence.service
        signal = facts.get("metric_name")
        value = facts.get("value")
        status = facts.get("status_code")
        duration = facts.get("duration_ms")
        if evidence.source == "log" and isinstance(status, (int, float)) and status >= 500:
            errors[service].append(evidence.id)
        if evidence.source == "metric" and signal == "errors" and isinstance(value, (int, float)) and value > 0:
            errors[service].append(evidence.id)
        key, weight = None, 0
        if evidence.source == "metric" and isinstance(value, (float, int)):
            if signal == "db_connection_errors" and value > 0:
                key, weight = (service, "database_connection"), 24
            elif signal == "healthy" and value == 0:
                key, weight = (service, "service_unavailable"), 12
            elif signal == "mean_latency_seconds" and value >= .5:
                points[(service, "high_latency")][evidence.id] = 3
        if evidence.source == "trace":
            target = facts.get("target")
            if facts.get("status") == "ERROR":
                errors[service].append(evidence.id)
                if facts.get("db_system") == "postgresql":
                    key, weight = (service, "database_connection"), 28
                elif target in state.scope_services:
                    error = str(facts.get("error_type", "")).lower()
                    if "timeout" in error:
                        key, weight = (target, "downstream_timeout"), 26
                    elif error == "valueerror":
                        key, weight = (target, "invalid_downstream_response"), 26
                    elif "connect" in error:
                        key, weight = (target, "service_unavailable"), 22
            if isinstance(duration, (int, float)) and duration >= 500:
                if facts.get("kind") == "SERVER":
                    points[(service, "high_latency")][evidence.id] = 5
                if target in state.scope_services and facts.get("kind") == "CLIENT":
                    points[(target, "high_latency")][evidence.id] = 5
        if key:
            points[key][evidence.id] = weight
            direct.add(key)
    # A latency hypothesis requires independent caller and server observations.
    by_id = {item.id: item for item in state.collected_evidence}
    for key, support in points.items():
        if key[1] == "high_latency":
            trace_facts = [by_id[item].facts for item in support if by_id[item].source == "trace"]
            callers = {f.get("trace_id") for f in trace_facts
                       if f.get("kind") == "CLIENT" and f.get("target") == key[0] and f.get("trace_id")}
            servers = {f.get("trace_id") for f in trace_facts if f.get("kind") == "SERVER" and f.get("trace_id")}
            if callers & servers:
                direct.add(key)
    conflict_ids = contradictory_evidence(state)
    hypotheses = []
    for (service, cause), support in points.items():
        # Count a bounded number of direct observations so noisy services do not win by volume alone.
        score = sum(sorted(support.values(), reverse=True)[:3])
        callers = {caller for caller, callee in DEPENDENCIES if callee == service}
        symptom_ids = list(dict.fromkeys(errors[service] + [item for caller in sorted(callers) for item in errors[caller]]))
        ids = list(dict.fromkeys([*support, *symptom_ids[:3]]))
        topology = [e for e in state.collected_evidence if e.source == "topology"
                    and e.service == service and e.facts.get("cause") == cause]
        bonus = round(10 * max((e.facts["score"] for e in topology), default=0))
        ids.extend(e.id for e in topology)
        hypotheses.append(Hypothesis(id=f"{service}:{cause}", service=service, cause=cause,
            score=score + min(len(symptom_ids), 3) + bonus, support=ids,
            contradiction=[item for item in ids if item in conflict_ids], direct=(service, cause) in direct))
    return sorted(hypotheses, key=lambda h: (not h.direct, -h.score, h.id))


def contradictory_evidence(state: InvestigationState) -> set:
    """Conflicting measurements at the same instant or within the same span."""
    observed, conflicts = {}, set()
    for item in state.collected_evidence:
        facts = item.facts
        if item.source == "metric" and facts.get("metric_name") in {"healthy", "db_connection_errors"}:
            key = (item.service, facts["metric_name"], item.timestamp)
            value = bool(facts.get("value"))
        elif item.source == "trace" and facts.get("trace_id") and facts.get("span_id"):
            key = (item.service, facts["trace_id"], facts["span_id"])
            value = facts.get("status")
        else:
            continue
        earlier = observed.get(key)
        if earlier and earlier[0] != value:
            conflicts.update((earlier[1], item.id))
        observed[key] = (value, item.id)
    return conflicts


def verify_hypothesis(state: InvestigationState, candidate: Hypothesis | None) -> Diagnosis:
    if contradictory_evidence(state):
        return Diagnosis(limitations=["Conflicting telemetry observations require review."],
                         evidence_ids=sorted(contradictory_evidence(state), key=str))
    if candidate is None or not candidate.direct or len(set(candidate.support)) < 2:
        return Diagnosis(limitations=["Direct root-cause evidence and corroboration are insufficient."])
    support = [item for item in state.collected_evidence if item.id in candidate.support]
    distinct_sources = {item.source for item in support if item.source != "topology"}
    # A pair of independent trace spans can corroborate a latency/failure observation.
    trace_spans = {item.facts.get("span_id") for item in support if item.source == "trace" and item.facts.get("span_id")}
    if len(distinct_sources) < 2 and len(trace_spans) < 2:
        return Diagnosis(limitations=["Repeated observations from a single signal do not establish root cause."])
    if candidate.contradiction:
        return Diagnosis(limitations=["The leading hypothesis has contradictory evidence."],
                         evidence_ids=candidate.contradiction)
    competitors = [h for h in state.hypotheses if h.service != candidate.service and h.direct
                   and h.score >= candidate.score - 3]
    if competitors:
        return Diagnosis(limitations=["Multiple services have similarly strong direct evidence."],
                         evidence_ids=list(dict.fromkeys(candidate.support + competitors[0].support)))
    return Diagnosis(cause=candidate.cause, service=candidate.service,
                     summary=f"Observed evidence supports {candidate.cause.replace('_', ' ')} at {candidate.service}.",
                     evidence_ids=candidate.support,
                     limitations=["The diagnosis reflects scoped telemetry; correlation alone is not causal proof."])
