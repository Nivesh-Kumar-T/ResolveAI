"""Application-owned checkpoint persistence, cancellation and single-run locking."""
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, update

from app.investigation_graph import Workflow, finish_unknown, render_report
from app.investigation_models import checkpoints, investigations
from app.investigation_tools import EvidenceTools
from app.investigation_types import InvestigationState, Window
from app.ml_models import incidents
from app.incident_lifecycle import Conflict, Lifecycle, lock_incident, record_event, validate_transition

TERMINAL = {"completed", "cancelled"}


def advisory_key(identifier: UUID) -> int:
    return int.from_bytes(identifier.bytes[:8], "big", signed=True)


def new_state(settings, incident, investigation_id):
    now = datetime.now(UTC)
    end = min(now, incident["last_seen_at"] + timedelta(seconds=5))
    start = max(incident["first_seen_at"] - timedelta(seconds=5), end - timedelta(minutes=15))
    if start >= end:
        raise ValueError("incident has invalid time bounds")
    affected = sorted(set(incident["affected_services"]))
    if not 1 <= len(affected) <= 8:
        raise ValueError("incident scope exceeds investigation service limit")
    return InvestigationState(investigation_id=investigation_id, incident_id=incident["id"],
        affected_services=affected, time_range=Window(start=start, end=end),
        deadline=now + timedelta(seconds=settings.investigation_timeout_seconds), provider=settings.rag_provider,
        max_iterations=settings.investigation_max_iterations, max_tools=settings.investigation_max_tools,
        token_budget=settings.investigation_token_budget, tool_timeout=settings.investigation_tool_timeout_seconds,
        tool_retries=settings.investigation_tool_retries, tool_rows=settings.investigation_tool_rows)


def accept(engine, settings, incident_id: UUID):
    with engine.begin() as connection:
        incident = lock_incident(connection, incident_id)
        existing = connection.execute(select(investigations).where(
            investigations.c.incident_id == incident_id)).mappings().first()
        if existing:
            return dict(existing)
        validate_transition(incident["lifecycle_state"], Lifecycle.INVESTIGATING)
        state = new_state(settings, incident, uuid4())
        now = datetime.now(UTC)
        payload = state.model_dump(mode="json")
        connection.execute(investigations.insert().values(id=state.investigation_id,
            incident_id=incident_id, created_at=now, updated_at=now, status="queued", sequence=0, state=payload))
        connection.execute(checkpoints.insert().values(investigation_id=state.investigation_id, sequence=0, timestamp=now,
            event="queued", summary=state.decision_summary, status="queued", state=payload))
        record_event(connection, incident, "system:investigation", "investigation_queued",
                     target=Lifecycle.INVESTIGATING)
        return dict(connection.execute(select(investigations).where(investigations.c.id == state.investigation_id)).mappings().one())


def restart_locked(connection, settings, incident, row):
    """Start another bounded investigation round while preserving earlier checkpoints."""
    if row is None or row["status"] not in TERMINAL:
        raise Conflict("A terminal investigation is required before collecting more evidence")
    if not connection.execute(select(func.pg_try_advisory_xact_lock(advisory_key(row["id"])))).scalar_one():
        raise Conflict("Investigation is still releasing its worker lock")
    state = new_state(settings, incident, row["id"])
    prior = InvestigationState.model_validate(row["state"])
    state.prior_trace_ids = list(dict.fromkeys([*prior.prior_trace_ids,
        *(item.call.trace_id for item in prior.tool_history if item.call.trace_id)]))[-50:]
    state.decision_summary = "Reviewer requested another bounded evidence collection round."
    append(connection, row, state, "review_restart", "queued", cancel_requested=False)
    return row["id"]


def get(engine, investigation_id: UUID):
    with engine.connect() as connection:
        row = connection.execute(select(investigations).where(investigations.c.id == investigation_id)).mappings().first()
        return dict(row) if row else None


def get_for_incident(engine, incident_id: UUID):
    with engine.connect() as connection:
        row = connection.execute(select(investigations).where(investigations.c.incident_id == incident_id)).mappings().first()
        return dict(row) if row else None


def append(connection, row, state, event, status, *, cancel_requested=None):
    now, sequence = datetime.now(UTC), row["sequence"] + 1
    payload = state.model_dump(mode="json")
    fields = dict(updated_at=now, sequence=sequence, state=payload, status=status)
    if cancel_requested is not None:
        fields["cancel_requested"] = cancel_requested
    connection.execute(update(investigations).where(investigations.c.id == row["id"]).values(**fields))
    connection.execute(checkpoints.insert().values(investigation_id=row["id"], sequence=sequence,
        timestamp=now, event=event, summary=state.decision_summary[:300], status=status, state=payload))


def locked_row(connection, investigation_id):
    return connection.execute(select(investigations).where(investigations.c.id == investigation_id)
                              .with_for_update()).mappings().one()


def save(engine, state, event, status="running"):
    with engine.begin() as connection:
        incident = lock_incident(connection, state.incident_id)
        row = locked_row(connection, state.investigation_id)
        if row["status"] in TERMINAL:
            return
        if state.next_node == "end":
            if row["cancel_requested"]:
                finish_unknown(state, "Investigation cancelled by operator.", cancelled=True)
                state.report = render_report(state)
                state.next_node = "end"
            status = "cancelled" if state.verification_status == "cancelled" else "completed"
        append(connection, row, state, event, status)
        if status in TERMINAL and incident["lifecycle_state"] == Lifecycle.INVESTIGATING:
            record_event(connection, incident, "system:investigation", f"investigation_{status}",
                         target=Lifecycle.REVIEW_REQUIRED)


def cancel(engine, investigation_id):
    with engine.begin() as connection:
        incident_id = connection.execute(select(investigations.c.incident_id).where(
            investigations.c.id == investigation_id)).scalar()
        if incident_id is None:
            raise LookupError
        incident = lock_incident(connection, incident_id)
        row = locked_row(connection, investigation_id)
        if row["status"] in TERMINAL:
            return
        state = InvestigationState.model_validate(row["state"])
        # If an abandoned running checkpoint has no active graph lock, cancellation
        # can finish immediately. A nonblocking lock avoids waiting on a live worker.
        inactive = connection.execute(select(func.pg_try_advisory_xact_lock(advisory_key(investigation_id)))).scalar_one()
        if inactive:
            finish_unknown(state, "Investigation cancelled by operator.", cancelled=True)
            state.report = render_report(state)
            state.next_node = "end"
            status = "cancelled"
        else:
            if row["cancel_requested"]:
                return
            state.decision_summary = "Cancellation requested; stopping at the next bounded checkpoint."
            status = row["status"]
        append(connection, row, state, "cancel_requested", status, cancel_requested=True)
        if status == "cancelled" and incident["lifecycle_state"] == Lifecycle.INVESTIGATING:
            record_event(connection, incident, "system:investigation", "investigation_cancelled",
                         target=Lifecycle.REVIEW_REQUIRED)


def events_after(engine, investigation_id, after):
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(select(
            checkpoints.c.sequence, checkpoints.c.timestamp, checkpoints.c.event, checkpoints.c.summary,
            checkpoints.c.status).where(checkpoints.c.investigation_id == investigation_id,
            checkpoints.c.sequence > after).order_by(checkpoints.c.sequence).limit(100)).mappings()]


def run_investigation(engine, settings, investigation_id, tools_factory=EvidenceTools):
    # A session advisory lock covers the entire graph, including external reads.
    lock_id = advisory_key(investigation_id)
    with engine.connect() as lock:
        acquired = lock.execute(select(func.pg_try_advisory_lock(lock_id))).scalar_one()
        lock.commit()
        if not acquired:
            return "busy"
        try:
            row = get(engine, investigation_id)
            if row is None or row["status"] in TERMINAL:
                return row["status"] if row else "missing"
            state = InvestigationState.model_validate(row["state"])
            for record in state.tool_history:
                if record.status == "reserved":
                    record.status, record.summary = "interrupted", "Worker interrupted after reserving read."
            save(engine, state, "resumed" if row["sequence"] else "started")
            workflow = Workflow(tools_factory(engine, settings), settings,
                lambda snapshot, event: save(engine, snapshot, event),
                lambda: bool((get(engine, investigation_id) or {}).get("cancel_requested", True)))
            try:
                workflow.run(state)
            except Exception:
                latest = get(engine, investigation_id)
                if latest and latest["status"] not in TERMINAL:
                    saved = InvestigationState.model_validate(latest["state"])
                    saved.decision_summary = "Worker interrupted; resume from the persisted checkpoint."
                    save(engine, saved, "interrupted", status="interrupted")
            return (get(engine, investigation_id) or {}).get("status", "missing")
        finally:
            lock.execute(select(func.pg_advisory_unlock(lock_id)))
            lock.commit()


def pending_incidents(engine, settings):
    """Bounded automatic handoff from persisted detections, retrying queued dispatch."""
    with engine.connect() as connection:
        recent = datetime.now(UTC) - timedelta(seconds=settings.ml_lookback_seconds)
        candidates = connection.execute(select(incidents.c.id).outerjoin(investigations)
            .where(or_(incidents.c.closed_at.is_(None), incidents.c.last_seen_at >= recent),
                   investigations.c.id.is_(None), incidents.c.lifecycle_state == Lifecycle.DETECTED)
            .order_by(incidents.c.last_seen_at.desc()).limit(5)).scalars().all()
    for incident_id in candidates:
        try:
            accept(engine, settings, incident_id)
        except (ValueError, LookupError):
            continue
    with engine.connect() as connection:
        return list(connection.execute(select(investigations.c.id)
            .where(investigations.c.status == "queued").order_by(investigations.c.created_at).limit(10)).scalars())
