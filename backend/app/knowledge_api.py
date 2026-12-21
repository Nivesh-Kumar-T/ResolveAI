"""Operator-only knowledge ingestion and indexing status APIs."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from kombu.exceptions import OperationalError
from pydantic import HttpUrl
from sqlalchemy import select

from app.knowledge_models import chunks, documents, versions
from app.evaluation_corpus import evaluation_condition
from app.knowledge_store import accept, remove
from app.knowledge_tasks import TASK
from app.telemetry_api import authorize
from app.worker import create_celery, send_once
from app.telemetry_types import redact_strings

router = APIRouter(prefix="/api/v1", tags=["knowledge"], dependencies=[Depends(authorize)])
SourceKey = Annotated[str, Query(min_length=1, max_length=500)]
Filename = Annotated[str, Query(min_length=1, max_length=255)]
License = Annotated[str, Query(min_length=1, max_length=160)]
ServiceName = Annotated[str, Query(pattern=r"^[a-zA-Z0-9_.-]{1,128}$")]
DocumentType = Literal["runbook", "incident", "documentation", "other"]
PUBLIC_VERSION = [c for c in versions.c if c.name != "payload"]


def visible_versions(request, *columns):
    statement = select(*columns)
    if request.app.state.settings.kb_evaluation_mode:
        statement = statement.select_from(versions.join(documents)).where(evaluation_condition(documents, versions))
    return statement


async def upload(request: Request, source_key: str, filename: str, license: str,
                 source_url: HttpUrl | None, document_id: UUID | None = None,
                 service_name: str | None = None, document_type: DocumentType | None = None):
    settings = request.app.state.settings
    if request.headers.get("content-encoding", "identity") != "identity":
        raise HTTPException(415)
    if request.headers.get("content-type", "").split(";")[0] not in {
        "application/octet-stream", "application/pdf", "text/plain", "text/markdown",
        "text/html", "application/json",
    }:
        raise HTTPException(415)
    payload = bytearray()
    async for block in request.stream():
        if len(payload) + len(block) > settings.kb_max_upload_bytes:
            raise HTTPException(413)
        payload.extend(block)
    try:
        result = await run_in_threadpool(accept, request.app.state.engine, settings, source_key, filename,
                                        bytes(payload), license, str(source_url) if source_url else None, document_id,
                                        service_name=service_name, document_type=document_type)
    except (ValueError, UnicodeError):
        raise HTTPException(400)
    except LookupError:
        raise HTTPException(404)
    if result["status"] == "queued":
        def dispatch():
            send_once(settings, TASK, str(result["id"]), create_celery)
        try:
            await run_in_threadpool(dispatch)
        except OperationalError:
            # The durable queued version can be dispatched by repeating the upload.
            raise HTTPException(503)
    return result


@router.post("/documents", status_code=202)
async def create(request: Request, source_key: SourceKey, filename: Filename, license: License,
                 source_url: HttpUrl | None = None, service_name: ServiceName | None = None,
                 document_type: DocumentType | None = None):
    return await upload(request, source_key, filename, license, source_url,
                        service_name=service_name, document_type=document_type)


@router.put("/documents/{document_id}", status_code=202)
async def revise(request: Request, document_id: UUID, source_key: SourceKey, filename: Filename,
                 license: License, source_url: HttpUrl | None = None,
                 service_name: ServiceName | None = None, document_type: DocumentType | None = None):
    return await upload(request, source_key, filename, license, source_url, document_id,
                        service_name=service_name, document_type=document_type)


@router.get("/documents")
def list_documents(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                   after: UUID | None = None):
    statement = select(documents).order_by(documents.c.id).limit(limit + 1)
    if request.app.state.settings.kb_evaluation_mode:
        statement = statement.where(documents.c.id.in_(visible_versions(request, versions.c.document_id)))
    if after:
        statement = statement.where(documents.c.id > after)
    with request.app.state.engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        items = []
        for row in rows[:limit]:
            latest = connection.execute(visible_versions(request, *PUBLIC_VERSION).where(versions.c.document_id == row["id"])
                                        .order_by(versions.c.number.desc()).limit(1)).mappings().first()
            items.append({**row, "latest": dict(latest) if latest else None})
        return {"items": redact_strings(items), "next_cursor": items[-1]["id"] if len(rows) > limit else None}


@router.get("/documents/{document_id}/versions")
def history(request: Request, document_id: UUID, limit: Annotated[int, Query(ge=1, le=100)] = 50,
            before: Annotated[int | None, Query(ge=1)] = None):
    visible = visible_versions(request, versions.c.id).where(versions.c.document_id == document_id).limit(1)
    statement = visible_versions(request, *PUBLIC_VERSION).where(versions.c.document_id == document_id)
    if before:
        statement = statement.where(versions.c.number < before)
    with request.app.state.engine.connect() as connection:
        if request.app.state.settings.kb_evaluation_mode:
            exists = connection.execute(visible).scalar()
        else:
            exists = connection.execute(select(documents.c.id).where(documents.c.id == document_id)).scalar()
        if exists is None:
            raise HTTPException(404)
        return redact_strings([dict(row) for row in connection.execute(statement.order_by(versions.c.number.desc()).limit(limit)).mappings()])


@router.get("/document-jobs/{job_id}")
def status(request: Request, job_id: UUID):
    with request.app.state.engine.connect() as connection:
        row = connection.execute(visible_versions(request, *PUBLIC_VERSION).where(versions.c.id == job_id)).mappings().first()
        if not row:
            raise HTTPException(404)
        return redact_strings(dict(row))


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(request: Request, document_id: UUID):
    if request.app.state.settings.kb_evaluation_mode:
        raise HTTPException(409, "Evaluation corpus deletion is disabled")
    if not remove(request.app.state.engine, document_id):
        raise HTTPException(404)
    return Response(status_code=204)

@router.get("/documents/{document_id}/chunks")
def preview(request: Request, document_id: UUID, limit: Annotated[int, Query(ge=1, le=50)] = 12,
            after: Annotated[int, Query(ge=-1)] = -1):
    eligible = visible_versions(request, versions.c.id).where(versions.c.document_id == document_id)
    with request.app.state.engine.connect() as connection:
        if connection.execute(eligible.limit(1)).scalar() is None:
            raise HTTPException(404)
        version = connection.execute(eligible.where(versions.c.status == "ready")
                                     .order_by(versions.c.number.desc()).limit(1)).scalar()
        if version is None:
            return {"items": [], "next_after": None, "version_id": None}
        rows = connection.execute(select(chunks.c.id.label("chunk_id"), chunks.c.ordinal,
            chunks.c.heading, chunks.c.page, chunks.c.text).where(chunks.c.version_id == version,
            chunks.c.ordinal > after).order_by(chunks.c.ordinal).limit(limit + 1)).mappings().all()
        items = [dict(row) for row in rows[:limit]]
        return {"items": redact_strings(items), "next_after": items[-1]["ordinal"] if len(rows) > limit else None,
                "version_id": version}
