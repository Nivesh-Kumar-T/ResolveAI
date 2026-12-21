"""Celery entrypoint and durable dispatch for the investigation queue."""
from uuid import UUID

from celery import shared_task
from kombu.exceptions import OperationalError

from app.database import build_engine
from app.investigation_store import pending_incidents, run_investigation
from app.observability import logger
from app.settings import Settings
from app.worker import create_celery

TASK = "resolveai.investigation.run"


def dispatch(settings, investigation_id):
    with create_celery(settings) as celery:
        celery.send_task(TASK, args=[str(investigation_id)], retry=False)


def auto_dispatch(engine, settings):
    for identifier in pending_incidents(engine, settings):
        try:
            dispatch(settings, identifier)
        except OperationalError:
            logger.warning("investigation_dispatch_unavailable")
            break


@shared_task(name=TASK, acks_late=True, reject_on_worker_lost=True,
             soft_time_limit=640, time_limit=660)
def investigate(investigation_id: str):
    settings = Settings()
    engine = build_engine(settings)
    try:
        return run_investigation(engine, settings, UUID(investigation_id))
    finally:
        engine.dispose()
