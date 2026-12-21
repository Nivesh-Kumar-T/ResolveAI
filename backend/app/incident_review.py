"""Transactional review, optimistic concurrency and explicit historical publication."""
import json

from sqlalchemy import select, update

from app.incident_lifecycle import Conflict, Lifecycle, lock_incident, record_event, validate_transition
from app.incident_models import audit_events
from app.incident_report import build_report, current_investigation, effective_diagnosis, feedback, recommendation
from app.investigation_store import TERMINAL, restart_locked
from app.investigation_tools import CONTROL
from app.knowledge_models import versions
from app.ml_models import incidents
from app.knowledge_store import accept
from app.evaluation_corpus import REVIEWED_PREFIX
from app.telemetry_types import redact

REVIEW_STATES = {Lifecycle.REVIEW_REQUIRED, Lifecycle.ACKNOWLEDGED}
TRANSITION_ACTIONS = {"acknowledge": Lifecycle.ACKNOWLEDGED, "resolve": Lifecycle.RESOLVED,
                      "close": Lifecycle.CLOSED, "request_more_evidence": Lifecycle.INVESTIGATING}


def rationale(value):
    if CONTROL.search(value):
        raise ValueError("Controller or ground-truth metadata is restricted")
    return redact(value)


def check_version(incident, expected):
    if incident["review_version"] != expected:
        raise Conflict("Incident changed; refresh the report and retry with its current version")


def apply_review(engine, settings, incident_id, actor, command):
    with engine.begin() as connection:
        incident = lock_incident(connection, incident_id)
        check_version(incident, command.expected_version)
        details = {"rationale": rationale(command.rationale)}
        target = TRANSITION_ACTIONS.get(command.action)
        if target:
            validate_transition(incident["lifecycle_state"], target)
        job = None
        if command.action in ("approve", "reject", "correct_diagnosis", "request_more_evidence"):
            if incident["lifecycle_state"] not in REVIEW_STATES:
                raise Conflict("Review requires an incident awaiting or undergoing human review")
            investigation = current_investigation(connection, incident_id)
            if not investigation or investigation["status"] not in TERMINAL:
                raise Conflict("Review requires a completed or cancelled investigation")
            state, diagnosis, correction = effective_diagnosis(connection, incident, investigation)
            details["investigation_sequence"] = investigation["sequence"]
            if command.action in ("approve", "reject"):
                rec = recommendation(connection, incident, investigation, diagnosis, correction)
                if rec["id"] != str(command.recommendation_id):
                    raise Conflict("Recommendation has changed")
                if rec["status"] != "pending":
                    raise Conflict("Recommendation already has a terminal review decision")
                details.update(recommendation_id=rec["id"], recommendation=rec)
            elif command.action == "correct_diagnosis":
                corrected = command.correction
                if corrected.service is not None and corrected.service not in set(state.scope_services) | set(state.affected_services):
                    raise ValueError("Correction service is outside the investigation scope")
                if not set(corrected.evidence_ids) <= {item.id for item in state.collected_evidence}:
                    raise ValueError("Correction cites evidence outside this investigation")
                details.update(correction=corrected.model_dump(mode="json"), previous_diagnosis=diagnosis)
            else:
                job = restart_locked(connection, settings, incident, investigation)
        event = record_event(connection, incident, actor, command.action, details, target)
        return {"event": event, "review_version": event["version"], "lifecycle_state": event["to_state"],
                "investigation_id": job}


def audit_history(engine, incident_id, after, limit):
    with engine.connect() as connection:
        if connection.execute(select(incidents.c.id).where(incidents.c.id == incident_id)).scalar() is None:
            raise LookupError
        rows = connection.execute(select(audit_events).where(audit_events.c.incident_id == incident_id,
            audit_events.c.version > after).order_by(audit_events.c.version).limit(limit + 1)).mappings().all()
        items = [dict(row) for row in rows[:limit]]
        return {"items": items, "next_after": items[-1]["version"] if len(rows) > limit else None}


def publish_history(engine, settings, incident_id, actor, command):
    if settings.kb_evaluation_mode:
        raise Conflict("Historical publication is disabled for the frozen evaluation corpus")
    with engine.begin() as connection:
        incident = lock_incident(connection, incident_id)
        if incident["lifecycle_state"] not in (Lifecycle.RESOLVED, Lifecycle.CLOSED):
            raise Conflict("Resolve the incident before publishing its reviewed history")
        if incident["history_job_id"]:
            existing = connection.execute(select(versions).where(
                versions.c.id == incident["history_job_id"]).with_for_update()).mappings().first()
            if not existing:
                raise Conflict("The previously published knowledge document was deleted")
            if existing["status"] == "failed":
                check_version(incident, command.expected_version)
                connection.execute(update(versions).where(versions.c.id == existing["id"])
                                   .values(status="queued", error_code=None))
                record_event(connection, incident, actor, "history_retry",
                             {"rationale": rationale(command.rationale), "job_id": str(existing["id"])})
            return {"id": existing["id"], "document_id": existing["document_id"],
                    "status": "queued" if existing["status"] == "failed" else existing["status"]}
        check_version(incident, command.expected_version)
        investigation = current_investigation(connection, incident_id)
        if not investigation or investigation["status"] != "completed" or not feedback(
                connection, incident_id, investigation["sequence"], ["approve", "reject", "correct_diagnosis"]):
            raise Conflict("A completed investigation with explicit human review is required")
        report = build_report(connection, incident)
        # Publish the reviewed report snapshot, excluding raw audit/checkpoint text and arbitrary reviewer rationale.
        report["timeline"] = [{"timestamp": item["timestamp"], "event": item["event"]}
                              for item in report["timeline"]]
        report.pop("history_job_id")
        payload = json.dumps(report, ensure_ascii=False, indent=2).encode()
        result = accept(engine, settings, REVIEWED_PREFIX + str(incident_id), "reviewed-incident.json",
                        payload, "LicenseRef-ResolveAI-Project", None, service_name="shared",
                        document_type="incident", connection=connection, reviewed=True)
        connection.execute(update(incidents).where(incidents.c.id == incident_id).values(history_job_id=result["id"]))
        record_event(connection, incident, actor, "history_published",
                     {"rationale": rationale(command.rationale), "job_id": str(result["id"])})
        return result
