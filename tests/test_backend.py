import json
import logging
from threading import Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from app.main import create_app
from app.observability import JsonFormatter
from app.settings import Settings
from app.worker import create_celery


def test_settings_read_dotenv_and_preserve_reserved_characters(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_PASSWORD='dev@:/100%'\nIGNORED_KEY=value\n")
    config = Settings(_env_file=env_file)
    assert config.database_url.password == "dev@:/100%"
    assert "dev@:/100%" not in repr(config)


@pytest.mark.parametrize("values", [
    {"postgres_port": 0},
    {"redis_url": "http://127.0.0.1"},
    {"app_env": "invalid"},
    {"app_env": "production", "postgres_password": "change-me-local"},
])
def test_settings_reject_invalid_environment(values) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{"postgres_password": "placeholder", **values})


def test_password_is_required(monkeypatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    with pytest.raises(ValidationError, match="postgres_password"):
        Settings(_env_file=None)


def test_live_version_and_request_id(settings) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/live")
        assert response.json() == {"status": "alive"}
        assert len(response.headers["X-Request-ID"]) == 32
        assert client.get("/api/v1/status").json() == {"service": "resolveai-api", "api_version": "v1"}


@pytest.mark.parametrize(("database_works", "redis_works", "status"), [
    (True, True, 200),
    (False, True, 503),
    (True, False, 503),
    (False, False, 503),
])
def test_readiness(settings, monkeypatch, database_works, redis_works, status) -> None:
    check = Mock(return_value=True)
    ping = Mock(return_value=True)
    if not database_works:
        check.side_effect = OperationalError("probe", {}, RuntimeError())
    if not redis_works:
        ping.side_effect = RedisConnectionError()
    monkeypatch.setattr("app.health.check_database", check)
    app = create_app(settings)
    with TestClient(app) as client:
        monkeypatch.setattr(app.state.redis, "ping", ping)
        response = client.get("/health/ready")
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "status": "ready" if status == 200 else "unavailable",
        "components": {
            "postgres": "up" if database_works else "down",
            "redis": "up" if redis_works else "down",
        },
    }
    check.assert_called_once()
    ping.assert_called_once()


def test_slow_readiness_probe_does_not_block_or_stack_up(settings, monkeypatch) -> None:
    started = Event()
    release = Event()

    def slow_ping() -> bool:
        started.set()
        return release.wait(timeout=2)

    monkeypatch.setattr("app.health.PROBE_TIMEOUT_SECONDS", 0.1)
    monkeypatch.setattr("app.health.check_database", lambda engine: True)
    app = create_app(settings)
    with TestClient(app) as client:
        ping = Mock(side_effect=slow_ping)
        monkeypatch.setattr(app.state.redis, "ping", ping)
        try:
            for _ in range(2):
                response = client.get("/health/ready")
                assert response.status_code == 503
                assert response.json()["components"] == {"postgres": "up", "redis": "down"}
            assert started.is_set()
            ping.assert_called_once()
            assert client.get("/health/live").status_code == 200
        finally:
            release.set()


def test_error_responses_omit_raw_input(settings) -> None:
    app = create_app(settings)

    @app.get("/testing")
    def validation(value: int) -> None:
        raise RuntimeError("private message")

    with TestClient(app) as client:
        for path, code, status in [
            ("/absent", "http_404", 404),
            ("/testing?value=private", "validation_error", 422),
            ("/testing?value=2", "internal_error", 500),
        ]:
            response = client.get(path)
            assert response.status_code == status
            assert response.json()["code"] == code
            assert response.json()["request_id"] == response.headers["X-Request-ID"]
            assert "private" not in response.text


def test_structured_log_output() -> None:
    event = logging.LogRecord("resolveai", logging.INFO, __file__, 0, "completed", (), None)
    event.fields = {"status_code": 200}
    payload = json.loads(JsonFormatter().format(event))
    assert payload["event"] == "completed"
    assert payload["level"] == "INFO"
    assert payload["status_code"] == 200
    assert payload["timestamp"].endswith("+00:00")


def test_celery_uses_redis_and_json_without_result_storage(settings) -> None:
    worker = create_celery(settings)
    assert worker.conf.broker_url == str(settings.redis_url)
    assert worker.conf.accept_content == ["json"]
    assert worker.conf.task_ignore_result is True
