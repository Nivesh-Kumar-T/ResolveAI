from uuid import UUID

from celery import shared_task
from sqlalchemy.exc import OperationalError

from app.database import build_engine
from app.knowledge_store import index_version
from app.settings import Settings

TASK = "resolveai.knowledge.index"


@shared_task(name=TASK, acks_late=True, reject_on_worker_lost=True, soft_time_limit=900, time_limit=960,
             autoretry_for=(OperationalError,), retry_backoff=True, retry_kwargs={"max_retries": 3})
def index_document(job_id: str) -> str:
    settings = Settings()
    engine = build_engine(settings)
    try:
        return index_version(engine, settings, UUID(job_id))
    finally:
        engine.dispose()
