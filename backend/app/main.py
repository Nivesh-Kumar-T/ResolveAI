from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from app import api, health, telemetry_api
from app.database import build_engine
from app.observability import configure_http, configure_logging
from app.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings if settings is not None else Settings()
    configure_logging(configuration.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = build_engine(configuration)
        try:
            with Redis.from_url(
                str(configuration.redis_url),
                socket_connect_timeout=2,
                socket_timeout=2,
                retry=Retry(NoBackoff(), 0),
            ) as redis, health.readiness_probes(app.state.engine, redis) as probes:
                app.state.redis = redis
                app.state.probes = probes
                yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="ResolveAI API", version="0.1.0", lifespan=lifespan)
    app.state.settings = configuration
    configure_http(app)
    app.include_router(health.router, prefix="/health")
    app.include_router(api.router)
    app.include_router(telemetry_api.router)
    app.include_router(telemetry_api.otlp)
    return app
