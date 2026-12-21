"""Authorized retrieval debugging and verified chat responses."""
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from uuid import UUID

from app.knowledge_models import chunks, documents, versions
from app.evaluation_corpus import evaluation_condition
from app.rag_answer import generate_answer
from app.rag_retrieval import RetrievalQuery, Retriever
from app.telemetry_api import authorize
from app.observability import logger
from app.telemetry_types import redact_strings

router = APIRouter(prefix="/api/v1/rag", tags=["retrieval"], dependencies=[Depends(authorize)])


def retrieve_or_unavailable(request: Request, query: RetrievalQuery) -> dict:
    try:
        return redact_strings(request.app.state.retriever.retrieve(query))
    except Exception as error:
        logger.warning("retrieval_unavailable", extra={"fields": {"error_type": type(error).__name__}})
        raise HTTPException(503) from error


@router.post("/retrieve")
def retrieve(request: Request, query: RetrievalQuery):
    return retrieve_or_unavailable(request, query)


@router.post("/chat")
def chat(request: Request, query: RetrievalQuery):
    try:
        return generate_answer(request.app.state.retriever, query, request.app.state.settings)
    except Exception as error:
        logger.warning("chat_unavailable", extra={"fields": {"error_type": type(error).__name__}})
        raise HTTPException(503) from error


def event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(jsonable_encoder(data), ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
def stream_chat(request: Request, query: RetrievalQuery):
    def stream():
        yield event("status", {"status": "retrieving"})
        try:
            # Hold back answer text until all citations have been verified.
            answer = chat(request, query)
        except HTTPException:
            yield event("error", {"message": "Retrieval or answer generation unavailable."})
            return
        for start in range(0, len(answer["answer"]), 80):
            yield event("delta", {"text": answer["answer"][start:start + 80]})
        yield event("final", answer)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/chunks/{chunk_id}")
def citation(request: Request, chunk_id: UUID):
    # Historical ready versions remain resolvable until the document is deleted.
    statement = (select(chunks.c.id.label("chunk_id"), chunks.c.version_id, chunks.c.ordinal,
                        chunks.c.text, chunks.c.heading, chunks.c.page, chunks.c.content_hash,
                        documents.c.id.label("document_id"), documents.c.source_key,
                        versions.c.number.label("version"), versions.c.filename, versions.c.source_url,
                        versions.c.license, versions.c.observed_at, versions.c.service_name,
                        versions.c.document_type)
                 .select_from(chunks.join(versions).join(documents))
                 .where(chunks.c.id == chunk_id, versions.c.status == "ready"))
    if request.app.state.settings.kb_evaluation_mode:
        statement = statement.where(evaluation_condition(documents, versions))
    with request.app.state.engine.connect() as connection:
        row = connection.execute(statement).mappings().first()
        if row is None:
            raise HTTPException(404)
        return redact_strings(dict(row))
