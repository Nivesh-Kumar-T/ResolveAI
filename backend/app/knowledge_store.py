"""Transactional acceptance, background indexing and document deletion."""
from contextlib import nullcontext
from datetime import UTC, datetime
import json
from hashlib import sha256
from uuid import NAMESPACE_URL, UUID, uuid5
from urllib.parse import urlsplit

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import OperationalError

from app.knowledge_embedding import REVISION, chunk_sections, embed, encoder
from app.knowledge_models import chunks, documents, versions
from app.knowledge_parse import extract, validate_file
from app.evaluation_corpus import REVIEWED_PREFIX, canonical
from app.telemetry_types import redact
from app.knowledge_parse import Section


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def accept(engine, settings, source_key: str, filename: str, payload: bytes,
           license: str, source_url: str | None, document_id: UUID | None = None, *,
           service_name: str | None = None, document_type: str | None = None,
           connection=None, reviewed: bool = False) -> dict:
    validate_file(filename, payload, settings.kb_max_upload_bytes)
    if any(redact(value) != value for value in (source_key, filename, license)):
        raise ValueError("Sensitive metadata is not allowed")
    if source_url:
        parsed = urlsplit(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None or redact(source_url) != source_url:
            raise ValueError("Invalid or sensitive source URL")
    if source_key.startswith(REVIEWED_PREFIX) != reviewed:
        raise ValueError("Reserved reviewed incident source namespace")
    if settings.kb_evaluation_mode and (reviewed or not canonical(source_key, digest(payload))):
        raise ValueError("Evaluation corpus accepts only frozen canonical sources")
    if filename.lower().endswith(".json") and not reviewed:
        # Reject recognizable training/evaluation exports; the frozen evaluation
        # allowlist also excludes arbitrary documents regardless of content.
        try:
            data = json.loads(payload.decode("utf-8-sig"))
        except RecursionError as error:
            raise ValueError("invalid_json_depth") from error
        if isinstance(data, dict) and set(data) & {
            "ground_truth", "fault_service", "seed", "seeds", "scenario", "scenarios",
            "expected", "benchmark_version", "relevant_chunk_ids", "episodes", "is_fault",
        }:
            raise ValueError("Training or evaluation data cannot be indexed")
    identity = uuid5(NAMESPACE_URL, "resolveai:knowledge:" + source_key)
    if document_id is not None and document_id != identity:
        raise LookupError
    checksum = digest(payload)
    now = datetime.now(UTC)
    with (engine.begin() if connection is None else nullcontext(connection)) as connection:
        if document_id is None:
            connection.execute(pg_insert(documents).values(id=identity, source_key=source_key, created_at=now)
                               .on_conflict_do_nothing())
        document = connection.execute(select(documents).where(documents.c.id == identity).with_for_update()).first()
        if document is None:
            raise LookupError
        latest = connection.execute(select(versions).where(versions.c.document_id == identity)
                                    .order_by(versions.c.number.desc()).limit(1)).mappings().first()
        service_name = service_name or (latest["service_name"] if latest else "shared")
        document_type = document_type or (latest["document_type"] if latest else
                                          ("incident" if filename.lower().endswith(".json") else "other"))
        metadata = dict(checksum=checksum, filename=filename, license=license, source_url=source_url,
                        embedding_revision=REVISION, chunk_size=settings.kb_chunk_size, overlap=settings.kb_overlap,
                        service_name=service_name, document_type=document_type)
        if latest and all(latest[k] == v for k, v in metadata.items()):
            if latest["status"] == "failed":
                connection.execute(update(versions).where(versions.c.id == latest["id"])
                                   .values(status="queued", error_code=None, payload=payload))
                return {"id": latest["id"], "document_id": identity, "status": "queued"}
            return {"id": latest["id"], "document_id": identity, "status": latest["status"]}
        number = latest["number"] + 1 if latest else 1
        job_id = uuid5(identity, f"{number}:{checksum}")
        connection.execute(insert(versions).values(id=job_id, document_id=identity, number=number,
                           observed_at=now, status="queued", payload=payload, **metadata))
    return {"id": job_id, "document_id": identity, "status": "queued"}


def index_version(engine, settings, job_id: UUID, model_factory=encoder) -> str:
    # Acquire the document lock first, then read the job. Duplicate deliveries
    # and concurrent edits/deletions are serialized for this source.
    try:
        with engine.begin() as connection:
            doc_id = connection.execute(select(versions.c.document_id).where(versions.c.id == job_id)).scalar()
            if doc_id is None:
                return "deleted"
            source_key = connection.execute(select(documents.c.source_key).where(
                documents.c.id == doc_id).with_for_update()).scalar()
            row = connection.execute(select(versions).where(versions.c.id == job_id).with_for_update()).mappings().first()
            if row is None or row["status"] != "queued":
                return row["status"] if row else "deleted"
            if settings.kb_evaluation_mode and not canonical(source_key, row["checksum"]):
                return "blocked_evaluation"
            sections = extract(row["filename"], row["payload"], settings.kb_max_upload_bytes)
            if not canonical(source_key, row["checksum"]):
                sections = [Section(redact(section.text), redact(section.heading) if section.heading else None, section.page)
                            for section in sections]
            model = model_factory()
            parts = chunk_sections(sections, model.tokenizer, row["chunk_size"], row["overlap"])
            checksums = [digest(part.text.encode()) for part in parts]
            existing = connection.execute(select(chunks.c.content_hash, chunks.c.embedding)
                .join(versions, versions.c.id == chunks.c.version_id)
                .where(versions.c.document_id == doc_id, versions.c.embedding_revision == REVISION,
                       chunks.c.content_hash.in_(set(checksums)))).all()
            vectors = {key: value.tolist() for key, value in existing}
            missing = {key: part.text for key, part in zip(checksums, parts, strict=True) if key not in vectors}
            for key, vector in zip(missing, embed(model, list(missing.values())) if missing else [], strict=True):
                vectors[key] = vector
            records = [dict(id=uuid5(job_id, str(i)), version_id=job_id, ordinal=i, page=part.page,
                            heading=part.heading, text=part.text, content_hash=key, embedding=vectors[key])
                       for i, (part, key) in enumerate(zip(parts, checksums, strict=True))]
            connection.execute(insert(chunks), records)
            connection.execute(update(versions).where(versions.c.id == job_id).values(status="ready", payload=None))
        return "ready"
    except OperationalError:
        raise  # Leave the durable version queued and allow a bounded worker retry.
    except Exception as error:
        # Store only an error category. Parser/model exceptions may contain document data.
        with engine.begin() as connection:
            connection.execute(update(versions).where(versions.c.id == job_id, versions.c.status == "queued")
                               .values(status="failed", error_code=type(error).__name__[:80]))
        return "failed"


def remove(engine, document_id: UUID) -> bool:
    with engine.begin() as connection:
        return bool(connection.execute(delete(documents).where(documents.c.id == document_id)).rowcount)
