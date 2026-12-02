import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import create_app
from app.settings import Settings

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RESOLVEAI_RUN_INTEGRATION") != "1",
        reason="Set RESOLVEAI_RUN_INTEGRATION=1 with a migrated database and Redis",
    ),
]


def test_real_postgres_migration_pgvector_and_redis() -> None:
    alembic_ini = Path(__file__).resolve().parents[1] / "backend" / "alembic.ini"
    expected_heads = ScriptDirectory.from_config(Config(str(alembic_ini))).get_heads()
    app = create_app(Settings())
    with TestClient(app) as client:
        result = client.get("/health/ready")
        with app.state.engine.connect() as connection:
            assert sorted(connection.execute(text("SELECT version_num FROM alembic_version")).scalars()) == sorted(
                expected_heads
            )
            assert connection.execute(text("SELECT '[1,0]'::vector <-> '[1,0]'::vector")).scalar_one() == 0
        assert result.status_code == 200
        assert result.json() == {
            "status": "ready", "components": {"postgres": "up", "redis": "up"},
        }
