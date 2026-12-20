"""Database integration with an explicitly deterministic fixture encoder."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from app.database import build_engine
from app.knowledge_models import chunks, documents, versions
from app.knowledge_store import accept, index_version, remove
from app.settings import Settings
from test_knowledge import FixtureEncoder

pytestmark = [
    pytest.mark.knowledge_integration,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_KNOWLEDGE_INTEGRATION") != "1", reason="Requires PostgreSQL"),
]


def test_index_reuse_versioning_search_and_deletion():
    settings = Settings()
    engine = build_engine(settings)
    key = "fixture:" + uuid4().hex
    first = accept(engine, settings, key, "runbook.md", b"# Payment\nTimeout recovery", "fixture", None)
    try:
        assert accept(engine, settings, key, "runbook.md", b"# Payment\nTimeout recovery", "fixture", None) == first
        assert index_version(engine, settings, first["id"], FixtureEncoder) == "ready"
        assert index_version(engine, settings, first["id"], FixtureEncoder) == "ready"
        second = accept(engine, settings, key, "runbook.md", b"# Payment\nTimeout recovery\n# Database\nConnection errors",
                        "fixture", None, first["document_id"])
        assert second["id"] != first["id"]
        assert index_version(engine, settings, second["id"], FixtureEncoder) == "ready"
        with engine.connect() as connection:
            assert connection.execute(select(func.count()).select_from(chunks)
                .where(chunks.c.version_id == second["id"])).scalar_one() == 2
            result = connection.execute(select(chunks.c.id).where(chunks.c.version_id == second["id"],
                chunks.c.search_vector.op("@@")(func.plainto_tsquery(text("'english'"), "timeout")))).scalar_one()
            assert result
            assert connection.execute(select(chunks.c.embedding.cosine_distance([1.] + [0.] * 383))
                .where(chunks.c.id == result)).scalar_one() == pytest.approx(0)
            assert connection.execute(select(versions.c.payload).where(versions.c.id == first["id"])).scalar_one() is None
        assert remove(engine, first["document_id"])
        with engine.connect() as connection:
            assert connection.execute(select(documents.c.id).where(documents.c.id == first["document_id"])).first() is None
            assert connection.execute(select(versions.c.id).where(versions.c.document_id == first["document_id"])).first() is None
            assert connection.execute(select(chunks.c.id).where(chunks.c.version_id.in_([first["id"], second["id"]]))).first() is None
        assert index_version(engine, settings, second["id"], FixtureEncoder) == "deleted"
    finally:
        remove(engine, first["document_id"])
        engine.dispose()
