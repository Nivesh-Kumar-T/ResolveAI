"""Authorized incident investigation lifecycle and resumable checkpoint event stream."""
import asyncio
import json
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from kombu.exceptions import OperationalError

from app.incident_lifecycle import Conflict
from app.investigation_store import TERMINAL, accept, cancel, events_after, get, get_for_incident
from app.investigation_tasks import dispatch
from app.telemetry_api import authorize

router = APIRouter(prefix="/api/v1", tags=["investigations"], dependencies=[Depends(authorize)])


def required(request, investigation_id):
    row = get(request.app.state.engine, investigation_id)
    if row is None:
        raise HTTPException(404)
    return row


def enqueue(request, row):
    if row["status"] not in TERMINAL and not row["cancel_requested"]:
        try:
            dispatch(request.app.state.settings, row["id"])
        except OperationalError:
            # Durable queued state remains, so repeating start/resume is safe.
            raise HTTPException(503)
    return row


@router.post("/incidents/{incident_id}/investigations", status_code=202)
def start(request: Request, incident_id: UUID):
    try:
        row = accept(request.app.state.engine, request.app.state.settings, incident_id)
    except LookupError:
        raise HTTPException(404)
    except Conflict as error:
        raise HTTPException(409, str(error))
    except ValueError:
        raise HTTPException(422)
    return enqueue(request, row)


@router.get("/incidents/{incident_id}/investigations")
def for_incident(request: Request, incident_id: UUID):
    row = get_for_incident(request.app.state.engine, incident_id)
    if row is None:
        raise HTTPException(404)
    return row


@router.get("/investigations/{investigation_id}")
def status(request: Request, investigation_id: UUID):
    return required(request, investigation_id)


@router.post("/investigations/{investigation_id}/resume", status_code=202)
def resume(request: Request, investigation_id: UUID):
    return enqueue(request, required(request, investigation_id))


@router.post("/investigations/{investigation_id}/cancel", status_code=202)
def cancel_investigation(request: Request, investigation_id: UUID):
    try:
        cancel(request.app.state.engine, investigation_id)
    except LookupError:
        raise HTTPException(404)
    return required(request, investigation_id)


@router.get("/investigations/{investigation_id}/checkpoints")
def checkpoint_history(request: Request, investigation_id: UUID,
                       after: Annotated[int, Query(ge=-1)] = -1):
    required(request, investigation_id)
    return events_after(request.app.state.engine, investigation_id, after)


@router.get("/investigations/{investigation_id}/events")
def events(request: Request, investigation_id: UUID, after: Annotated[int, Query(ge=-1)] = -1):
    required(request, investigation_id)
    last_event = request.headers.get("last-event-id")
    if last_event:
        if not last_event.isdecimal() or len(last_event) > 9:
            raise HTTPException(422)
        after = max(after, int(last_event))

    async def stream():
        cursor = after
        deadline = monotonic() + 30
        while monotonic() < deadline and not await request.is_disconnected():
            rows = await run_in_threadpool(events_after, request.app.state.engine, investigation_id, cursor)
            for row in rows:
                cursor = row["sequence"]
                yield f'id: {cursor}\nevent: checkpoint\ndata: {json.dumps(jsonable_encoder(row))}\n\n'
            current = await run_in_threadpool(get, request.app.state.engine, investigation_id)
            if current is None or (current["status"] in TERMINAL and cursor >= current["sequence"]):
                return
            yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
