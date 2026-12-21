"""Entrypoints for the periodic detector and a one-off local inference pass."""

import json
from functools import lru_cache
from pathlib import Path

from celery import shared_task

from app.database import build_engine
from app.ml_inference import run_inference
from app.observability import configure_logging, logger
from app.settings import Settings
from app.telemetry_store import DatabaseUnavailable
from ml.artifacts import ArtifactError, Registry

TASK = "resolveai.ml.score"


@lru_cache(maxsize=4)
def registry(path: Path, version: str | None) -> Registry:
    return Registry(path, version)


def score_once(settings: Settings) -> dict:
    try:
        bundle = registry(settings.ml_artifact_root, settings.ml_model_version).get()
    except ArtifactError as error:
        return {"status": error.status, "message": str(error)}
    engine = build_engine(settings)
    try:
        outcome = run_inference(engine, settings, bundle)
        if settings.investigation_auto_trigger:
            from app.investigation_tasks import auto_dispatch
            auto_dispatch(engine, settings)
        return outcome
    finally:
        engine.dispose()


@shared_task(name=TASK, autoretry_for=(DatabaseUnavailable,), retry_backoff=True, retry_kwargs={"max_retries": 2})
def score_telemetry() -> dict:
    settings = Settings()
    configure_logging(settings.log_level)
    outcome = score_once(settings)
    logger.info("ml_inference", extra={"fields": outcome})
    return outcome


if __name__ == "__main__":
    result = score_once(Settings())
    print(json.dumps(result))
    if result["status"] in ("missing", "incompatible"):
        raise SystemExit(1)
