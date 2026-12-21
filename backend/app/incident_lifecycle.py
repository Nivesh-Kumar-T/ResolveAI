"""Incident state transitions and append-only audit records."""
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import select, update

from app.incident_models import audit_events
from app.ml_models import incidents


class Lifecycle(StrEnum):
    DETECTED = "DETECTED"
    INVESTIGATING = "INVESTIGATING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


TRANSITIONS = {
    Lifecycle.DETECTED: {Lifecycle.INVESTIGATING, Lifecycle.ACKNOWLEDGED},
    Lifecycle.INVESTIGATING: {Lifecycle.REVIEW_REQUIRED},
    Lifecycle.REVIEW_REQUIRED: {Lifecycle.ACKNOWLEDGED, Lifecycle.INVESTIGATING},
    Lifecycle.ACKNOWLEDGED: {Lifecycle.INVESTIGATING, Lifecycle.RESOLVED},
    Lifecycle.RESOLVED: {Lifecycle.CLOSED},
    Lifecycle.CLOSED: set(),
}


class Conflict(ValueError):
    pass


def validate_transition(current: str, target: str):
    if target not in TRANSITIONS[Lifecycle(current)]:
        raise Conflict(f"Cannot transition from {current} to {target}")


def lock_incident(connection, incident_id):
    row = connection.execute(select(incidents).where(incidents.c.id == incident_id)
                             .with_for_update()).mappings().first()
    if row is None:
        raise LookupError("Incident missing")
    return dict(row)


def record_detection(connection, incident_id, instant):
    connection.execute(audit_events.insert().values(
        id=uuid4(), incident_id=incident_id, version=0, timestamp=instant,
        actor="system:detector", action="detected", from_state=None,
        to_state=Lifecycle.DETECTED, details={}))


def record_event(connection, incident, actor, action, details=None, target=None):
    """Caller holds the incident row lock. State change and audit commit together."""
    current = incident["lifecycle_state"]
    if target is not None:
        validate_transition(current, target)
    target = target or current
    version = incident["review_version"] + 1
    now = datetime.now(UTC)
    connection.execute(update(incidents).where(incidents.c.id == incident["id"]).values(
        lifecycle_state=target, review_version=version))
    event = dict(id=uuid4(), incident_id=incident["id"], version=version, timestamp=now,
                 actor=actor, action=action, from_state=current, to_state=target, details=details or {})
    connection.execute(audit_events.insert().values(**event))
    return event
