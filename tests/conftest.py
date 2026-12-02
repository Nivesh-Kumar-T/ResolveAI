import pytest

from app.settings import Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        postgres_host="127.0.0.1",
        postgres_port=5432,
        postgres_user="resolveai",
        postgres_db="resolveai",
        postgres_password="test-placeholder",
        redis_url="redis://127.0.0.1:6379/0",
    )
