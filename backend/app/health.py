import asyncio
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.database import check_database
from app.observability import logger

router = APIRouter(tags=["health"])
ComponentStatus = Literal["up", "down"]
PROBE_TIMEOUT_SECONDS = 3.0


class DependencyProbe:
    def __init__(
        self, name: str, check: Callable[[], bool], unavailable_error: type[Exception],
    ) -> None:
        self._name = name
        self._check = check
        self._unavailable_error = unavailable_error
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"health-{name}")
        self._in_flight: Future[bool] | None = None

    def _run(self) -> bool:
        try:
            return self._check()
        except self._unavailable_error as error:
            logger.warning("dependency_probe_failed", extra={"fields": {
                "dependency": self._name, "exception_type": type(error).__name__,
            }})
            return False

    async def available(self) -> bool:
        # Reuse an in-flight probe so slow DNS cannot pile up work behind it.
        if self._in_flight is None or self._in_flight.done():
            self._in_flight = self._executor.submit(self._run)
        try:
            return await asyncio.wait_for(
                asyncio.wrap_future(self._in_flight), timeout=PROBE_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            return False

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


@contextmanager
def readiness_probes(engine: Engine, redis: Redis) -> Iterator[tuple[DependencyProbe, DependencyProbe]]:
    postgres_probe = DependencyProbe("postgres", lambda: check_database(engine), SQLAlchemyError)
    redis_probe = DependencyProbe("redis", lambda: redis.ping() is True, RedisError)
    try:
        yield postgres_probe, redis_probe
    finally:
        postgres_probe.close()
        redis_probe.close()


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class Dependencies(BaseModel):
    postgres: ComponentStatus
    redis: ComponentStatus


class Readiness(BaseModel):
    status: Literal["ready", "unavailable"]
    components: Dependencies


@router.get("/live", response_model=Liveness)
def liveness() -> Liveness:
    return Liveness()


@router.get("/ready", response_model=Readiness, responses={503: {"model": Readiness}})
async def readiness(request: Request, response: Response) -> Readiness:
    postgres_probe, redis_probe = request.app.state.probes
    database_ok, redis_ok = await asyncio.gather(postgres_probe.available(), redis_probe.available())
    ready = database_ok and redis_ok
    if not ready:
        response.status_code = 503
    response.headers["Cache-Control"] = "no-store"
    return Readiness(
        status="ready" if ready else "unavailable",
        components=Dependencies(postgres="up" if database_ok else "down", redis="up" if redis_ok else "down"),
    )
