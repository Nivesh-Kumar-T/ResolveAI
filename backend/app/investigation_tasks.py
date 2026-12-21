"""Celery entrypoint and durable dispatch for the investigation queue."""
from uuid import UUID

from celery import shared_task
from kombu.exceptions import OperationalError
from sqlalchemy.exc import OperationalError as DatabaseError

from app.database import build_engine
from app.investigation_store import pending_incidents, run_investigation
from app.observability import logger
from app.settings import Settings
from app.worker import send_once

TASK = "resolveai.investigation.run"


def dispatch(settings, investigation_id):
    return send_once(settings, TASK, str(investigation_id))


def auto_dispatch(engine, settings):
    for identifier in pending_incidents(engine, settings):
        try:
            dispatch(settings, identifier)
        except OperationalError:
            logger.warning("investigation_dispatch_unavailable")
            break


@shared_task(name=TASK, acks_late=True, reject_on_worker_lost=True,
             autoretry_for=(DatabaseError,), retry_backoff=True, retry_kwargs={"max_retries": 3},
             soft_time_limit=640, time_limit=660)
def investigate(investigation_id: str):
    settings = Settings()
    engine = build_engine(settings)
    try:
        return run_investigation(engine, settings, UUID(investigation_id))
    finally:
        engine.dispose()
