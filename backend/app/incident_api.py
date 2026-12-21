"""Authenticated operator review, report export and explicit history publication."""
from secrets import compare_digest
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from kombu.exceptions import OperationalError
from sqlalchemy import select, text

from app.incident_lifecycle import Conflict
from app.incident_report import build_report, markdown_report
from app.incident_review import apply_review, audit_history, publish_history
from app.incident_types import ReviewRequest, VersionedRequest
from app.investigation_tasks import dispatch
from app.knowledge_tasks import TASK
from app.ml_models import incidents
from app.worker import create_celery, send_once

router = APIRouter(prefix="/api/v1/incidents", tags=["incident review"])


def reviewer(request: Request) -> str:
    from app.security import authorize_session
    principal = authorize_session(request, {"reviewer", "admin"})
    if principal is not None:
        return f"reviewer:{principal['username']}"
    tokens = request.app.state.settings.reviewer_tokens
    if not tokens:
        raise HTTPException(403, "No reviewer credentials configured")
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        for name, token in tokens.items():
            if compare_digest(supplied.encode(), token.get_secret_value().encode()):
                return f"reviewer:{name}"
    raise HTTPException(401, "Reviewer authorization required", headers={"WWW-Authenticate": "Bearer"})


Reviewer = Annotated[str, Depends(reviewer)]


def read_report(request, incident_id):
    engine = request.app.state.engine
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))
        row = connection.execute(select(incidents).where(incidents.c.id == incident_id)).mappings().first()
        if row is None:
            raise HTTPException(404)
        return build_report(connection, dict(row))


@router.get("/{incident_id}/report")
def report(request: Request, incident_id: UUID, actor: Reviewer):
    return read_report(request, incident_id)


@router.get("/{incident_id}/report/export")
def export(request: Request, incident_id: UUID, actor: Reviewer, format: Literal["json", "markdown"] = "json"):
    data = read_report(request, incident_id)
    extension = "md" if format == "markdown" else "json"
    headers = {"Content-Disposition": f'attachment; filename="incident-{incident_id}.{extension}"',
               "Cache-Control": "no-store"}
    if format == "markdown":
        return PlainTextResponse(markdown_report(data), media_type="text/markdown", headers=headers)
    return JSONResponse(data, headers=headers)


@router.get("/{incident_id}/audit")
def audit(request: Request, incident_id: UUID, actor: Reviewer,
          after: Annotated[int, Query(ge=-1)] = -1, limit: Annotated[int, Query(ge=1, le=200)] = 100):
    try:
        return audit_history(request.app.state.engine, incident_id, after, limit)
    except LookupError:
        raise HTTPException(404)


@router.post("/{incident_id}/reviews")
def review(request: Request, incident_id: UUID, command: ReviewRequest, actor: Reviewer):
    settings = request.app.state.settings
    try:
        result = apply_review(request.app.state.engine, settings, incident_id, actor, command)
    except LookupError:
        raise HTTPException(404)
    except Conflict as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(422, str(error))
    if result["investigation_id"]:
        try:
            dispatch(settings, result["investigation_id"])
            result["dispatch_status"] = "queued"
        except OperationalError:
            result["dispatch_status"] = "pending_retry"
    return result


@router.post("/{incident_id}/history-index", status_code=202)
def index_history(request: Request, incident_id: UUID, command: VersionedRequest, actor: Reviewer):
    settings = request.app.state.settings
    try:
        result = publish_history(request.app.state.engine, settings, incident_id, actor, command)
    except LookupError:
        raise HTTPException(404)
    except Conflict as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(422, str(error))
    if result["status"] == "queued":
        try:
            send_once(settings, TASK, str(result["id"]), create_celery)
            result["dispatch_status"] = "queued"
        except OperationalError:
            result["dispatch_status"] = "pending_retry"
    return result
