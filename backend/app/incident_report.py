"""Structured reports assembled from persisted observations and human feedback."""
import json
from uuid import uuid5

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from app.incident_models import audit_events
from app.investigation_models import checkpoints, investigations
from app.investigation_types import Diagnosis, InvestigationState

# These are operator-facing suggestions. No shell, SQL or infrastructure actions are executed.
GUIDANCE = {
    "database_connection": ("Inspect database readiness, pool utilization and connection errors.",
                            "Ask the database owner to review connectivity and restore healthy connections."),
    "downstream_timeout": ("Compare caller deadlines, downstream span latency and readiness.",
                           "Ask the service owner to restore downstream responsiveness and validate timeout settings."),
    "invalid_downstream_response": ("Compare response schemas and contract validation errors.",
                                    "Ask the service owner to correct the downstream response contract."),
    "service_unavailable": ("Check service readiness, reachability and capacity signals.",
                            "Ask the service owner to restore service readiness and verify request success."),
    "high_latency": ("Compare span durations, queue depth and resource utilization.",
                     "Ask the service owner to investigate the identified latency bottleneck."),
    "unknown": ("Collect correlated traces, service health signals and affected-window logs.",
                "Defer infrastructure changes until additional evidence supports a cause."),
}


def current_investigation(connection, incident_id):
    row = connection.execute(select(investigations).where(
        investigations.c.incident_id == incident_id)).mappings().first()
    return dict(row) if row else None


def feedback(connection, incident_id, sequence, actions):
    return connection.execute(select(audit_events).where(
        audit_events.c.incident_id == incident_id,
        audit_events.c.action.in_(actions),
        audit_events.c.details["investigation_sequence"].as_integer() == sequence,
    ).order_by(audit_events.c.version.desc())).mappings().all()


def effective_diagnosis(connection, incident, investigation):
    state = InvestigationState.model_validate(investigation["state"]) if investigation else None
    diagnosis = state.diagnosis.model_dump(mode="json") if state else Diagnosis().model_dump(mode="json")
    correction = None
    if investigation and investigation["status"] in ("completed", "cancelled"):
        rows = feedback(connection, incident["id"], investigation["sequence"], ["correct_diagnosis"])
        if rows:
            correction = rows[0]
            diagnosis = {**correction["details"]["correction"],
                         "summary": "Reviewer corrected the diagnosis.",
                         "limitations": ["Human correction; independent verification remains necessary."]}
    return state, diagnosis, correction


def recommendation(connection, incident, investigation, diagnosis, correction):
    if not investigation or investigation["status"] not in ("completed", "cancelled"):
        return None
    correction_version = correction["version"] if correction else 0
    identifier = uuid5(incident["id"], f'{investigation["sequence"]}:{correction_version}:{diagnosis["cause"]}')
    diagnostic, remediation = GUIDANCE[diagnosis["cause"]]
    decisions = feedback(connection, incident["id"], investigation["sequence"], ["approve", "reject"])
    decision = next((row for row in decisions if row["details"].get("recommendation_id") == str(identifier)), None)
    status = {"approve": "approved", "reject": "rejected"}[decision["action"]] if decision else "pending"
    return {"id": str(identifier), "diagnostic_step": diagnostic, "suggested_remediation": remediation,
            "status": status,
            "reviewer": decision["actor"] if decision else None, "execution": "manual_only"}


def build_report(connection, incident):
    investigation = current_investigation(connection, incident["id"])
    state, diagnosis, correction = effective_diagnosis(connection, incident, investigation)
    rec = recommendation(connection, incident, investigation, diagnosis, correction)
    evidence = {str(e.id): e.model_dump(mode="json") for e in state.collected_evidence} if state else {}
    ranked = []
    support_ids = set(diagnosis.get("evidence_ids", []))
    conflicts = set()
    if state:
        for hypothesis in state.hypotheses:
            data = hypothesis.model_dump(mode="json")
            data["support"] = [identifier for identifier in data["support"] if identifier in evidence]
            data["contradiction"] = [identifier for identifier in data["contradiction"] if identifier in evidence]
            ranked.append(data)
            support_ids.update(data["support"])
            conflicts.update(data["contradiction"])
    topology = [row for row in evidence.values() if row["source"] == "topology"]
    timeline = [
        {"timestamp": incident["first_seen_at"], "event": "first_anomaly", "summary": "First flagged anomaly window"},
        {"timestamp": incident["last_seen_at"], "event": "last_anomaly", "summary": "Latest flagged anomaly window"},
    ]
    if incident["closed_at"]:
        timeline.append({"timestamp": incident["closed_at"], "event": "detector_inactive",
                         "summary": "Detector grouping became inactive"})
    audit = connection.execute(select(audit_events).where(audit_events.c.incident_id == incident["id"])
                               .order_by(audit_events.c.version.desc()).limit(200)).mappings().all()
    for row in audit:
        timeline.append({"timestamp": row["timestamp"], "event": row["action"],
                         "summary": f'{row["actor"]}: {row["from_state"] or "initial"} -> {row["to_state"]}',
                         "audit_id": row["id"]})
    if investigation:
        events = connection.execute(select(checkpoints.c.timestamp, checkpoints.c.event, checkpoints.c.summary)
            .where(checkpoints.c.investigation_id == investigation["id"])
            .order_by(checkpoints.c.sequence.desc()).limit(100)).mappings().all()
        timeline.extend(dict(row) for row in events)
    timeline.sort(key=lambda item: item["timestamp"])
    failures = [row for row in evidence.values() if row["source"] == "log"
                and isinstance(row["facts"].get("status_code"), (int, float)) and row["facts"]["status_code"] >= 500]
    severity = "high" if failures and len(incident["affected_services"]) > 1 else (
        "medium" if failures or len(incident["affected_services"]) > 1 else "low")
    limitations = list(diagnosis.get("limitations", []))
    limitations.append("Severity is a heuristic based on affected services and collected request-error evidence; "
                       "customer impact has not been measured.")
    limitations.append("The timeline includes up to 200 recent audit events and 100 investigation checkpoints.")
    if not evidence:
        limitations.append("Investigation evidence has not been collected.")
    missing = []
    topology_conflicts = []
    if state:
        missing.extend(sorted({f"{record.call.name}: {record.status}" for record in state.tool_history
                               if record.status in ("failed", "timeout", "interrupted", "budget")}))
        for item in topology:
            for observation in item["facts"].get("contradictory_evidence", []):
                topology_conflicts.append({"topology_evidence_id": item["id"], **observation})
    if diagnosis["cause"] == "unknown":
        missing.append("The root cause is unresolved.")
    unresolved = ["Has recovery been independently verified?"] if incident["lifecycle_state"] not in (
        "RESOLVED", "CLOSED") else []
    if diagnosis["cause"] == "unknown":
        unresolved.append("What operational signals can distinguish the plausible root causes?")
    citations = [dict(id=row["id"], source=row["source"], source_id=row["source_id"],
                      service=row["service"], timestamp=row["timestamp"]) for row in evidence.values()]
    return jsonable_encoder({
        "incident_id": incident["id"], "lifecycle_state": incident["lifecycle_state"],
        "review_version": incident["review_version"],
        "summary": f'Observed {incident["anomaly_count"]} anomalous windows across '
                   f'{", ".join(incident["affected_services"])}. {diagnosis["summary"]}',
        "affected_services": incident["affected_services"], "severity": severity,
        "observed_impact": {"anomaly_windows": incident["anomaly_count"], "peak_anomaly_score": incident["peak_score"],
                            "sampled_error_requests": len(failures), "scope": "Collected evidence; not total user impact"},
        "timeline": timeline, "diagnosis": diagnosis,
        "diagnosis_origin": "human_correction" if correction else ("investigation" if state else "pending"),
        "verification_status": "human_corrected" if correction else (state.verification_status if state else "pending"),
        "ranked_probable_root_causes": ranked, "topology_candidates": topology,
        "evidence_citations": citations,
        "supporting_evidence": [row for key, row in evidence.items() if key in support_ids],
        "contradictory_evidence": [row for key, row in evidence.items() if key in conflicts] + topology_conflicts,
        "missing_evidence": missing,
        "recommended_diagnostic_steps": [GUIDANCE[diagnosis["cause"]][0],
                                         "Compare fresh request success and telemetry against the incident window."],
        "suggested_remediation": [rec] if rec else [],
        "unresolved_questions": unresolved,
        "limitations": limitations, "history_job_id": incident["history_job_id"],
    })


def markdown_report(report):
    # Use indented JSON in each Markdown section. Untrusted strings cannot close a fence or inject HTML.
    lines = [f'# Incident {report["incident_id"]}', ""]
    for key, value in report.items():
        if key == "incident_id":
            continue
        lines.extend([f'## {key.replace("_", " ").title()}', ""])
        lines.extend("    " + line for line in json.dumps(value, ensure_ascii=False, indent=2).splitlines())
        lines.append("")
    return "\n".join(lines)
