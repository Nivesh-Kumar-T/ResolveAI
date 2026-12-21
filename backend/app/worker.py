from celery import Celery
from redis import Redis
from redis.exceptions import RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry
from kombu.exceptions import OperationalError
from secrets import token_hex

from app.settings import Settings


def send_once(settings, task: str, job_id: str, broker_factory=None) -> bool:
    """Reserve dispatch briefly; durable DB locks remain the execution authority."""
    key = f"resolveai:dispatch:{task}:{job_id}"
    lease = token_hex(16)
    with Redis.from_url(str(settings.redis_url), socket_connect_timeout=2, socket_timeout=2, retry=Retry(NoBackoff(), 0)) as redis:
        try:
            if not redis.set(key, lease, nx=True, ex=30):
                return False
            try:
                with (broker_factory or create_celery)(settings) as celery:
                    celery.send_task(task, args=[str(job_id)], retry=False)
            except OperationalError:
                redis.eval("if redis.call('GET',KEYS[1]) == ARGV[1] then return redis.call('DEL',KEYS[1]) end return 0", 1, key, lease)
                raise
        except RedisError as error:
            raise OperationalError("Dispatch reservation unavailable") from error
    return True


def create_celery(settings: Settings | None = None) -> Celery:
    configuration = settings if settings is not None else Settings()
    worker = Celery("resolveai", broker=str(configuration.redis_url))
    worker.conf.update(
        accept_content=["json"],
        task_serializer="json",
        task_ignore_result=True,
        worker_prefetch_multiplier=1,
        broker_transport_options={"visibility_timeout": 1200, "socket_connect_timeout": 2, "socket_timeout": 5},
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
