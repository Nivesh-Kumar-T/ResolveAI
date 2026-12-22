"""Initialize bundled knowledge and verify the pinned CPU models in an administrative job."""
import json
from pathlib import Path
from sqlalchemy import select

from app.database import build_engine
from app.knowledge_embedding import REVISION, encoder
from app.knowledge_models import documents, versions
from app.knowledge_store import accept, digest, index_version
from app.rag_retrieval import cross_encoder
from app.settings import Settings


def initialize(folder: Path) -> None:
    settings = Settings().model_copy(update={"kb_evaluation_mode": True})  # ty: ignore[missing-argument] - loaded from environment
    # Loading the pinned revisions uses the persistent Hugging Face cache.
    encoder()
    cross_encoder()
    engine = build_engine(settings)
    try:
        for item in json.loads((folder / "sources.json").read_text(encoding="utf-8")):
            path = folder / item["path"]
            payload = path.read_bytes()
            if item.get("canonical_text"):
                payload = payload.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").encode()
            with engine.connect() as connection:
                ready = connection.execute(select(versions.c.id).join(documents).where(
                    documents.c.source_key == item["source_key"], versions.c.checksum == digest(payload),
                    versions.c.embedding_revision == REVISION, versions.c.status == "ready").limit(1)).scalar()
            if ready is not None:
                print(f"Knowledge already indexed: {path.name}", flush=True)
                continue
            job = accept(engine, settings, item["source_key"], path.name, payload, item["license"], item.get("source_url"),
                         service_name=item.get("service_name", "shared"), document_type=item["document_type"])
            if index_version(engine, settings, job["id"]) != "ready":
                raise RuntimeError(f"Bundled source indexing failed: {path.name}")
            print(f"Knowledge ready: {path.name}", flush=True)
    finally:
        engine.dispose()


if __name__ == "__main__":
    initialize(Path(__file__).resolve().parents[2] / "knowledge")
