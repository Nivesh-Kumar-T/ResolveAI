from celery import Celery

from app.settings import Settings


def create_celery(settings: Settings | None = None) -> Celery:
    configuration = settings if settings is not None else Settings()
    worker = Celery("resolveai", broker=str(configuration.redis_url))
    worker.conf.update(
        accept_content=["json"],
        task_serializer="json",
        task_ignore_result=True,
        broker_connection_retry_on_startup=True,
        enable_utc=True,
        timezone="UTC",
        worker_hijack_root_logger=False,
        include=["app.ml_tasks", "app.knowledge_tasks", "app.investigation_tasks"],
        task_routes={"resolveai.knowledge.index": {"queue": "knowledge"},
                     "resolveai.investigation.run": {"queue": "investigation"}},
        beat_schedule={
            "score-telemetry": {
                "task": "resolveai.ml.score",
                "schedule": configuration.ml_inference_interval_seconds,
                "options": {"expires": configuration.ml_inference_interval_seconds},
            },
        },
    )
    return worker
